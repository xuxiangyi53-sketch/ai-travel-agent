下面按你要求的结构直接给出评审结论。总体判断：方向成立，可以进入开发，但当前方案有 4 个 P0 级结构性缺口，不在改 Dify 前定契约就会返工。最大的风险不是分类枚举本身，而是：Dify 输出契约、poiId 身份、住宿 solver 语义、收藏/选择双状态这四件事没有先冻结。

结论

方案可进入开发，但必须先做一次"契约冻结"再动 Dify。 主链路"候选生成 → 分类筛选 → 详情收藏 → 收藏夹二筛/勾选 → solver 排程 → Day 结果 + 3D 地图"是成立的，且比独立发现页/iframe 方案更符合用户"在原网站上完善"的意图。但当前背景包里有几处自相矛盾或未定义的地方，会导致前后端和 Dify 三方各自假设不同：

分类字段说"每个地点只加三个字段"，但没定义分类归属哪个 domain（景点/美食/住宿三套枚举重叠，如"夜市"、"古村民宿"）；

收藏夹二筛后"勾选本次规划"与"收藏即候选池"的双状态没有在数据层落成两个独立字段；

住宿"必须参与规划"但没有给出多日行程中住宿日期/退房/入住的最小表示，solver 现有 kind=sight|food 无法承载；

Dify 输出契约是"改 cards_json 内 item"还是"新增 taxonomy_json"没有定论，而这是所有下游改造的前置依赖。

以下按 P0/P1/P2 展开。

P0（不解决会做错方向/数据不可用）
P0-1 分类契约缺少 domain 隔离，三套枚举重叠会导致筛选串类

问题：景点/美食/住宿三套一级分类各自独立，但存在明显跨域重名——"夜市"同时是景点夜游二级和美食街区二级；"古村民宿"同时是景点乡村田园二级和住宿民宿二级；"温泉"既是景点冰雪温泉二级又是度假村二级。如果存储只有 primaryCategory/secondaryCategory/tags，筛选"夜市"时无法区分是景点夜市还是美食夜市，收藏夹跨域合并时也会把两类混在一起。

为什么是 P0：分类是筛选和收藏二筛的地基，domain 缺失会让筛选结果不可解释，且后期补 domain 要回填所有已存收藏和 Dify 输出。

修改建议：

每个 item 增加 domain: "sight" | "food" | "hotel"，与 primaryCategory 一起构成唯一分类键；

筛选端的一级/二级多选按 domain 分 tab 独立筛选，不跨域合并；

跨域映射（如"夜市"在景点和美食各有一条）不做自动合并，只在 UI 上允许用户同时勾选两个域的"夜市"。

建议直接复用现有 Tab 结构（景点/美食/住宿），把 domain 作为 Tab 的底层字段，而不是新造一层。

P0-2 缺少稳定 poiId，收藏/草稿/solver 三处 ID 会各自生成、无法合并

问题：背景包第 4.3 节明确"Dify 不感知用户收藏"，第 3.3 节 store.js 有"跨标签合并、删除 tombstone"，但没有定义 poiId 的生成规则。如果前端用 name+address 哈希、solver 用草稿内自增 ID、Dify 输出又没有稳定 ID，那么同一家店在收藏夹、本次清单、solver 请求里会是三个不同 ID，跨标签合并和 tombstone 全部失效。

为什么是 P0：收藏是长期状态，ID 不稳定等于收藏无法持久化、无法去重、无法与 solver 结果回接。

修改建议：

Dify 侧：优先使用数据源原生 ID（美团 poiId / 高德 poiId / 酒店 hotelId）；没有原生 ID 时由 Dify 生成 poiId = domain + "_" + hash(name + address + lnglat)，并在输出契约里声明"poiId 一旦生成不再变化"；

前端：只信任 Dify 输出的 poiId，本地不再二次生成；若 Dify 缺失 poiId，前端用同一套哈希规则兜底，但要在 item 上标记 poiIdSource: "dify" | "client"；

solver 请求里 poiId 作为主键透传，结果回接用 poiId 而非数组下标。

这条必须在改 Dify 前定契约，否则收藏数据会污染。

P0-3 住宿 solver 语义未定义，现有 kind=sight|food 无法承载"多日住宿锚点"

问题：用户明确"住宿只要被选中就参与规划"，但背景包第 3.4 节说 solver 现有 kind 只有 sight|food，第 5 节又抛出"只选 1 个酒店多天怎么算"、"退房后行李是否影响路线"等未决问题。当前没有任何字段能表达"这个酒店住哪几晚"。

为什么是 P0：住宿是用户明确纠偏的点，如果 solver 先按 sight 处理（固定停留时长、09:00–20:00 收束），会得出"酒店只停留 1 小时"这种荒谬结果，整个"住宿参与规划"就是假的。

修改建议（最小可行建模，不追求完美）：

solver 请求 item 增加 kind: "sight" | "food" | "hotel"；

hotel 增加 checkInDay / checkOutDay（1-based，缺省为"全程同一酒店"），以及 nights；

排程模板区分：

sight：固定停留时长，落在 09:00–20:00 内；

food：用餐时间窗约束（午 11:30–13:30 / 晚 17:30–19:30 二选一或由 solver 选），停留 45–90 分钟，不作为普通游玩点；

hotel：作为每日终点锚点，Day N 的最后一段路线收束到酒店；checkInDay 当天允许"入住"作为软约束（不占游玩时长），checkOutDay 当天允许"退房"作为起点锚点；不占 09:00–20:00 游玩窗口。

多日默认：用户只选 1 个酒店 → 默认全程同一酒店入住 travel_days - 1 晚；选多个酒店 → 要求用户为每个酒店指定 checkInDay，否则 solver 拒绝并返回 infeasible: "hotel_dates_required"。

行李/退房位置影响路线第一阶段不做，标记为 P2，避免过度设计。

这条必须在改 Dify 前定契约（至少定 kind 和 checkInDay/checkOutDay 字段名）。

P0-4 收藏与"本次规划选择"未拆成两个独立状态，二筛后"全选"会误排

问题：背景包第 1.2 节说"收藏夹不是所有收藏自动进入行程"，第 5 节问"是否应拆成 favorite 与 selectedForTrip"，但第 3.3 节 store.js 现有只有 xwy_explore_favorites_v1 和 xwy_route_basket_v1 两个 key，没有明确 basket 里存的是"选中项"还是"收藏子集"。如果二筛后 UI 提供"筛选结果全选"，很容易把整个收藏池塞进 basket。

为什么是 P0：这是用户明确纠偏的交互点（"收藏是长期候选池"），状态模型错了会导致每次规划都把全部收藏排进去。

修改建议：

明确两个独立状态：favorite（长期池，可跨行程）与 selectedForTrip（本次清单，带 tripId 或 draftId）；

basket 结构从"收藏子集"改为"显式选中的 poiId 集合 + 顺序 + 必去标记"，与 favorite 无包含关系；

收藏夹二筛 UI 的"全选"只作用于当前筛选结果，且默认不自动加入 selectedForTrip，需要用户再点"加入本次规划"二次确认；

提供"从收藏夹移除"与"从本次规划移除"两个独立操作，tombstone 分别记录。

这条必须在改 Dify 前定契约（至少定 selectedForTrip 的持久化 key 和 tripId 语义），因为 Dify 不感知收藏，但后端若要加收藏表需要提前定表结构。

P1（影响稳定性或后续扩展）
P1-1 互斥标签需要"维度"建模，不能只靠 prompt 约束

问题：第 2.1 节说"互斥标签在同一维度内只能单选，例如价格低/中/高"，但没有定义维度的数据结构。如果只靠 Dify prompt 说"不要同时输出人均低和人均高"，LLM 仍可能输出，且前端无法校验。

建议：

在分类契约里增加 tagDimensions 声明（可以是全局静态表，不必 Dify 输出）：price: ["低","中","高"]、spicy: ["辣","清淡"]、dining: ["堂食","外带"]、queue: ["需排队","可预约"]；

Dify 输出 tags 后，Flask 解析层做互斥校验：同一维度出现多个值 → 保留置信度高者或全部丢弃并标 needsReview: true；

前端筛选端互斥标签用 radio 而非 checkbox。

互斥校验放 Flask 而非 Dify，因为 Dify 节点失败隔离差，校验放后端可统一兜底。

P1-2 分类应由"按域分别分类"而非"单一 LLM 节点统一分类"

问题：第 5 节问"一个 LLM 节点统一分类 vs 各自查询后分别分类"。当前画布是"门票 1–6 等并行 LLM/代码处理节点 → 汇聚归一"，已有按域并行的结构。

建议：

沿用按域并行：景点查询后接景点分类 LLM、美食查询后接美食分类 LLM、酒店查询后接酒店分类 LLM，各自只面对一套枚举（7 个一级 + 最多 3 个二级），prompt 更短、准确率更高、单节点失败不影响其他域；

汇聚归一节点只做校验 + 兜底（枚举外 → primaryCategory: "其他" + needsReview: true；置信度低于阈值 → needsReview: true）；

不建议单节点统一分类：三套枚举共 21 个一级 + 60+ 二级，单 prompt 容易串类，且一个节点失败全盘失败。

分类置信度：Dify 输出 classificationConfidence: 0–1，低于 0.6 标 needsReview，前端在卡片角标提示，不阻塞展示。

P1-3 输出契约建议"cards_json item 内嵌分类字段 + 顶层 taxonomyVersion"

问题：第 5 节问"item 内嵌 vs 新增 taxonomy_json"。新增独立 taxonomy_json 会导致卡片和分类两处数据需要按 poiId 关联，前端要多一次 join，且旧版 Flask 兼容成本高。

建议：

在现有 cards_json 每个 item 内嵌 domain / primaryCategory / secondaryCategory / tags / poiId / classificationConfidence / needsReview；

顶层增加 taxonomyVersion: "2026-12-15" 和 schemaVersion: "cards_v3"；

Flask 解析层做向后兼容：缺 schemaVersion 或 schemaVersion < v3 时，按旧逻辑解析，分类字段全部置 null，前端筛选 Tab 降级为"仅按 domain 筛选"（domain 可由 item 所在数组推断：sights.items → sight）；

这样 Dify 发布新版本后旧缓存仍可渲染，不会白屏。

不新增 taxonomy_json，避免双源真相。

P1-4 旧 Dify 每日草案节点的去留：停用而非删除，保留回滚能力

问题：第 5 节问"整合每日旅行草案等节点是彻底删除还是保留"。直接删除会失去回滚能力，且历史缓存 itinerary_json 还在。

建议：

停用（画布上断开或加条件分支）"整合每日旅行草案"、"行程输出"两个节点，不删除；

保留 cards_json 生成链路和候选清洗/分类节点；

输出节点改为只输出 cards_json（v3）+ 可选 itinerary_json（标记 deprecated: true）；

Flask 侧 _run_travel_plan() 解析时忽略 itinerary_json，只消费 cards_json；

这样若 solver 上线后发现严重问题，可在 Dify 侧一键恢复旧草案链路，不必重搭工作流。

P1-5 /explore 与 /solver 的复用边界要明确：数据层复用、页面不跳转

问题：第 3.1 节说"应把稳定数据层/求解能力迁回或嵌入 /travel，而不是继续强化独立页面跳转"，但没有给出哪些模块迁、哪些留的清单。

建议（最小迁移）：

迁回 /travel：store.js 的收藏/清单/tombstone/nonce 逻辑、bridge.js 的 solver 请求与轮询、solver 结果渲染；

保留 /solver 独立页：作为调试/可解释性入口，不删除，但 /travel 内嵌求解结果不跳转；

/explore 降级：保留为"收藏管理独立页"，但 /travel 内提供收藏夹抽屉，不强制跳转；

避免三页面割裂的关键：/travel 内必须能完成"筛选→收藏→二筛→勾选→求解→看结果"全链路，/explore 和 /solver 只是可选入口。

P1-6 localStorage 风险：短期接受，但需加容量降级和导出

问题：第 5 节问"localStorage 容量、跨标签、换设备、清缓存风险，是否需尽快加后端收藏表"。

建议：

短期不加后端表（与"不另做新产品"方向一致，加后端表会引入账号体系）；

但需做三件事：① 收藏写入前做配额检查，超限时降级为"仅存 poiId + 名称"（store.js 已有"配额失败降级"，确认覆盖分类字段）；② 提供收藏导出/导入 JSON 按钮，应对清缓存/换设备；③ 跨标签用 storage 事件同步，tombstone 已有则复用；

后端收藏表列为 P2，等有账号体系需求再做。

P2（体验优化）
P2-1 分类枚举的"其他"兜底与 needsReview 展示

每个 domain 的一级分类末尾加"其他"，Dify 枚举外输出归入"其他"并标 needsReview: true；

前端在卡片角标显示"待确认分类"，筛选端"其他"作为独立筛选项，不隐藏。

P2-2 3D 地图初始化时机：结果生成后懒初始化 + 单例复用

建议：候选阶段不初始化地图（不隐藏占位，直接不渲染 DOM），solver 结果返回后再初始化；

用单例 map 实例，切换 Day1/Day2 只更新标记和路线，不重建 WebGL 上下文；

旧结果标记残留用 clearMarkers() 显式清理，不依赖 GC；

两点路线/交通方式切换/高德导航链接保留在结果区地图上，与时间轴并列，不冲突。

P2-3 右侧栏顺序：跟随 solver，手动调整触发重算而非拖拽即改

右侧栏默认按 solver 最终路线顺序展示；

允许用户拖拽调整顺序，但拖拽后不立即改结果，而是显示"顺序已调整，点击重算"按钮，触发 solver 重新求解（因为顺序变化可能影响营业时间冲突和路线可行性）；

避免"拖拽即改"导致时间轴和地图不一致。

P2-4 餐厅用餐时间窗的默认策略

solver 对 food 默认尝试午/晚两个时间窗，取可行且路线代价小者；

若用户显式指定"午餐/晚餐"，作为硬约束；

多个 food 竞争同一时间窗时，按 recommendScore 或用户勾选顺序取舍，冲突时返回 indeterminate 让用户删点。

Dify 改造清单

开始节点：保留现有 11 个输入字段；新增 schemaVersion（由 Flask 传入 "cards_v3"，用于 Dify 侧分支判断）；meituan_result 保留兼容但标记 deprecated。

HTTP/工具节点：不调整查询链路；美团/高德/酒店 MCP 节点输出后增加"提取原生 poiId"的代码节点，无原生 ID 时按 domain_hash(name+address+lnglat) 生成。

LLM/代码节点：

新增 3 个按域分类 LLM 节点（景点/美食/住宿各一），接在各自查询节点之后、汇聚归一之前；

每个分类节点 prompt 只含该域枚举，输出 primaryCategory / secondaryCategory / tags / classificationConfidence / needsReview；

汇聚归一节点增加校验代码：枚举外 → "其他" + needsReview；互斥标签同维度多值 → 保留首个 + needsReview；poiId 缺失 → 用哈希兜底；

"整合每日旅行草案"、"行程输出"节点停用不删除。

输出节点：只输出 cards_json（v3），item 内嵌分类字段 + poiId + domain；itinerary_json 标记 deprecated: true 可选保留；不新增 taxonomy_json；顶层加 schemaVersion: "cards_v3" 和 taxonomyVersion。

后端与前端改造清单

Flask 解析与校验：

_run_travel_plan() 解析 cards_json v3，按 schemaVersion 分支；旧版降级为 domain 推断；

增加分类校验函数：枚举白名单、互斥标签、poiId 存在性、confidence 阈值 → needsReview；

酒店索引和地图坐标补全逻辑保留，增加 kind: "hotel" 透传。

收藏/选择状态：

拆分 xwy_favorites_v2（长期池）与 xwy_trip_selection_v2（本次清单，含 tripId/顺序/必去）；

二筛"全选"只作用于筛选结果，需二次确认才加入 selection；

导出/导入 JSON；配额降级覆盖分类字段。

solver 类型与排程：

item 增加 kind: "sight" | "food" | "hotel"、checkInDay/checkOutDay/nights；

排程模板区分 sight/food/hotel（见 P0-3）；

多酒店缺日期 → infeasible: "hotel_dates_required"；

结果回接用 poiId 而非下标。

/travel 页面和 3D 地图回接：

删除旧每日草案/交通/天气/待确认/原始 JSON UI 区块；

候选阶段只渲染三类卡片 Tab + 详情弹层爱心；

收藏夹抽屉内嵌（不跳 /explore），二筛 + 勾选 + "生成 Day1/Day2"按钮；

结果区：时间轴 + 右侧地点栏 + 3D 地图（懒初始化单例）；

两点路线/交通方式/高德链接保留在结果区地图。

里程碑

M1（契约冻结 + 纯前端 mock 并行）：冻结 cards_json v3 契约（domain/poiId/分类字段/互斥维度/schemaVersion）；Dify 侧新增 3 个分类节点 + 校验代码（可先不发布）；前端用 mock 数据完成"筛选→收藏→二筛→勾选"全链路，不接 solver。验收：枚举白名单、互斥标签、poiId 稳定性、收藏/selection 双状态、二筛全选不误排。

M2（Dify 发布 + Flask 校验 + solver 住宿）：Dify 发布 v3 输出；Flask 按 schemaVersion 分支解析 + 校验；solver 增加 hotel kind 和 checkInDay/checkOutDay，food 用餐时间窗；/travel 接 solver 请求与结果渲染（先不接 3D 地图）。验收：住宿参与求解、多日同酒店默认、多酒店缺日期 infeasible、food 时间窗、旧缓存降级不白屏。

M3（3D 地图回接 + 体验收尾）：结果区懒初始化单例地图、Day1/Day2 切换、右侧栏拖拽重算、两点路线/导航链接共存、导出/导入 JSON、needsReview 角标。验收：WebGL 不泄漏、旧标记清理、拖拽重算一致、地图与时间轴顺序一致。

必须由产品/用户确认的问题

多酒店场景：用户选多个酒店时，是否强制要求为每个酒店指定入住日？还是允许 solver 自动分配（会降低可解释性）？建议强制指定。

food 是否允许同一餐多个候选：用户勾选 3 家午餐候选时，solver 是选 1 家还是全排（会超时间窗）？建议同一餐时段只排 1 家，其余标 skipped。

poiId 哈希规则：domain + hash(name + address + lnglat) 是否接受？地址字段在不同数据源格式不一（美团 vs 高德），是否改用 name + lnglat 更稳？需产品确认地址字段可用性。

住宿退房后行李：第一阶段明确不做行李/位置影响路线，是否接受？（建议接受，列为 P2）

/explore 与 /solver 的最终定位：是保留为调试/管理入口，还是 M3 后彻底隐藏？需产品确认，避免"三个割裂页面"的担忧复发。

后端收藏表：是否接受短期纯 localStorage + 导出/导入？若用户强需求跨设备同步，需提前引入账号体系，会改变"不另做新产品"的边界。