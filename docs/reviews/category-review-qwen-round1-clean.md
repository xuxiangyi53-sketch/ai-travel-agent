我读完了你附的 PRD 全文和这份评审背景包。结论先说在前面：现在不能进入开发，因为 PRD v1.0 与你已经拍定的产品方向是互相矛盾的，而且矛盾点正好落在最贵的两处——载体页面和住宿契约。
结论
不能进入开发。 需要先做两个决策裁决，再出 PRD v1.1。
理由有三条：
载体冲突：背景包第 1 节写的是「不是另做一个新产品，而是在原有 /travel 的候选卡片、详情弹层、3D 地图上完善」；而 PRD 第 2.1 节第一条必做项是「新增 /explore/ 发现页」，第 4.1 节还把 /explore/ 定为独立路由。这正是你此前明确否决的「另起独立产品」，PRD 把它写成了 M1 的核心。
范围冲突：背景包 1.3 强调「住宿只要被选中就参与行程规划」，1.2 的主流程是 Day1/Day2 + 3D 地图；PRD 则把住宿推到 M2、多日 UI 推到 M2、3D 地图推到 M3、M1 只做单日。如果住宿与多日的数据契约不在 M1 定型，M2 一定返工 solver 的 kind、dayIndex、时间窗模型。
契约未定：PRD 通篇没有 Dify 侧的任何改动，但页面卡片的数据来源是 Dify 的 cards_json；同时 PRD 又要求「复用 /solver/place 和 /solver/geocode 做 POI 搜索」。这等于默认存在两个 POI 数据源（Dify 候选 vs 高德实时），却没有定义谁是主源、ID 怎么对齐。背景包第 5 节问的正是这件事，PRD 没有回答。
一句话：PRD 是一份「独立发现页 + 单日 + 只有景点美食」的合格文档，但交付的不是你要的产品。
P0（不解决会做错方向或数据不可用）
P0-1 载体必须裁决：/explore/ 独立页 vs /travel 内嵌
问题：PRD 新增 /explore/ 作为发现+收藏+清单的唯一入口，用户从 / 进去，再跳 /solver/。这形成「首页 → 发现页 → 求解页」三段跳，正是背景包第 3.1 节批评的「三个割裂页面」。
为什么 P0：这决定了 M1 全部前端工作量落在哪个模板上。做在 /explore/ 上，M2 要整体搬家；做在 /travel 上，/explore/ 现有的 store.js 只需抽成模块。返工量是整份 PRD 的前端部分。
建议：
M1 只做一个页面载体：/travel。在 /travel 内新增「候选 / 收藏夹 / 本次清单」三态抽屉，卡片复用现有海报网格与详情弹层。
/explore/ 降级为纯迁移来源：把 static/explore/store.js 抽成 favorites-store.js + basket-store.js 两个无 DOM 依赖的模块，/travel 与（如仍保留的）/explore/ 共用；/explore/ 可暂留但不作为入口、不投入新功能。
/solver/ 的定位改为「被 /travel 调用的求解能力」，M1 允许以草稿桥接方式跳转（PRD 第 10 节这段设计是对的，可保留），但 M2 必须内联成 /travel 的结果区。
验收项改为：从 /travel 候选卡片点爱心 → 收藏夹勾选 → 生成 Day 结果，全程不离开 /travel（M1 可只对「生成」一步例外）。
P0-2 住宿与多日的契约必须 M1 冻结（可以 M1 不实现 UI）
问题：PRD 2.2 把「住宿搜索/收藏/路线锚点」整块推到 M2，8.2 的 BasketItem 没有 kind=hotel，10.3 的请求映射只有 sight | food。
为什么 P0：住宿不是加一个 kind 就完事，它会反向改 solver 的排程骨架——每日起点/终点、入住退房时间点、停留时长为 0 的「锚点型 POI」、多晚同店与逐晚换店。这些一旦 M1 按「sight/food 二元 + 固定 09:00–20:00 收束」写死，M2 就是重写递推器，而不是扩展。
建议（M1 只冻结，不实现 UI）：
kind 枚举 M1 就定为 sight | food | hotel，BasketItem 增加 role: 'visit' | 'meal' | 'lodging' 与 anchorFor: dayIndex[]（M1 恒为 null）。
请求映射里预留但不发 role/anchorFor（与 PRD 10.3「不发送未声明字段」的原则一致），只在 solver 侧把参数 schema 与校验提前放宽，避免 M2 改协议版本。
明确三个语义写进契约（不是写进代码）：住宿停留时长按「入住 30min + 退房 20min 的操作时间」计，不按景点停留计；住宿是每日时间轴的端点而非中段点；多日默认同一酒店住满，允许逐晚覆盖。
餐厅：M1 已有 mealPeriod 却「只存不发」，建议改为发给 solver 但只做软排序（把午餐点排在 11:30–13:30 邻域、晚餐点排在 17:30–19:30 邻域，冲突不报错只降权）。这样 M2 不必改协议，只是把降权改成硬窗。
P0-3 分类契约两套口径必须合并
问题：背景包 2.1 是 primaryCategory / secondaryCategory / tags[]；PRD 5.1 是 primaryKey / secondaryKey / facets{} / preferences[]。同名不同构，且 PRD 的 facets 是互斥单值、preferences 是多选，背景包的 tags 是扁平数组。
为什么 P0：这是 Dify 输出、Flask 解析、前端筛选、solver 请求四层共用的字段。两套并存，等于 Dify 按 A 输出、前端按 B 读，直接白屏或全空筛选。
建议：以 PRD 的 facets（互斥组单值）+ preferences（多选）为最终形态，理由很硬：它天然解决了背景包第 2 节担心的「人均低 + 人均高同时出现」——互斥组是数据结构层面的约束，不是 prompt 层面的祈祷。然后：
用一张 facets.json 定义互斥组：fee: [free, paid]、price: [low, mid, high]、spice: [spicy, mild]、dining: [dine_in, takeaway]、queue: [queue, reservable]、indoor: [indoor, outdoor]、party: [family, couple, business]、parking: [parking, no_parking]。每组至多取一值。
筛选端允许跨组多选（价格=低 + 室内），但同组多选直接在前端互斥禁用，而不是靠后端过滤。
Dify 输出时按组做 schema 校验：同组出现两值 → 整组置 null 并打 needsReview，不要猜。
背景包的 tags 一词从文档中废弃，避免第三套口径。
P0-4 双数据源与 poiId 稳定性未定义
问题：/travel 的卡片来自 Dify cards_json，PRD 的发现页卡片来自高德实时搜索（复用 /solver/place）。同一个「洗马河公园」可能以两个 ID、两份字段、两种分类出现；PRD 7.2 只有 providerPoiId + tempFingerprint，没说 providerPoiId 失效/变更时怎么办。
为什么 P0：收藏、清单、solver 请求、去重四处都靠 ID 串联。ID 不稳 → 收藏重复、清单重复、solver 里同点出现两次、取消收藏后清单变孤儿。
建议：
定义应用层主键 poiKey：amap:{providerPoiId}，无 ID 时 fp:{sha1(名称归一化 + lat.toFixed(5) + lng.toFixed(5))}，手工点为 man:{uuid}。
收藏、清单、solver 请求一律用 poiKey，providerPoiId 只作为其中一段。这样 M2 做 ID 回填时只是把 fp:* 合并进 amap:*，不改外部接口。
Dify 侧必须输出 poiKey（或至少稳定输出高德 POI ID）；拿不到就输出 fp 需要的四元组。这条必须在改 Dify 前定死，否则前端只能自己再算一遍、算法一改就全量错位。
明确主数据源：M1 起，发现与筛选以高德实时为主源，Dify 候选只做「推荐位/首屏预填」，两者合并时以 poiKey 去重、高德字段优先、Dify 的分类与亮点作为补充。
P0-5 分类无法映射时的兜底缺失
问题：PRD 5.2 只有 3+4 个开放分类，没有「其他」，也没写高德 typecode 映射不上时怎么办。
为什么 P0：高德返回的 POI 里，大量类型（如「公司企业」「道路附属」「医疗」）落不进这 7 个类。没有兜底，这些结果会静默消失，用户搜「普洱」看到 5 条，实际有 40 条，属于数据可用性事故。
建议：
建立 typecode → primaryKey 映射表（高德六位码，如 110000 风景名胜、050000 餐饮服务），映射优先于关键词。这点很关键：用「城市休闲」当关键词去搜高德基本搜不出东西，用 typecode 才稳。
关键词只作为二级细化与弱偏好（soft_query）使用，不作为主检索手段。PRD 5.4 的四级放宽策略方向对，但第 1 级写的是「城市 + 主/二级分类核心词」，应改为「城市 + typecode」。
映射失败 → 归入 other，在结果区折叠展示（「另有 12 个未分类地点」），可收藏、可加入清单，不进筛选。绝不丢弃。
needsReview 只用于 Dify 输出侧（分类置信度低/同组冲突），前端不需要展示这个字段。
P1（影响稳定性或后续扩展）
收藏夹「不提供二级筛选」与主流程冲突。PRD 4.2 明确写收藏夹只有景点/美食两组、不提供二级筛选；背景包 1.2 主流程是「进入收藏夹做二次筛选」。这不是措辞差异，是功能缺失——收藏夹是长期池，几百条时不筛等于不可用。建议 M1 收藏夹就带上与搜索页同一套 chips（复用同一组件、同一 catalog），只是数据源换成本地数组。
Favorite 结构缺 tombstone，跨标签页会复活已删数据。PRD 7.2 的字段只有 createdAt/updatedAt，7.3 只讲幂等。两标签页同时打开，A 删收藏 → B 的 storage 事件若按「合并取并集」处理，删除会被 B 写回。背景包 3.3 提到 store.js 已有 tombstone 机制，PRD 却把它丢了。建议：Favorite 与 BasketItem 都加 deletedAt: string | null，删除写墓碑而非 splice，合并规则为「同 poiKey 取 updatedAt 较新者，deletedAt 非空即视为删除」，墓碑保留 30 天后清理。
/solver/place 能否承担发现页搜索，未验证。PRD 14 节 Task 2 直接写「复用 /solver/place 和 /solver/geocode」。但这两个接口是为求解器服务的：是否支持分页、是否返回评分/图片/营业时间/adcode、是否有 typecode 过滤、限流配额多少，PRD 一句没写。这是 M1 最大的技术未知项，应在 Task 1 之前先做一个 30 分钟的接口探针，把返回字段列表落成文档；不够就新开 /explore/search 代理（同源、服务端藏 key），而不是硬塞进 solver 接口。
单日 6 个点的上限与「09:00–20:00 走完」自相矛盾。6 × 120min = 12h 纯停留，加交通必然超窗。PRD 8.5 说「能否走完以 solver 返回为准」，实际结果是用户加满 6 个、提交、得到 infeasible，体验很差。建议：上限仍 6，但前端实时算一个粗预算（Σ stayMin + 0.6 × 直线距离和 / 步行速度）与 11 小时比较，超过 8 小时就黄条提示「当前组合预计 X 小时，可能超出可用时间」，不阻断。18 个全程上限在单日 UI 下是死约束，M1 删掉或标注「M2 启用」。
「过 09:00 不能提交当日」依赖 solver 的出发时刻语义，PRD 未确认。这条规则成立的前提是 solver 固定 09:00 出发且不接受 startTime。如果 solver 其实支持传出发时间，这条限制就是错的（用户 10 点出发玩到 21 点完全合理）。需在 PRD 补一句「solver 当前不支持自定义出发时刻，故以 09:00 为默认出发」并列入 M2 待办。
support × queryBehavior 的 4×3 枚举是过度设计。PRD 5.3 定义 verified | query_intent | user_only 三值 support 与 hard_filter | soft_query | rank_only | display_only 四值 queryBehavior，组合出 12 种可能。M1 只有高德一个数据源，实际只会用到 query_intent + soft_query 一种（verified 没有设施数据源支撑，hard_filter 没有任何 chip 该用）。建议 M1 简化为 {key, label, group, type: 'soft' | 'display'}，把 4×3 矩阵留到有真实设施数据（美团/酒店设施）时再引入。同理 catalogVersion 与 schemaVersion 两个版本号并存，M1 没有迁移场景，保留一个即可。
手动 POI 的指纹算法未定义。7.3 说「使用本地指纹 ID」「M1 至少按指纹去重」，但没说指纹怎么算。名称「普洱学院」与「普洱学院(东门)」、坐标精度 4 位与 6 位，都会导致重复。建议在 P0-4 的 poiKey 里统一：名称去空白/全半角归一/去括号后缀，坐标固定 5 位小数，哈希 sha1 取前 12 位。
草稿桥接缺并发与陈旧校验。xwy_plan_draft_v1 只有 updatedAt，没有 basketRevision。用户从 /solver/ 返回清单删了两个点，再点「去确认路线」，草稿里的 basketItemIds 会包含已删条目，/solver/ 预填时就少点且无提示。建议草稿加 basketRevision，导入时比对，不一致则提示「清单已变更，已按最新清单重新导入」。
没有性能与配额预算。搜索首屏耗时、图片懒加载策略、高德 key 的 QPS 与日配额、限流后的降级（PRD 12 节只有一句「地点服务暂时不稳定」）。建议补：首屏 ≤ 1.5s 出骨架屏、搜索 300ms 防抖、图片 loading="lazy" + 统一占位、高德返回 CUQPS_HAS_EXCEEDED_THE_LIMIT 时降级到缓存/手动添加并提示重试间隔。
P2（体验优化）
爱心动效 + 撤销 toast 已有设计，补一条：撤销窗口内重复点击不应产生两条记录（用 pendingUndo 单槽）。
卡片信息密度：M1 卡片字段有 7 项，移动端单列会很长。建议折叠「地址」为单行省略 + 点击展开，「营业时间」只在详情弹层出现。
收藏夹与清单抽屉的互斥：两个抽屉不要同时可开，移动端改为底部 sheet 二选一，避免遮挡结果区。
空结果页给「附近 3 个同类推荐」，比只给「清空筛选」更能留住人。
键盘与无障碍：chips 组用 role="group" + 方向键移动，爱心用 aria-pressed，抽屉焦点陷阱。M1 至少做到爱心和 chips 可键盘操作。
卡片右上角显示「收藏于 12-15」这类时间戳，帮助用户在几百条收藏里做二次筛选判断。
清单条目支持拖拽排序（M1 可只做上移/下移按钮），为 M2 的「手动调整后触发重算」铺路。
Dify 改造清单
节点/环节	处置	说明
节点/环节	处置	说明
开始节点	保留现有 10 个字段，新增 poiKey 无关；meituan_result 维持 "{}" 兼容	M1 不改输入契约
高德关键词查询	改：主检索从关键词改为 types（typecode）+ 关键词兜底	这是分类可用性的根
美团 HTTP（景点/美食）	保留，串行/降级策略不变	已被限流教训验证过
住宿 MCP 查询	保留但标记为 M2 启用，输出结构里就带上 role: 'lodging'	现在不打勾，但别删，删了 M2 要重搭
门票 1–6 并行 LLM 节点	改造为分类节点：从「写推荐文案」改为「按 catalog 输出 primaryKey/secondaryKey/facets」	这是 M1 唯一必须动的 LLM 侧
汇聚归一	新增分类校验与兜底：枚举外 → other；同组冲突 → 该组置 null + needsReview	校验必须在 Dify 内做一次，Flask 再做一次
生成 CARDS_JSON	保留，扩展 item 字段：加 poiKey、classification{primaryKey,secondaryKey,facets,preferences}、catalogVersion	不要新开 taxonomy_json 顶层键，双结构更难兼容
整合每日旅行草案 / 行程输出	M1 停用（不删），输出置空字符串	排程权交给 solver，但保留回滚能力
输出节点	保留 cards_json（v3）、itinerary_json 置空、itinerary_text 置空	Flask 侧按 cards_json.version 分支解析
必须在改 Dify 前定契约的三件事（这三条不定，Dify 改完就白改）：
poiKey 的构成规则与 Dify 是否能稳定拿到高德 POI ID；
classification 的字段名与枚举表（含 facets 互斥组定义、other 兜底）；
cards_json 的版本号策略——建议 version: 3，Flask 对 version < 3 走旧解析器、>= 3 走新解析器，缺字段一律降级为 null 而非抛错。
分类做在一个节点还是三个节点：建议三个（景点/美食/住宿各一个，紧跟各自查询节点之后），理由不是准确率而是失败隔离——一个分类节点超时只丢一个类目的分类字段，页面还能用 typecode 兜底；合成一个节点则整页卡片失去分类。延迟上三者并行，与现有「门票 1–6 并行」结构一致，不增加关键路径。
后端与前端改造清单
Flask 解析与校验
app.py 增加 cards_json v3 解析分支，对 classification 做白名单校验（枚举外丢弃、facets 同组多值置 null）。
新增 catalog.json（或 Python 模块）作为唯一枚举源，Flask 与前端共用同一份；前端通过 /api/catalog 取，避免前后端各写一份。
新增 /explore/search 代理（若 /solver/place 字段不足）：服务端持 key、做 typecode 映射、做去重、做放宽降级，返回带 relaxedFilters 的结构。
收藏/选择状态
抽 favorites-store.js / basket-store.js / plan-draft-store.js 三个无 DOM 模块，供 /travel 与 /explore/ 共用。
三处都加 deletedAt 墓碑 + storage 事件合并；配额写满时降级为「内存态 + 提示导出」，不静默丢数据。
状态拆两层确认：favorite（长期池）与 basketItem（本次选择）已经是两个 store，PRD 这点是对的；但要在 UI 上强化——收藏夹里每条都有独立的「加入本次」按钮，不做「全选收藏入清单」，只做「全选当前筛选结果」且需二次确认（「将 12 个地点加入本次清单？」）。
solver 类型与排程
kind 扩为三值（M1 只发两值）；参数 schema 提前接受 role/mealPeriod/anchorFor 但忽略未知语义。
mealPeriod 改为「发送 + 软排序」，不进硬约束。
住宿相关：M1 只在 schema 与文档层面预留，代码不实现。
/travel 页面与 3D 地图回接
候选阶段不初始化地图容器（display:none 里初始化 WebGL 会拿到 0 尺寸上下文）；在用户点「生成行程」、结果返回后再 new 一次。
地图实例做单例 + dispose()：重算前先销毁旧标记与旧实例，避免 WebGL 上下文泄漏（浏览器上限约 16 个，泄漏 3 次就黑屏）。
右侧栏顺序以 solver 返回的 timeline 为准；M1 只读，不允许手动调序（调序 = 触发重算，M2 再做）。
原有两点路线、交通方式切换、高德导航链接保留为地图工具的独立功能，不与每日时间轴绑定，避免两套交互互相打架。
里程碑
M0（1–2 天，必须先做）· 契约冻结
产出三份可签字的东西：catalog.json（枚举 + 互斥组 + typecode 映射 + other 兜底）、poiKey 规则、cards_json v3 字段表。同时跑一次 /solver/place 接口探针，把真实返回字段列表落文档。M0 不通过不开工。
M1a（后端/数据，可与前端并行）· Dify 分类化
Dify 三个分类节点 + 校验兜底 + cards_json v3 输出；Flask v3 解析分支 + /api/catalog；旧行程节点停用但保留。验收：老页面在新 Dify 输出下不白屏、旧版本 cards_json 仍可解析。
M1b（前端）· /travel 内嵌三态
卡片爱心 + 收藏夹抽屉（含与搜索页同套 chips 的二次筛选）+ 本次清单抽屉（停留/必去/用餐备注/跨城/缺坐标）+ 草稿桥接。不新建 /explore/，/explore/ 仅做 store 抽取的来源。
M1c（联调）· 单日闭环
/travel 候选 → 收藏 → 勾选 → 草稿 → /solver/ 预填 → 时间轴结果。验收用普洱真实 POI 走通全链路，含一次跨城、一次缺坐标、一次容量超限。
M2 · 住宿入 solver + 多日 UI + 结果回 /travel
住宿 role=lodging 实现、每日端点锚定、Day1/Day2 时间轴、mealPeriod 升级为硬窗、solver 结果内联到 /travel（不再跳页）。
M3 · 3D 地图回接 + 真实 polyline
地图在结果区初始化、单例管理、与每日时间轴联动、两点路线共存。
M4 · 服务端化
SQLite + 匿名设备会话 + 跨设备同步 + POI 懒刷新 + fp:* 回填 amap:*。
必须由产品/用户确认的问题
PRD v1.0 与评审背景包同日（2026-12-15）但方向相反，哪份是准？ 如果背景包的方向为准，PRD 的 /explore/ 独立页必须删掉重写；如果 PRD 为准，那背景包 1.1 的「不另做新产品」需要你明确撤回。这条不答，后面全是空转。
住宿 M1 是「完全不碰」还是「冻结契约不实现 UI」？ 我强烈建议后者。你如果坚持 M1 完全不碰，请确认接受 M2 重写 solver 排程骨架的成本。
M1 是否接受「单日 + 无 3D 地图」作为中间态？ 背景包 1.1 要求地图「在生成 Day 规划后再出现」，PRD 推到 M3。折中方案：M1 结果区先出时间轴 + 二维静态路线，M3 换 3D。
/explore/ 是保留、隐藏还是删除？ 三选一，影响 store 抽取方式与路由表。
收藏夹要不要二级筛选？ PRD 说不提供，主流程说要。我建议提供（复用同一套 chips）。
发现页的 POI 主源是高德实时还是 Dify 候选？ 我建议高德实时为主、Dify 候选为推荐位。若你要以 Dify 为主，则 Dify 必须承担分页与分类，改造量翻倍。
「过 09:00 不能提交当日」是否接受？ 前提是 solver 不支持自定义出发时刻。若不能接受，M1 需加 startTime 参数，属于 solver 侧改动。
单日 6 个点的上限是否合理？ 按默认停留算必然超窗，建议降到 5 或改为「软预算提示 + 不硬封顶」。
最后提一句文档层面的问题：这份 PRD 本身的完成度很高（状态机、异常文案、验收清单、任务拆分都在），问题不在写得好不好，而在它回答的是「如何做一个独立发现页」，而你问的是「如何在已有旅行页上把候选、收藏、排程串起来」。这两件事的产品形态差得很远，越早裁决越省钱。
需要我把上面的 P0/P1 整理成一份可直接分派给开发的 Word 或 Excel 问题清单吗？