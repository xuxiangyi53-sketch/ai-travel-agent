我把 PRD 全文与 v1.3 架构文档逐节对了一遍，也对照了你给的工程口径（5050 同源、/solver 挂载、v23/policyVersion=8、87 个测试）。
总结论
不能直接进开发，但离"能进"很近：整体结构、范围控制、状态分离的骨架是对的，问题集中在契约层——PRD 有 7 处会直接导致"Codex 各写一套"的接口/枚举/字段缺口，属于开工前必须补齐的 P0。补完这 7 条，PRD 就足以按 Task 1–6 分模块并行开发了。
一句话概括症结：这份 PRD 把"产品行为"写得很细，但把"数据契约"写得很粗——分类 chip 有 8 个字段的例子，核心搜索接口却一个字段都没定义；BasketItem 定义了 20 个字段，却没有能用来去重和当 poiId 的稳定键。
P0 阻塞（7 条，不补会写错或互相冲突）
P0-1 核心搜索接口没有契约，且"放宽"的负责人有两个
§5.4 原句：
服务端/前端代理搜索按以下顺序降级
而 §14 Task 2 又写：
复用 /solver/place 和 /solver/geocode
三处矛盾：① 放宽到底在服务端做还是前端做（"服务端/前端代理"两者都行）；② 发现页是走 /api/explore/search 还是直接打 /solver/place；③ 无论走哪个，PRD 全文没有给出任何一个搜索响应的字段定义（items/warnings/catalogVersion/分页/hasMore/relaxedFilters 的相对位置）。
架构 §17.7 已经钉死"服务端单次请求内完成、最多 3 次上游、返回 relaxedFilters"。PRD 必须照抄并明确：唯一负责人是服务端、端点是 /api/explore/search、/solver/place 只作为服务端内部下游。否则 Codex 会实现两套放宽逻辑，前端一次操作打出 4 次上游请求。
补：完整请求/响应 schema + 分页字段（page/pageSize/hasMore/total）+ 放宽预算（最多 3 次上游、复用缓存、独立限流）。
P0-2 BasketItem 缺稳定去重键，poiId 用 basketItemId 会让 revise 失效
§8.2 BasketItem 只有 basketItemId 和 favoriteId，没有 providerPoiId、没有 tempFingerprint。后果三条：
同一 POI 从"搜索结果"和"收藏夹"各加一次，两条 basketItemId 不同、favoriteId 一条为空 → 无键可判重，清单里出现两个同店，solver 收到两个同坐标节点，矩阵多一格、时间轴重复计停留。
§10.3 把 poiId 映射成 "bi_..."。而 solver 的 stayOverrides/removedPoiIds 是按 poiId 键控的。用户移除该条再重新加入 → 新 bi_ id → 已生成方案的 revise patch 指向旧 id，静默不生效。
§6.2 的去重键（providerPoiId / adcode+名称 / 坐标）和 §7.3 的"按指纹去重"是两套，互不衔接。
补：BasketItem 增加 provider/providerPoiId/tempFingerprint；定义 dedupeKey = providerPoiId ?? tempFingerprint，加入时按此键幂等；poiId 取值规则写死为"优先 providerPoiId，无则 bi_ 前缀指纹"，并说明该值在同一方案生命周期内稳定。
P0-3 hoursInput 是死字段：没有到 openWindow 的映射规则
§8.2 定义 hoursInput 并强调"未填写为 null，不得默认全天"（这条对，保留）；§10.3 却永远发 openWindow: null。PRD 全文没有一处说明用户填了营业时间之后要发什么。
架构 §7.2 和 §15.10 已经把结构给全了（kind: open_window、confidence: user、weekCoverageComplete: true、source: manual_input、segments[].weekdays: [] 且仅在此条件下才表示每天）。PRD 必须整段引用，否则 Codex 要么忽略该字段，要么自己发明一个 solver 会 400 的结构。
补：hoursInput 的字段形状、open < close 校验、跨午夜拒绝、以及"填写后才构造 openWindow，否则 null"的判定位置（前端映射还是 Task 5 里做）。
P0-4 validationState 与架构 verificationState 是两套枚举，且 possible_duplicate 阻断性未定义
位置	枚举
位置	枚举
PRD §8.2	ready / missing_location / out_of_city / possible_duplicate
架构 §6.3 / §15.3	fresh / stale / needs_confirmation / invalid
两套并存，Codex 会挑一套写。更要紧的是：
possible_duplicate 不是有效性状态，是提示。放进 validationState 后，§11.2 的状态图却写 → 用户修正或移除 → ready，暗示它会阻断；§13 验收里又没有对应断言。它到底阻不阻断提交，PRD 没写。
同一份 PRD 里 missing_location（§8.2）和 invalid_location（§6.3）两个名字指同一件事。
补：单一枚举 + 优先级（如 out_of_city > missing_location > ready）+ 每个值"是否阻断提交"一列；把 possible_duplicate 挪到独立的 warnings[]（非阻断），或明确它非阻断地留在枚举里。命名统一。
P0-5 缺 capacity_rejected 状态，422 之后用户不知道哪些点没排进去
§10.4 原句：
422 DAY_CAPACITY_EXCEEDED 时保留 solver 现有错误和诊断；M1 可提示用户返回清单减少点
但架构 §17.8 明确要求"根据 unplacedPoiIds 把对应条目标记为 capacity_rejected"。PRD 既没这个状态，也没说要用 unplacedPoiIds。
这在 M1 是高频路径，不是边界：M1 单日 + 默认 120/90 分钟，6 个景点 = 720 分钟 > 09:00–20:00 的 660 分钟，还没算任何路程就已经超了。用户照着 §8.5 加到 6 个点，几乎必然吃 422，然后只看到一句"请减少点"，不知道减哪个。
补：新增 capacity_rejected 状态 + 按 unplacedPoiIds 回填 + 复用 solver 的 diagnostics/actions。
P0-6 标签 schema 与架构 §17.6 不一致，卡片样式规则落不了地
PRD §5.3 的 chip 结构只有 6 个字段：key/label/selection/support/queryBehavior/tooltip。
架构 §17.6 明确"字段固定为"：额外要求 runtimeStatus、source、displayStyle，并声明"前端不根据字段名猜测样式"。
PRD §5.3 自己又写了"卡片上的真实字段与偏好标签视觉区分：实心 vs 描边"——而 displayStyle 正是干这件事的字段，PRD 却把它删了。结果就是前端要自己 if-else 猜，正是架构明令禁止的做法。
补：整段替换为架构 §17.6 的 8 字段结构，并保留 PRD 原有的"事实/偏好"文案。
P0-7 "存储已满，请导出"指向一个 M1 不存在的能力
§12 文案表：
存储已满 | 浏览器本地存储已满，请导出或删除部分收藏后重试。
但 §2.1/§2.2/§14 全都没有导出功能，M1 也没有。这句提示会让用户去找一个不存在的按钮。 同类问题还有 §13.4"损坏 JSON 不会导致页面崩溃，原始内容被备份"——备份到哪个 key、保留多久、何时清理，全没定义。
补：二选一——① 把"导出收藏为 JSON"加进 Task 3（成本很低，且能救 localStorage 这个单点存储风险）；② 改文案为"请删除部分收藏后重试"。备份键名写死（如 xwy_favorites_v1__corrupt_<ts>）+ 保留 1 份 + 提供"查看损坏数据"入口。
P1（开发前应补齐的契约、状态、异常、测试）
#	位置	问题	建议
#	位置	问题	建议
1	§10.3	只给了 POI 对象，没有完整请求包（city/adcode/start{}/startDate/dayCount/taxiAllowed/walkMaxM/walkBudgetM/pois[]）	补 draft → request 的完整映射表，含字段名、类型、默认值
2	§10.3	kind: "sight | food" 是 PRD 猜的枚举	以 solver 声明的枚举为准（可能含 other），PRD 标注"以 solver schema 为准"而非自定
3	§10.1	草稿无 TTL、无 draftVersion、无失效处理	定义 TTL（建议 24h）、过期后 /solver/ 提示"清单草稿已过期，请重新导入"
4	§10.2 step 2	"按 basketItemIds 找到有效条目"——0 条、部分缺失怎么办	三种分支：全命中预填；部分命中预填并提示缺 N 个；0 命中不预填、静默忽略草稿
5	§10.2 step 5	"在结果页或表单顶部提示默认时长"	二选一，建议表单顶部、提交前（否则用户先花掉一次求解才发现）
6	§4.2 / §9	§9 要求"去确认路线时选择目标规划城市"，但 §3 流程和 §4.2 清单抽屉 UI 都没有这个控件	在清单抽屉加"目标城市"选择器，并写清默认值来源
7	§9	"无法判断城市的手动坐标…提示用户确认"——确认后 validationState 变成什么	明确落成 ready 还是新增 needs_confirmation（架构有后者）
8	§6.2	"名称归一化""名称高度相似"无定义，不可自动化	写死：全角转半角、去空白与括号后缀、去"分店/店"后缀；相似度用 difflib ≥0.85 或编辑距离阈值；距离阈值 100m 可配
9	§6.2	分页场景下的去重没定义	明确"跨页去重需前端维护 seenKey 集合，服务端也需同页去重"
10	§7.2	缺 lastVerifiedAt / verificationSource，M2 迁移时补不齐	M1 预留字段写 null（架构 §15.3/§17.5 已要求）
11	§7.2	referenceHours 无时间戳，违反架构 §6.2"缓存必须标记时间"	改为 {rawText, fetchedAt, source}，并注明"仅展示，不参与 solver 判定"
12	§7.2	tempFingerprint 生成算法未定义	写死：`hash(normalize(name)+'
13	§8.3	表里有 other 40 分钟，但 M1 只有 sight/food 两个入口	删掉，或补"手动添加可选'其他'"
14	§8.3	"后续重新导入草稿或从 solver 返回时"——solver 不返回 basket，这条路径不存在	删掉"从 solver 返回"
15	§8.4	"调用 /solver/geocode 补坐标"无端点契约、无失败分支	补入参/出参/失败码，以及"解析到多个候选时让用户选"
16	§8.5	"清单达到 6 个时禁止继续加入"与架构 §16.4"自动分天的点不提前判定单日是否超限"冲突；且默认时长下 6 点必然 422	保留硬计数（允许），但改文案为"单日建议 3–4 个点，最多 6 个"，并注明这是 M1 单日 UI 简化、偏离架构 §16.4
17	§8.5	"全程最多 18 个"在 M1 单日下不可达	说明"18 为 dayCount≥3 时适用，M1 单日不触发"
18	§5.4	relaxedFilters.reason 只有一个值 NO_RESULT_AFTER_SOFT_FILTERS	补 NO_RESULT_AFTER_ALL_RELAX，并补"仅移除二级分类"的对应文案
19	§5.1 / §7.2	§5.1 示例 facets 有值，§7.2 收藏时存 facets: {}	明确收藏时快照当时的 facets/preferences（架构 §16.5 要求保留完整 classification）
20	§5.4	后端未校验"最多 3 个筛选"	加 400 INVALID_FILTERS（架构 §15.2 已要求）
21	§14 Task 1	未说明 catalog 是"只含 7 个开放项"还是"全量 + experimental 标记"	按架构 §17.14 写死：全量入 catalog，未开放项标 experimental，catalogVersion 随结构变化递增
22	§14 Task 2/3	Task 2 要"先接本地 store"，但 store 在 Task 3 才建	调序为 1→3→2，或 Task 2 明确用 stub
23	§13.3	"solver 成功返回后展示现有时间轴、矩阵和冲突操作"依赖真实高德，自动化必 flaky	拆成两层：(a) mock 高德的契约测试，断言请求体字段与响应渲染；(b) 人工冒烟走真实链路
24	§13.4	"不提交、不推送 Git"不是产品验收项	移到"工程约束"，不进验收 checklist
25	§12	缺三条高频文案：草稿过期、清单已变更需重新导入、部分条目失效	补入文案表
P2（可后置）
§4.1 / 只写"增加'发现地点并精排'入口"，架构 §16.9 要求两个并列入口（跨城灵感行程旧版 / 本地逐日精排新版）。M1 先做一个入口可接受，但建议文案先对齐。
§2.2 "M1 只单日、后端多日保留"——若用户在 solver 表单把天数改成 3，§8.5 的"6 个"口径就失效了。建议加一句"清单上限随 solver 表单 dayCount 变化，explore 侧固定按单日 6 个提示"。
§7.3 "M1 至少按指纹去重"——手工添加的同店（无 providerPoiId）与搜索结果（有 ID）仍是两条，M1 接受，但建议加入清单时给一次"可能重复"提示。
手动添加的 category 由用户二选一（景点/美食），PRD 未写这个 UI 动作。
§6.1 评分展示：需说明 rating 为 0/空/异常值时不渲染。
用户输入（名称、地址、备注）一律纯文本渲染，禁止 innerHTML 拼接——建议写进工程约束。
§11.3 状态流转图可以补一张"收藏 / 清单 / 方案"三泳道图，减少 Codex 对"取消收藏是否影响清单"的再推理成本（现有文字已正确，只是不够直观）。
明确建议保留（下一轮不要动）
这些是这份 PRD 里做对且经过架构多轮论证的部分，改动只会引入回归：
§10.3 "不向 solver 发送 mealPeriod、classification、favoriteId 等未声明字段" —— 直接规避严格校验失败，必须保留。
§8.5 "只做前端硬计数，不预测装箱" —— 与架构 §15.5 一致，是前几轮反复确认过的纪律。
§7.3 "爱心是唯一收藏操作；不实现双击收藏" —— 与架构 §15.9 一致。
§8.2 "dayIndex 始终为 null，不展示分天选择" —— M1 单日，正确。
§8.3 "不得用默认值覆盖用户已修改值" + stayMinSource —— 正确且必要。
§11.3 "infeasible 文案必须保持'当前 P0 策略下未找到安排'" —— 这是 v23 一直守住的口径，不能退化成"无解"。
§9 "跨城不误杀、无法判断时让用户确认" —— 与架构 §17.4 一致。
§10.4 "前端数量限制不能替代 solver 校验" —— 正确。
§5.3 "真实字段实心 / 偏好描边"的区分原则 —— 原则对，只是字段要按 P0-6 补全。
§2.2 "不删旧 Dify、不删 /api/travel-plan*" —— 正确的兼容边界。
§12 "本地存储损坏时备份并重置，避免页面打不开" —— 原则对，补备份键名即可。
§2.2 M1 明确排除住宿、账号、云同步、用餐优化 —— 范围控制到位，不要因评审意见扩张。
一句提醒
P0-5（capacity_rejected）和 P1-16（6 点文案）这两条，本质是同一个产品陷阱的两面：M1 单日 + 120/90 分钟默认停留，装不下 6 个点。建议在 §8.5 直接把默认场景说清楚——"单日建议 3–4 个点"，这比事后解释 422 便宜得多。
需要我把上面 7 条 P0 直接改写成可以替换进 PRD 的具体段落吗？