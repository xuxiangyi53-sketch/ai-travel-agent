# 巷味旅行 `/travel` 分类收藏与 Day 规划改造方案 v2.3-final

> 日期：2026-12-15
> 状态：已完成 ChatGPT、千问、DeepSeek 三轮审核并吸收可执行意见；仅剩分类数量与餐段高级 UI 两个产品口径待用户最终确认
> 目标：在原有 `/travel` 网站雏形上完善，不另起独立发现页，不继续走 iframe 拼接产品。
> 本文是开发前主方案；旧 `/explore` M1 PRD 只作为收藏、草稿、solver 桥接等模块的实现参考，不再代表最终产品形态。

---

## v2.3 最终对齐（DeepSeek P1/P2；与后文及 v2.2 冲突时以本节为准）

### K. 旧分类字段正式废弃

本文旧章节中出现的 `primaryCategory`、`secondaryCategory`、`classificationStatus`、`indoorOutdoor`、`needsReview`、`fallback` 均为历史字段，不得作为 Dify 输出、Flask 归一化输入或前端筛选键。唯一存储契约是 v2.2-A 的嵌套 `taxonomy`。

Flask 只允许额外派生两个只读展示字段：

```json
{
  "primaryCategoryName": "自然风光",
  "secondaryCategoryName": "山水湖海"
}
```

它们仅供旧卡片模板兜底，不参与筛选、不回写 Dify。`cards_json v3` 每个 item 平级包含 `sourceId`、`poiKey`、`taxonomy`；旧 `tags/category/feature` 仅作为来源文本保留。顶层包含 `schemaVersion`、`taxonomyVersion`、`taxonomy_meta`，其中 `taxonomy_meta` 至少包含：

```json
{
  "sourceItemCounts": {"sight": 12, "food": 10, "hotel": 6},
  "classified": {"sight": 11, "food": 9, "hotel": 6},
  "unknown": {"sight": 1, "food": 1, "hotel": 0},
  "invalid": {"sight": 0, "food": 0, "hotel": 0},
  "failed": {"sight": 0, "food": 0, "hotel": 0},
  "orphanRefs": [],
  "warnings": []
}
```

### L. `sourceId` 与 `poiKey` 强制分层

- `sourceId`：单次 Dify 响应内的分类回填 ID，格式 `<provider>:<providerId>`；分类节点按它精确 join。
- `poiKey`：跨 Dify 批次、收藏、本次选择、草稿、solver 和结果回显的稳定身份，格式 `<domain>:<provider>:<providerId>`；兜底为 `fp:<domain>:<hash>` 或 `manual:<uuid>`。
- Flask 归一化必须建立并记录 `sourceIdToPoiKey` 映射。分类 join 用 `sourceId`；收藏、选择、solver、地图和结果卡片回显只用 `poiKey`。
- solver 请求和响应中不发送 `sourceId`；`sourceId` 只进入服务端日志和分类覆盖率校验。
- 每个域必须满足 `classified + unknown + invalid + failed = sourceItemCount`，否则记录 `taxonomy_count_mismatch` 并把缺失项降级为 `unknown`。

### M. 跨日住宿锚点 `dayAnchors[]`

solver adapter 必须显式生成每日锚点，而不是只把酒店塞进 POI 数组：

```json
"dayAnchors": [
  {"dayIndex": 1, "start": {"type": "origin", "poiKey": null}, "end": {"type": "stay", "poiKey": "hotel:..."}},
  {"dayIndex": 2, "start": {"type": "stay_checkout", "poiKey": "hotel-a:..."}, "end": {"type": "stay_checkin", "poiKey": "hotel-b:..."}}
]
```

推导规则：

1. 首日起点为用户填写出发地，终点为首晚酒店；`dayCount=1` 时不生成住宿锚点。
2. 同酒店续住日：起点和终点均为当前酒店。
3. 换酒店日：起点为旧酒店，终点为新酒店；不得把新酒店当成早上出发地。
4. 退房 11:00–12:00、入住 15:00 后是软时间偏好，不是硬营业时间约束。
5. 末日退房后，终点为当天最后一个活动点；不强制返回酒店或出发地。
6. 右侧栏需展示“今日从哪里开始/到哪里结束”，便于用户核对。

### N. 餐饮字段与停留时长

前端选择状态只保存：

```json
{"mealPreference": "auto", "mealSlot": null}
```

`mealWindow.preferredLunch/preferredDinner` 是 Flask adapter 注入 solver 的服务端配置，不由 Dify 或前端提交。`auto` 模式下 solver 根据到达时间、餐厅营业时间和用户备注推断餐段，并在结果返回 `inferredMealSlot`。

餐厅默认停留由 Flask adapter 按以下优先级生成单值 `stayMin`：

```text
用户手改值 > 已保存 selection.stayMin > taxonomy.primaryCode 映射 > 90 分钟兜底
```

映射：`snack_fastfood`、`dessert_drink` 为 30 分钟；其余美食一级类为 90 分钟。`taxonomy.primaryCode` 缺失时使用 90 并记录 warning。

### O. 规划开关拆分

- `travelPlanningCoreEnabled` 默认 `true`：无酒店、无跨日住宿锚点、无未处理必去餐段冲突且坐标完整的 sight/food 规划可直接生成 Day 结果；M3 地图未完成前允许先展示时间轴列表。
- `travelPlanningLodgingEnabled` 默认 `false`：酒店、多酒店、跨日锚点路径在 M2 验收前关闭，仅服务端配置或开发参数放开。
- 住宿开关关闭时，已选酒店仍保存在本次规划中，但生成按钮旁显示“带酒店规划将在住宿排程完成后开放”，不得静默丢弃酒店。
- 缺坐标、必去餐厅餐段冲突、容量超限不使用 feature flag 隐藏，而由提交前校验、冲突面板和 solver revise 流程处理。

### P. 收藏时间戳与墓碑仲裁

`favorites_v2` 每条固定为：

```json
{
  "poiKey": "sight:amap:...",
  "domain": "sight",
  "name": "...",
  "snapshot": {},
  "favoriteAt": "ISO time",
  "updatedAt": "ISO time",
  "deletedAt": null
}
```

新增时 `favoriteAt=updatedAt=now`；取消收藏不物理删除，写入 `deletedAt=updatedAt=now`；快照更新只刷新 `updatedAt`。

跨标签、导入和本地迁移统一按 `poiKey` 合并：若任一方墓碑时间不早于对方最后有效更新时间，则保留墓碑；否则取 `updatedAt` 较新者；时间戳相等时墓碑优先。墓碑保留 30 天，启动时惰性清理。`favoriteAt` 只用于收藏时间排序，不参与删除冲突仲裁。

### Q. 容量、地图缓存与失败分类验收

- `MAX_POIS_PER_DAY=6`、`MAX_POIS_TOTAL=18` 只统计 `sight|food` 活动节点；酒店和系统锚点计入 `anchorCount`，不占 6/18。容量错误文案需分别显示活动点数和锚点数。
- 地图路线几何缓存键为 `sha1(fromPoiKey + "|" + toPoiKey + "|" + mode)`，不包含 `dayIndex`；同一对地点跨天可复用。缓存最多 200 条并 LRU 淘汰；缺坐标或起终点相同时不请求路线几何。
- M1 必须通过分类失败卡片用例：每个域各构造 1 个 `failed` 项，卡片在“全部”可见、详情可打开、显示未分类、不进入具体分类筛选、`taxonomy_meta.failed` 正确，且 `taxonomy=null` 不导致页面崩溃。
- M0 用景点/美食/酒店各至少 5 条真实样本跑 3 次分类，记录 P95 到 `taxonomy_meta.latencyBudgetMs`；若并行触发限流，降级为串行并记录 `parallel_fallback_serial`。

### R. 两个待用户拍板项

1. 分类数量：M0 先保留用户明细表的 7/7/6 作为候选枚举，同时准备“夜游演艺并入城市休闲、美食街区并入小吃快餐”的 6/6/6 映射；Dify 分类节点正式上线前必须由用户二选一。
2. 高级餐段 UI：第一版冻结 `mealPreference=specified + mealSlot` 契约，但不做用户控件，前端不主动提交 `specified`；用户已有“用餐备注”继续作为文本备注。

---

## v2.2 终审修订（千问 P0 对齐；与 v2.3 冲突时以 v2.3 为准）

### A. 唯一分类契约

Dify 分类节点、Code 校验、Flask normalize、前端筛选统一使用嵌套 `taxonomy`，不再允许“嵌套或扁平二选一”：

```json
{
  "sourceId": "cards.sights.items[stable-id]",
  "taxonomy": {
    "domain": "sight",
    "primaryCode": "nature",
    "secondaryCode": "lake_mountain_sea",
    "facets": {
      "fee": "free",
      "priceLevel": null,
      "environment": "outdoor"
    },
    "featureTags": ["亲子", "拍照出片"],
    "status": "classified",
    "statusReason": null,
    "taxonomyVersion": "travel-taxonomy-v1"
  }
}
```

- `primaryCode/secondaryCode` 是新契约唯一键名；中文 `primaryCategory/secondaryCategory` 只允许由 Flask 从 code 派生给旧模板/旧卡片兜底，Dify 新输出不再以中文分类作为筛选主键。
- `status` 枚举固定为 `classified | unknown | invalid | failed`；不要再混用 `classificationStatus/fallback/needsReview`。`statusReason` 仅用于内部排障。
- 旧 `tags/category/feature/highlights` 原样保留为来源文本，不参与新筛选枚举。
- M0 必须同时冻结：`taxonomy-v1.json`、完整 v3 item 样例、v2→v3 字段映射表、`taxonomy_meta` schema、错误码表。

### B. `sourceId` 与分类回填

1. 归一化阶段必须为每个可分类卡片生成非空 `sourceId`：优先使用数据源 ID（如 `amap:<id>`、`hotel:<hotelId>`、`meituan:<id>`），缺失时使用 `fp:<domain>:<nameHash>:<coordHash>`。
2. 分类 LLM 输入只包含 `sourceId` 和分类所需轻量字段；输出必须逐字回传 `sourceId`，禁止输出数组下标。
3. 分类结果按 `sourceId` 精确 join。找不到对应源卡片时，该分类结果丢弃并记录 `orphan_classification_ref`；源卡片没有分类结果时，`taxonomy.status=failed/unknown`，卡片仍展示。
4. 不允许按名称相似度、坐标距离或数组顺序把分类结果模糊贴回卡片，避免重排导致跨域错配。

### C. Dify 分类节点顺序

固定为：

```text
查询/HTTP/MCP 原始结果
→ 字段清洗与稳定 sourceId 生成
→ 轻量富化（名称、类型、地址、坐标、价格/人均、门票、酒店价格、已知设施）
→ sight/food/hotel 三域并行分类
→ 枚举校验、父子关系修复、互斥 facet 校验
→ 重富化（营业时间、图片、路线/距离等耗时字段）
→ cards_json v3 组装
```

价格、门票、人均、酒店档位等可直接从查询结果或短文本解析的字段必须在分类前完成；图片、营业时间深挖、完整路线 polyline 等慢操作不阻塞分类。

### D. 住宿日期与晚数

设 `dayCount = travelDays`，出发日期为 `startDate`：

- 住宿夜晚区间为 `[startDate, startDate + dayCount - 2]`，共 `dayCount - 1` 晚。
- 单酒店默认 `checkInDate=startDate`、`checkOutDate=startDate + dayCount - 1`。
- `dayCount=1` 时晚数为 0，不生成酒店锚点；用户即使勾选酒店，也只作为候选/收藏，不产生跨日住宿约束。
- 多酒店的日期段必须连续覆盖全部 `dayCount-1` 晚，同一晚不能有两家有效住宿；换酒店当天不建模回旧酒店取行李。
- 酒店坐标缺失、日期倒置、晚数为 0 但被当成多日住宿、日期未覆盖完整晚数时，返回 `STAY_DATE_INVALID` 或 `POI_LOCATION_MISSING`，不能静默忽略。

### E. 计数口径

solver 第一版区分两层计数：

- **游玩/用餐活动节点**：`kind=sight` 与作为正餐安排的 `food`，受现有每日活动容量约束；默认每日软上限仍由 solver 容量计算决定，前端不得把“6 个”宣传成保证可排完。
- **矩阵锚点节点**：酒店、交通起终点等进入距离矩阵，但不占游玩名额；酒店不计入 `MAX_POIS_PER_DAY` 的 6 个活动点，也不产生景点式停留。
- `MAX_POIS_TOTAL=18` 第一版仍只统计活动 POI；酒店和系统锚点单独记录为 `anchorCount`，不混入 18。若后续 solver 矩阵调用量需要硬限制，再新增 `MAX_ANCHOR_NODES`，不能悄悄改变 18 的语义。
- 示例：2 日游选择 6 个景点、2 家正餐、1 家酒店时，活动节点为 8（按天和营业时间求解），酒店是跨日锚点而非第 9 个游玩点；是否 feasible 仍由 solver 根据营业时间、交通和每日时间窗判定。

### F. 标签筛选语义与数量

- 用户单次最多选择 **3 个筛选标签/偏好条件**，可以不选；互斥 facet 的同组单选不计入“3 个标签”。
- 卡片存储的 `featureTags` 是 Dify 输出的地点特色，第一版最多 **5 个**；这与“用户最多选 3 个筛选条件”是两件事。
- 筛选语义固定：
  - 多个一级分类：跨类 OR。
  - 多个二级分类：按其父级分组 OR，不同父级之间 OR；选择二级时隐含对应一级。
  - 不同 facet 维度之间 AND；同一互斥维度只能单值。
  - `featureTags` 多选时第一版使用 **OR（命中任一标签即可）**，避免稀疏标签 AND 导致恒空；UI 明确提示“满足任一标签”。
- 若后续要做“必须同时满足”的精确标签模式，应作为独立开关，不改变默认筛选。

### G. 餐饮与无酒店终点

- 第一版不新增用户必选午餐/晚餐的强表单；`mealPreference` 默认 `auto`，`mealSlot` 可由 solver 结合营业时间、用户备注和到达时间推断。`specified` 仅作为预留契约，不在本期制造无必要 UI。
- 正餐默认服务时长 90 分钟；小吃/饮品默认 30 分钟。若后续支持按餐段配置，再由 adapter 映射为 solver 单值 `stayMin`。
- 同一餐段多家必去餐厅返回 `MEAL_SLOT_CONFLICT`，冲突面板提供“选择其中一家/取消必去/移除”操作，并通过现有 revise 或重新提交生效；非必去重复餐厅标记未采用原因，但不删除收藏。
- 不选酒店时，当日最后一个活动点就是结束锚点，不强制返回统一出发地；首日起点仍为用户填写的出发地。

### H. 本地状态、owner 与 feature flag

- 收藏按 `poiKey` 合并，`favoriteAt/updatedAt` 取较新值；删除写 `deletedAt` 墓碑，墓碑至少保留 30 天并在跨标签同步时优先于旧更新。
- 旧 `xwy_explore_favorites_v1`、`xwy_route_basket_v1`、`xwy_plan_draft_v1` 只读取迁移；新 `v2` 键成功写入并校验后，才允许标记迁移完成，不立即删除旧键。
- 跨标签通过 `storage` 事件同步；JSON 损坏时备份原文并重置对应 v2 状态，不能白屏。
- solver owner token 由 Flask 服务端生成并通过 HttpOnly 会话或当前 `/travel` 页面内存 + `localStorage` 保存，仅用于同一浏览器的 `X-Plan-Owner`；服务端按 plan id + owner 校验，不把 owner 写进可分享 URL。
- 第一版 feature flag 固定为 `travelPlanningEnabled`：默认仅在无酒店、无未解决餐段冲突且坐标完整时开启正式生成；酒店/多酒店/跨日锚点未完成时默认关闭带酒店规划入口，可通过服务端配置或 `?travel_planning=1` 仅对开发环境放开。

### I. 错误码与验收

M0 冻结错误码表，至少包含：`TAXONOMY_INVALID_ENUM`、`TAXONOMY_ORPHAN_REF`、`STAY_DATE_INVALID`、`STAY_NIGHT_OVERLAP`、`POI_LOCATION_MISSING`、`POI_OUT_OF_CITY`、`MEAL_SLOT_CONFLICT`、`DAY_CAPACITY_EXCEEDED`、`SOLVER_TIME_WINDOW_CONFLICT`、`MAP_GEOMETRY_PARTIAL_FAILURE`。每项必须有用户文案和下一步动作。

新增量化验收：50 条收藏本地状态可正常读写且体积记录；分类节点并行 P95 延迟不超过工作流可接受预算（建议在真实 Dify 压测后填具体秒数，不凭空承诺）；地图几何部分失败时时间轴和 marker 仍可用；Day2 起点必须继承 Day1 住宿锚点；酒店不占活动点上限；`dayCount=1` 不生成住宿晚数。

### J. 仍需用户拍板的产品口径

景点/美食明细表为 7 个一级类，但用户曾提出“一级不超过 6 个”。千问建议把“夜游演艺”并入“城市休闲”、把“美食街区”并入“小吃快餐”；该合并会改变用户已给分类表，v2.2 不擅自删除。**在用户确认前，M0 枚举按 7/7/6 冻结为候选版本，同时保留 6/6/6 合并映射方案。**

---

## v2.1 修订增量（已被 v2.2 细化；与 v2.2 冲突处以 v2.2 为准）

1. **区分 `itemId` 与 `poiKey`**：`itemId/sourceId` 只标识一次 Dify 响应中的卡片记录和分类回填引用；`poiKey` 是跨生成批次、收藏、草稿、solver 的稳定业务身份。分类节点不得依赖可变数组下标回填，必须优先使用数据源 ID 或归一化阶段生成的 `sourceId`。
2. **分类节点后移到关键字段富化之后**：先完成名称、类型、价格/人均、门票、酒店价格、地址、已知属性等轻量字段清洗，再按 `sight/food/hotel` 分批分类；不把完整路线、长文本、图片二进制或无关交通数据传给分类 LLM。
3. **酒店不能被“先选后丢”**：在单酒店锚点和餐饮时间窗未完成前，不向用户开放“选择酒店后仍生成普通景点路线”的正式入口。M1 可完成候选、分类、收藏和本次选择，但端到端规划按钮由 feature flag 控制；正式可点版本必须进入 M2 住宿/餐饮求解闭环。
4. **地图几何不能假设 solver 已返回 polyline**：solver 的 `legs[]` 第一版主要提供距离、耗时、交通方式和起终点；地图适配器需复用现有高德路线能力按相邻坐标补路线几何，并按 `dayIndex + from + to + mode` 缓存。路线几何请求失败时，时间轴和起终点 marker 仍可用。
5. **用户可见概念只保留“收藏夹”和“本次规划”**：代码层可沿用 basket/selection 命名，但 UI 不再同时出现“清单、行程篮、规划篮、收藏夹”等近似名称。收藏夹勾选后通过“加入本次规划”进入本次规划。
6. **本地存储增加损坏恢复和迁移安全**：读取链路固定为 JSON parse → schema 校验 → 版本迁移 → 状态恢复；旧 `v1` 键在新数据成功写入前不删除。监听 `storage` 事件同步跨标签收藏变化。
7. **分类置信度只作内部质量字段**：`confidence` 不做用户筛选条件，也不代表真实概率；低置信度不阻塞卡片展示，第一版可不向用户展示“待确认”角标，避免制造大量无效审核感。
8. **餐饮竞争规则固定为**：同一餐段多家非必去餐厅时，solver 可选择综合代价更优的一家，并把其余标记为 `notSelectedReason=meal_slot_duplicate`；若多家 `mustGo=true` 餐厅竞争同一餐段，返回餐段冲突让用户调整，不静默删除用户必去项。
9. **Dify 分类字段统一嵌套为 `taxonomy`**，避免与旧卡片自由 `tags` 混用：

   ```json
   "taxonomy": {
     "domain": "sight",
     "primaryCode": "nature",
     "secondaryCode": "lake_mountain_sea",
     "facets": {"fee": "free", "environment": "outdoor"},
     "featureTags": ["亲子"],
     "status": "classified"
   }
   ```

   旧 `tags/category/feature` 原样保留为来源文本；Flask 归一化后可从 `taxonomy` 派生兼容扁平字段供旧卡片兜底，但新前端只消费 `taxonomy`。`featureTags` 第一版最多 5 个，且只承载可展示特色；用户筛选时最多选择 3 个条件，二者不是同一数量限制。
10. **住宿使用独立 `stays/lodgingAssignments`，不占游玩 POI 名额**：酒店仍是候选卡片和收藏项，但提交 solver 时与游玩点分离。单酒店默认生成 `checkInDate=出发日`、`checkOutDate=结束日` 的住宿分配；多酒店必须有日期段。每日 `startAnchor/endAnchor` 由住宿分配和首日起点、末日离开点推导，酒店不进入每天 6 个游玩点计数。
11. **餐厅区分用户指定餐段与自动推断**：`mealPreference=auto|specified`，指定时写 `mealSlot=breakfast|lunch|dinner|snack`；午晚餐时间窗是软偏好，餐厅真实营业时间才是硬约束。小吃/饮品可作为短停留点，不强制占用正餐名额。
12. **新增关键验收**：跨批次同一物理地点合并；酒店不计入每日 6 点；Day2 起点继承 Day1 住宿；末日退房后不强制返回酒店；多家必去餐厅争用同一餐段必须冲突提示；无酒店也可规划；地图 marker/顺序/交通方式与 solver 结果一致；分类节点失败时卡片仍展示。

> 外部审核状态：ChatGPT 对 v2.0 的完整第一轮意见已吸收到本版；DeepSeek v2 审核因站点 `429 Too Many Requests` 未取得；千问 v2.1 发送时触发滑块验证且接管被跳过，因此第二轮多 AI 轮流审核尚未全部闭环。本版可作为 M0 契约冻结和开发评审稿，但不应声称已通过三家 AI 终审。

---

## 0. 一句话目标与不可偏离边界

用户在 Dify 生成的景点、餐厅、住宿卡片上完成：

```text
看候选 → 分类筛选 → 详情收藏 → 收藏夹二次筛选/勾选 → 生成 Day1/Day2 → 时间轴 + 右侧地点栏 + 3D 地图
```

### 必须坚持

1. **改造基底是现有 `/travel` 页面**，保留原有视觉、卡片详情、3D 地球/街区地图等已有能力。
2. 首屏候选区只保留 **景点、美食、住宿** 三类卡片；旧 AI 每日长行程、跨城交通、天气、原始 JSON 等旧行程结果先从主界面隐藏，不物理删除代码。
3. 分类筛选必须支持多选；真正互斥的属性在同一组内单选；标签筛选最多 3 个，也可以不选。
4. 收藏是长期池；用户在收藏夹或本次选择区明确勾选后，地点才进入行程求解。
5. **住宿被选中后必须参与规划**，不能只作为静态预订卡片；餐厅也要按用餐场景参与，而不是全部按普通景点处理。
6. Dify 输出契约必须同步改，不能只在前端写死分类。
7. Day 结果生成后再展示 3D 地图和右侧已选地点栏；地图原有能力尽量复用，不做第二个割裂产品。

### 本阶段明确不做

- 不把 `/explore`、`/solver` 做成用户必须来回跳转的独立新产品。
- 不强制做账号系统、云收藏、后端收藏表；第一版本地收藏 + JSON 导出/导入即可。
- 不删除 Dify 旧节点、旧 Flask 解析函数和旧地图代码，先断开主界面消费，保留回滚能力。
- 不承诺现有 solver 支持任意天数、酒店换房、行李搬运、实时房价下单；这些超出当前最小闭环。
- 不把“收藏夹全选”自动等同于“全部进入行程”。

---

## 1. 当前代码事实与约束

### 1.1 `/travel` 与 Dify

- 旅行页：`templates/travel.html`。
- 异步生成接口：`POST /api/travel-plan/start`，状态接口 `/api/travel-plan/status/<job_id>`，最近结果 `/api/travel-plan/last`。
- `_run_travel_plan()` 调用 Dify `/workflows/run`，当前输入为：

```text
origin_city, destination_city, start_date, travel_days, companions,
must_visit, walking_tolerance, budget, pace, need_transport,
transport_scope, meituan_result
```

- Dify 输出当前兼容：
  - `cards_json`：景点、美食、酒店、交通、天气、路线等卡片；
  - `itinerary_json` / `itinerary_json_raw` / `itinerary_text`：旧每日行程。
- 前端已有 `dpCardPoi()`、`dpCardHotel()`、`dpPosterCard()`、`dpMergeCards()`、`dpBootGlobe()`、`loadTravelMap()`、`#dpMapSection`、`#dpGlobeStage`、`#dpMapCanvas`、`#dpMapList`、`#dpRoutePanel` 等实现。
- 当前 `cards_json` 的具体 envelope 可能是分组对象，也可能包含 `cards[]`；改造时必须先兼容线上真实 JSON，不凭字段名重写整个返回。

### 1.2 solver 现状

- 接口由 `solver_web/routes_plan.py` 提供：`POST /solver/plan`、轮询、`/revise`、`/cancel` 等。
- 当前默认停留：

```python
DEFAULT_STAY_MIN = {"sight": 120, "food": 90, "other": 40}
```

- 当前硬约束：

```python
MAX_DAY_COUNT = 3
MAX_POIS_PER_DAY = 6
MAX_POIS_TOTAL = 18
DAY_START_SEC = 09:00
DAY_END_SEC = 20:00
```

- 当前 `assign_days_first_fit()` 按天装箱，`service.py` 逐天求解；**每天起点都使用同一个 `start`，还没有“前一天酒店成为下一天起点”的跨日住宿状态**。
- 当前 POI 主要是 `sight/food/other`，没有 `hotel` 锚点、餐段偏好、入住/退房日期等调度语义。

因此，“酒店参与多日规划”不是加一个标签即可，需要扩展请求模型和逐日起点/终点。

---

## 2. 分类口径

## 2.1 一个地点的存储分类

> **已由 v2.3-K 替换：以下扁平字段仅作为历史示例，不再是 Dify/Flask/前端契约。唯一结构是 `taxonomy{domain,primaryCode,secondaryCode,facets,featureTags,status,statusReason,taxonomyVersion}`；中文名称只能由 Flask 派生为只读展示字段。**

Dify 对单个地点输出：

```json
{
  "domain": "sight",
  "primaryCategory": "自然风光",
  "secondaryCategory": "山水湖海",
  "facets": {
    "priceLevel": "free",
    "indoorOutdoor": "outdoor"
  },
  "featureTags": ["family", "couple"],
  "classificationStatus": "ok",
  "taxonomyVersion": "travel-taxonomy-v1"
}
```

规则：

- `domain`：`sight | food | hotel`，必须有，防止“夜市”“温泉”“古村民宿”跨域串类。
- `primaryCategory`：一个主分类。
- `secondaryCategory`：0 或 1 个二级分类。
- `facets`：同维度互斥或可枚举的筛选属性，例如价格带、室内/室外。
- `featureTags`：可共存的特色标签，例如亲子、情侣、本地特色、停车。
- 前端筛选时，一级、二级分类都允许多选；标签最多选择 3 个。
- 存储层的“单主类/单二级”和筛选层的“多选筛选”不冲突：一个地点只归属一个主类，但用户可以同时筛选多个主类。

> 数量口径待确认：用户开头写“一级不超过 6 个”，但给出的明细表是景点 7、美食 7、住宿 6。v2.0 **暂按更具体的明细表保留 7/7/6**。如果“7 个不对”是要求强制压到 6 个，需要用户指定合并/删除哪一项；开发配置先做成枚举表，不把数量散落在页面里。

## 2.2 景点枚举

| 一级分类 | 二级分类 |
| --- | --- |
| 自然风光 | 山水湖海、森林草原、峡谷瀑布 |
| 历史人文 | 古镇古村、寺庙古迹、博物馆/红色 |
| 主题乐园 | 游乐园、动物园/海洋馆、亲子乐园 |
| 城市休闲 | 地标街区、公园绿道、商圈夜景 |
| 乡村田园 | 采摘农庄、梯田花海、古村民宿 |
| 冰雪温泉 | 滑雪、温泉、避暑康养 |
| 夜游演艺 | 夜市、灯光秀、实景演出 |

景点筛选属性：

- 收费：`free | paid`，同组单选；
- 适合人群/关系：`family`、`couple`，可多选；
- 空间：`indoor | outdoor`，同组单选；
- 预约：`reservation_required`，布尔特色。

## 2.3 美食枚举

| 一级分类 | 二级分类 |
| --- | --- |
| 地方菜 | 本地菜、川湘粤等菜系、民族菜 |
| 小吃快餐 | 地方小吃、面食粉面、早餐夜宵 |
| 火锅烧烤 | 火锅、烧烤、涮锅 |
| 甜品饮品 | 奶茶咖啡、中式糕点、冰淇淋 |
| 异国料理 | 日韩、东南亚、西餐 |
| 素食清真 | 素食、清真、养生餐 |
| 美食街区 | 夜市、小吃街、美食市集 |

美食筛选属性：

- 价格：`low | mid | high`，同组单选；
- 口味：`spicy | light | other`，作为口味筛选组单选；
- 本地特色：`local_specialty`，可与其他特色共存；
- 服务方式：`dine_in | takeout`，一家店可能同时支持，因此存储为多选能力，不强制互斥；
- 排队/预约：`queue_expected`、`reservable`，可共存。

## 2.4 住宿枚举

| 一级分类 | 二级分类 |
| --- | --- |
| 酒店 | 经济快捷、中端商务、高端度假 |
| 民宿 | 乡村民宿、海景山景、设计师民宿 |
| 度假村 | 温泉度假、海滨度假、滑雪度假 |
| 青旅客栈 | 青年旅舍、古城客栈、家庭旅馆 |
| 公寓短租 | 服务公寓、短租公寓、别墅 |
| 营地特色 | 帐篷营地、房车营地、特色住宿 |

住宿筛选属性：

- 价格：`low | mid | high`，单选；
- 位置特点：`near_scenic | downtown | transport_convenient`，可共存；
- 人群：`family | couple | business`，可共存；
- 设施：`parking | pool | pet_friendly`，可共存；
- 退改：`free_cancellation`，布尔特色。

## 2.5 前端筛选逻辑

在景点/美食/住宿各自 Tab 内显示：

1. 一级分类 chips，可多选；
2. 与已选一级类联动的二级 chips，可多选；未选一级时可展示全部二级；
3. 标签 chips，最多 3 个；同一互斥组选择新值时替换旧值，不占用额外标签名额；
4. 不选标签时显示当前分类下全部地点。

查询语义：

```text
同一层多个一级分类：OR
同一层多个二级分类：OR
不同筛选维度之间：AND
同一互斥 facet 内：OR/单选
可共存 featureTags：按所选标签 AND（第一版也可做成 OR，但必须在 PRD 和测试中固定）
```

建议第一版标签采用 **AND**：用户选“免费 + 亲子 + 室外”时，结果应同时满足，避免筛选后结果过宽。

分类缺失或 Dify 返回非法枚举时：

- 卡片仍展示；
- 分类区显示“未分类”，只在“全部”中出现；
- 不新增用户可主动选择的“其他”业务大类，除非后续确认；
- Flask 记录 `invalidTaxonomy`，不能让整个 `/travel` 结果失败。

---

## 3. 前端信息架构与交互

## 3.1 `/travel` 页面状态

使用同一页面内的四个主状态，不新增独立产品页：

```text
candidates  候选卡片（默认）
favorites   收藏夹二次筛选
selection   本次规划清单/参数
result      Day1/Day2 时间轴 + 右侧栏 + 3D 地图
```

可用 hash 保持刷新位置：`#candidates`、`#favorites`、`#selection`、`#result`。

### candidates

- 保留现有旅行生成表单、加载进度和错误提示。
- 生成成功后只渲染景点、美食、住宿三个分区/Tab。
- 隐藏旧每日行程、天气大卡、城际交通大卡、原始 JSON、诊断折叠区的主界面入口；代码保留。
- 卡片点击仍打开原详情弹层。
- 详情弹层主操作：
  - 收藏/取消收藏爱心；
  - 加入本次规划（已加入时显示移除/已选状态）。
- 卡片上可保留快捷爱心，但不能替代详情内爱心；状态必须一致。

### favorites

- 展示已收藏地点，支持与候选区相同的 `domain + 一级 + 二级 + 标签` 筛选。
- 每个收藏项有勾选框；筛选只改变可见集合，不自动改变勾选集合。
- “全选当前筛选结果”只勾选当前可见项，并显示数量；用户仍需点击“加入本次规划”。
- 取消收藏使用 tombstone，避免跨标签页同步时旧数据复活。

### selection

- 展示本次明确选择的地点，可移除、调整必去、停留时长、用餐备注等。
- 保留出发地、日期、天数、步行上限、打车、预算等 solver 参数；默认值沿用现有页面：
  - 步行上限 3000m；
  - 步行预算 6000m；
  - 允许打车按现有控件；
  - 天数取旅行天数，当前 solver 最多 3 天。
- 酒店选择：
  - 只选 1 家时默认入住全程 `travelDays - 1` 晚，不弹复杂日期表；
  - 选多家时要求指定每家入住日期/晚数；未指定则不能提交，并定位到酒店项。
- 餐厅选择：
  - 不要求用户选择“午餐/晚餐”才能提交；后端按日期和时间窗推断。
  - 若同一餐段存在多家必去餐厅，返回可理解的冲突，而不是静默全部排入。

### result

- 调用 solver 成功后展示 Day1/Day2（或 Day1–Day3）时间轴。
- 右侧栏展示本次最终采用的地点、顺序、交通段和未采用候选。
- 3D 地图在此时初始化；复用 `dpBootGlobe()` / `loadTravelMap()` / 两点路线等能力，但数据源改为 solver 结果中的坐标和路段。
- 用户返回修改选择时，停止地图动画并清理 marker/route；再次生成时使用单例或先销毁旧实例，避免重复 WebGL 上下文和旧标记残留。

## 3.2 收藏与本次选择数据模型

第一版使用两个 localStorage 集合，不把“收藏”和“本次行程”混在一个数组：

```json
{
  "poiKey": "sight:amap:B0FFF...",
  "domain": "sight",
  "name": "...",
  "snapshot": {
    "lat": 22.777,
    "lng": 100.966,
    "address": "...",
    "image": "...",
    "taxonomy": {}
  },
  "favoriteAt": "2026-12-15T...",
  "sourceRunId": "..."
}
```

```json
{
  "poiKey": "food:amap:...",
  "selectedAt": "...",
  "dayIndex": null,
  "mustGo": false,
  "stayMin": 90,
  "mealPreference": "auto",
  "hotelStay": null
}
```

建议键名：

```text
xwy_favorites_v2
xwy_trip_selection_v2
xwy_travel_draft_v2
```

并一次性迁移旧键：

```text
xwy_explore_favorites_v1
xwy_route_basket_v1
xwy_plan_draft_v1
```

迁移时以 `poiKey` 去重；旧数据缺少稳定 ID 时用名称、坐标、地址生成 fallback key。图片只存 URL，不存 base64，避免 localStorage 超限。

## 3.3 稳定 ID

统一 `poiKey`：

```text
平台 ID：domain:provider:providerId
坐标/名称兜底：domain:fp:sha1(标准化名称 + 5位经纬度 + 地址摘要)
手动地点：domain:manual:uuid
```

收藏、勾选、草稿、solver 请求、结果回显和地图 marker 全部使用 `poiKey`。数组下标只能用于当前渲染。

同一物理地点可能跨 `domain` 出现（例如夜市既是景点又是美食区），第一版不强行合并跨域收藏；`domain` 不同则视为不同业务卡片。

---

## 4. Dify 工作流修改细节

## 4.1 修改原则

- Dify 继续负责“查询、清洗、富化、分类和生成候选卡片”。
- **Dify 不再负责最终 Day 路线排程**；最终时间、步行/打车、营业时间冲突由 solver 计算。
- 不要求 Dify 感知浏览器收藏状态；收藏和勾选是用户侧状态。
- 初始候选工作流不需要新增 `selected_pois` 输入。只有未来做“按收藏重新生成”时，才考虑新增收藏摘要输入。

## 4.2 目标逻辑节点

基于最近画布，现有查询类节点（高德、美团、天气、交通、酒店等）先保留。目标逻辑链路：

```text
开始
  → 城市/日期/偏好校验
  → 高德 POI/地理编码、美团、酒店等现有查询
  → 景点/美食/酒店归一化并生成稳定 sourceId
  → 价格、人均、门票、地址、已知设施等轻量富化
  → 三个分类节点（可并行/按现有限流策略串行）
  → 分类校验与修复代码节点
  → 图片、营业时间深挖、坐标补全等重富化
  → 组装 cards_json v3
  → 输出 cards_json + taxonomy_meta
```

旧的“整合每日旅行草案 / 行程输出”节点：

- 第一阶段不删除；
- 可在 Dify 画布断开其对最终主输出的影响，或保留输出但 Flask `/travel` 不再用于渲染；
- 若这些节点位于 `cards_json` 组装的必要依赖链上，不能仅凭截图删除，必须先导出 DSL 或检查变量引用。

## 4.3 三个分类节点

建议按 `sight/food/hotel` 分开，而不是一个节点分类全部数据。

每个分类节点：

- 输入：当前域的 items 数组（每项含非空 `sourceId` 和分类所需轻量字段）、分类枚举目录、`taxonomyVersion`；
- LLM 温度：低（建议 0–0.2）；
- 输出：按 `sourceId` 对齐的 `classifications` 数组，不使用数组下标；
- 不输出推理过程，不输出营销文案，不修改名称、坐标、图片等原字段。

输出格式：

```json
{
  "taxonomyVersion": "travel-taxonomy-v1",
  "classifications": [
    {
      "sourceId": "amap:B0FFF...",
      "taxonomy": {
        "domain": "sight",
        "primaryCode": "nature",
        "secondaryCode": "lake_mountain_sea",
        "facets": {
          "fee": "free",
          "environment": "outdoor"
        },
        "featureTags": ["family"],
        "status": "classified",
        "statusReason": null
      },
      "confidence": 0.86
    }
  ]
}
```

分类 prompt 必须包含的硬规则：

1. 只能使用给定一级、二级和标签枚举，不得自造近义词或保留“等菜系”这类开放值。
2. 一个地点只有一个 `primaryCode`；`secondaryCode` 可为 `null`，最多一个。
3. `facets` 中同一互斥组只能输出一个值；无法判断时输出 `null`，不要把 `"unknown"` 混入正常枚举。
4. `featureTags` 只输出有证据支持的标签，最多 5 个；不得根据城市刻板印象编造。
5. 无法可靠分类时，`primaryCode` 输出 `null` 且 `status="unknown"`，不要硬塞错误大类。
6. 必须逐字复制输入 `sourceId`，不得输出数组下标、改写 ID 或自行按名称匹配。
7. 只输出 JSON，不输出 Markdown 解释。

## 4.4 Dify 代码校验节点

每个分类 LLM 后增加 Code 节点（或在最终组装节点统一校验）：

- JSON 解析失败：不阻断主流程，对应域分类状态记为 `failed`，并记录 `parse_error`；
- 非法一级/二级枚举：置空或降级，记录 `invalid_primary` / `invalid_secondary`；
- 二级不属于对应一级：清空二级，记录 `secondary_mismatch`；
- 互斥字段出现多值：该 facet 置 `null`，记录 `facet_conflict`，不猜测第一个值；
- `sourceId` 无法匹配源卡片：丢弃该分类结果并记录 `orphan_classification_ref`；禁止按名称、坐标或数组下标模糊回填；
- 输出闭合的 `taxonomy_meta`：

```json
{
  "taxonomyVersion": "travel-taxonomy-v1",
  "totals": {"sight": 12, "food": 10, "hotel": 6},
  "classified": {"sight": 11, "food": 9, "hotel": 6},
  "unknown": {"sight": 1, "food": 1, "hotel": 0},
  "invalid": {"sight": 0, "food": 0, "hotel": 0},
  "failed": {"sight": 0, "food": 0, "hotel": 0},
  "warnings": []
}
```

分类节点失败不能让景点/美食/酒店主卡片全部失败。用户仍应看到原始候选，只是分类筛选不可用或仅部分可用。

## 4.5 `cards_json` 兼容升级

> **已由 v2.3-K/L 替换：v3 每个 item 只新增 `sourceId`、`poiKey` 和嵌套 `taxonomy`，不存在“taxonomy 或扁平字段二选一”。旧 `tags/category/feature` 仅保留为来源文本。**

建议版本字段：

```json
{
  "schemaVersion": "3.0",
  "taxonomyVersion": "travel-taxonomy-v1",
  "generatedAt": "...",
  "sights": { "items": [] },
  "foods": { "items": [] },
  "hotels": { "items": [] }
}
```

如果线上当前使用 `cards: [{type, items}]` envelope，则保留该 envelope，只在每个 item 上增加 `taxonomy` 或扁平分类字段，并在顶层增加版本信息。**最终字段位置以 Dify 实际 `CARDS_JSON` 组装节点为准，Flask 做归一化，不要求前端同时兼容多种深层结构。**

每个 item 新增的逻辑字段：

```text
poiKey / sourceId / domain
primaryCategory / secondaryCategory
facets / featureTags
classificationStatus / taxonomyVersion
```

旧字段 `tags`、`category` 不立即删除；Flask 可把受控分类派生为展示标签，供旧卡片样式兜底。

## 4.6 Dify 发布与验证

发布前需要：

1. 导出或复制当前 DSL，记录线上版本；
2. 用普洱真实请求跑通：景点、美食、酒店各至少 5 条；
3. 故意构造非法枚举、缺坐标、缺营业时间、酒店无图等 badcase；
4. 对比修改前后耗时；三个分类节点优先并行，若触发限流则按域串行并设置降级；
5. 发布后更新 `.env` 中 `TRAVEL_DIFY_API_KEY` 不需要更换，除非使用新应用；
6. Flask 保留 `CARDS_SCHEMA_VERSION` 日志，便于确认线上返回的是 v2 还是 v3。

---

## 5. Flask 后端改造

## 5.1 解析与归一化

在 `app.py` 中新增独立模块或一组纯函数（建议 `travel_cards_normalize.py`）：

```python
normalize_cards_json(raw)
normalize_domain_item(item, domain, taxonomy_version)
build_poi_key(domain, provider, source_id, name, lat, lng, address)
taxonomy_to_legacy_tags(taxonomy)
```

`_run_travel_plan()` 中：

- 解析 `cards_json`；
- 识别 v2/v3；
- 对三类 item 统一补 `domain`、`poiKey`、分类默认值；
- 非法分类不抛 500，写入 `taxonomy_meta.warnings`；
- 酒店索引、图片、坐标补全逻辑继续执行；
- 旧 `display_plan` 仍可生成，但 `/travel` 新前端不再消费旧每日行程区域。

## 5.2 solver 适配层

新增 Python 转换函数，不允许前端把 Dify 原始卡片直接丢给 solver：

```python
travel_selection_to_solver_request(payload, normalized_items)
candidate_to_solver_poi(item, selection, trip_context)
```

基础映射：

| 类型 | solver kind | 默认停留 | 时间语义 |
| --- | --- | --- | --- |
| 景点 | `sight` | 120 分钟 | 开放时间硬约束，游玩停留 |
| 美食 | `food` | 75–90 分钟 | 开放时间硬约束 + 午餐/晚餐偏好窗 |
| 住宿 | `hotel` | 0 分钟游玩停留 | 入住锚点、每日终点、跨日起点 |

转换时补齐：

- `poiId = poiKey`；
- `lat/lng/adcode/address/name`；
- `openWindow`，继续复用现有营业时间解析；
- `stayMin`，用户修改值优先；
- `mustGo`；
- `dayIndex`，未指定为 `null`；
- `mealPreference`；
- `lodging`。

坐标缺失时先调用现有地理编码能力或返回 `POI_LOCATION_MISSING`，不能把 `0,0` 或空坐标送入距离矩阵。

## 5.3 酒店与多日求解改造

> **跨日起点/终点、换酒店日和 `dayAnchors[]` 以 v2.3-M 为最终规则；本节中“每天把酒店作为普通 lodging POI”的表述仅保留为矩阵实现参考，酒店不得占用活动点名额。**

建议分两步，避免一次性重写 solver。

### M2-A：单酒店闭环

适用于“选 1 家酒店住全程”的大多数情况：

1. `dayCount = travelDays`，晚数为 `dayCount - 1`。
2. 每天求解时把酒店作为最终 `lodging` 节点加入矩阵。
3. timeline 中酒店显示为“入住/返回酒店”，不显示 120 分钟游玩停留。
4. 第一天起点仍为用户填写的出发地（如普洱学院/车站）。
5. 第二天起若没有更复杂的退房逻辑，默认起点为该酒店。
6. 结果右侧栏和地图把酒店显示为住宿标记。

### M2-B：多酒店与日期

请求中增加：

```json
{
  "lodgingAssignments": [
    {
      "poiKey": "hotel:...",
      "checkInDate": "2026-12-16",
      "checkOutDate": "2026-12-18",
      "nights": 2
    }
  ]
}
```

校验：

- 日期必须覆盖 `[startDate, startDate + dayCount - 2]` 共 `dayCount - 1` 个夜晚，最晚退房日为 `startDate + dayCount - 1`；
- 同一晚不能有两家酒店；
- `dayCount=1` 时晚数为 0，不生成住宿锚点；多日场景下酒店坐标缺失、日期越界、日期倒置、晚数为 0 或日期未覆盖完整晚数时返回明确错误；
- 换酒店当天，前一段行程终点为新酒店；是否回旧酒店取行李第一版不建模。

## 5.4 餐厅餐段规则

> **字段职责以 v2.3-N 为准：前端只保存 `mealPreference/mealSlot`，`mealWindow` 由 Flask adapter 注入；本期不开放 `specified` 高级餐段 UI，默认 `auto`。**

第一版不新增用户筛选标签，只增加内部调度偏好：

```json
"mealWindow": {
  "preferredLunch": ["11:30", "13:30"],
  "preferredDinner": ["17:30", "19:30"]
}
```

规则：

- 餐厅自身营业时间仍是硬约束；
- 午餐/晚餐窗口是排序偏好，不是拒绝求解的唯一原因；
- 无法判断餐段时允许安排为下午茶/休息餐，但结果中说明；
- 同一餐段有多个 `mustGo=true` 餐厅时返回 `MEAL_SLOT_CONFLICT`，让用户选择一家或取消必去；
- 非必去的重复餐厅可由 solver 标记为 `notSelectedReason=meal_slot_duplicate`，但不能从收藏中删除。

## 5.5 solver 容量与天数限制

> **计数口径以 v2.3-Q 为准：6/18 只统计 `sight|food` 活动节点，酒店和系统锚点计入 `anchorCount`，不占活动点上限。**

当前最多 3 天、每天 6 个活动点、总计 18 个活动点、20:00 结束。方案必须在前端提前说明：

- 普洱 2 日游为主路径；
- 超过 3 天暂不支持，不能静默截断；
- 选点过多时继续使用现有 `DAY_CAPACITY_EXCEEDED`、缩短停留、移除点、增加天数、允许打车等冲突操作；
- 若决定放宽 `MAX_DAY_COUNT`，必须同步补矩阵调用量、队列时长、缓存和 golden snapshot 测试，不能只改常量。

---

## 6. 3D 地图与右侧栏回接

solver 结果中的每日 `items[]` 和 `legs[]` 是地图数据源：

```text
Day
  → timeline items（景点/餐厅/酒店）
  → 相邻 leg（步行/打车、距离、耗时）
  → marker 与路线 polyline
```

右侧栏：

- 按 Day 分组；
- 显示顺序、到达/离开时间、交通方式、停留时长；
- 酒店使用独立住宿图标/文案；
- 未采用餐厅、冲突点、距离矩阵查询状态放在可折叠区域；
- 保留原地图“点两个点查路线”的能力，但不能覆盖最终方案路线状态。

地图生命周期：

1. candidates/favorites/selection 阶段不初始化 WebGL；
2. 首次进入 result 时初始化；
3. 重新求解同一方案时更新数据，不重复创建 globe；
4. 返回编辑或切换方案时取消动画帧、清空 marker 和路线；
5. 地图初始化失败不能让时间轴和右侧栏白屏，显示静态列表和“地图加载失败，可重试”。

---

## 7. 接口与状态流

### 7.1 生成候选

```text
POST /api/travel-plan/start
  → Dify cards_json v3
  → Flask normalize
  → /travel candidates
```

### 7.2 收藏与选择

```text
详情爱心 → localStorage favorites_v2
收藏夹筛选/勾选 → selection_v2
```

这一步不需要后端请求。

### 7.3 生成路线

第一版可直接复用：

```text
POST /solver/plan
GET  /solver/plan/<id>/progress
GET  /solver/plan/<id>
POST /solver/plan/<id>/revise
```

但请求体必须由统一 adapter 生成，并携带 `X-Plan-Owner`。若后续要隐藏 `/solver` 路径，可再加 `/api/travel/plans` 转发到同一 `PLAN_SERVICE`，不复制求解逻辑。

### 7.4 最近结果恢复

- Dify 候选继续使用 `/api/travel-plan/last` 和本地缓存。
- solver 方案使用现有 plan id / owner token 恢复。
- 收藏和选择独立持久化；清除 solver pending 不应清空收藏。

---

## 8. 测试与验收用例

### 分类与 Dify

1. v3 三类卡片均带 `domain`、主分类、二级、facets/featureTags。
2. Dify 返回非法枚举时页面不白屏，卡片进入未分类/全部。
3. 二级不属于一级时清空二级并记录 warning。
4. 同一互斥组出现两个值时只保留合法单值。
5. 分类节点超时时，原始卡片仍可展示。
6. v2 旧缓存可被 Flask 归一化并在新页面显示。

### 筛选与收藏

7. 同时选多个一级分类，结果为 OR。
8. 一级、二级、标签组合符合既定 AND/OR 语义。
9. 标签最多选 3 个；互斥组切换不增加数量。
10. 不选标签时分类结果正常。
11. 详情爱心、收藏夹、刷新后状态一致。
12. 跨标签取消收藏后，旧数据不会通过合并复活。
13. 收藏 30 个地点但只勾选 5 个时，solver 只收到 5 个。
14. 收藏夹筛选后的“全选当前结果”不会选中被筛选隐藏的其他收藏。

### solver 与住宿餐饮

15. 单个酒店作为每日终点和次日起点，不产生景点式 120 分钟停留。
16. 多酒店日期未覆盖所有晚数时返回明确校验错误。
17. 餐厅保留营业时间校验，并尽量落入午/晚餐偏好窗。
18. 同一餐段多个必去餐厅产生可操作冲突，而不是错误地连续安排两顿正餐。
19. 缺坐标酒店/景点不会请求距离矩阵，错误可定位到具体卡片。
20. 超过 3 天或 18 个点时返回现有容量/天数错误，不静默截断。

### 地图与交互

21. 候选阶段不创建地图 canvas/WebGL 上下文。
22. Day1/Day2、时间轴、右侧栏、地图 marker 顺序一致。
23. 重新求解后旧 marker 和旧路线被清除。
24. 地图失败时时间轴仍可用。
25. 手机宽度下筛选 chips、详情弹层、右侧栏和地图不横向溢出。

### 回归命令

```bash
node --check static/journey/workspace.js
node --check static/explore/app.js
node --check static/explore/bridge.js
.venv/bin/python -m unittest discover -s tests_solver
```

新增前端模块后，对应 JS 也应加入语法检查或测试命令。

---

## 9. 建议实施顺序

### M0：契约与枚举冻结

- 确认一级分类数量争议；
- 输出 `taxonomy-v1.json` 单一枚举源；
- 冻结 `cards_json v3`、`poiKey`、favorites/selection、酒店/餐厅 solver 字段；
- 准备普洱 mock JSON。

验收：前端、Dify、solver 可基于同一份样例并行开发。

### M1：候选分类、详情收藏、收藏夹选择（可内部验收，不开放忽略酒店的正式规划入口）

- Flask v3 归一化；
- `/travel` 三类卡片和筛选；
- 详情爱心与收藏夹二次筛选；
- 本次规划选择和参数；
- 旧行程 UI 隐藏；
- 选择状态可导出为 solver 请求 mock，但在 M2 完成前，带酒店/餐饮餐段冲突的“生成路线”按钮由 feature flag 控制；内部可仅对不含酒店且餐段无冲突的 sight/food 样本开放联调。

验收：生成候选 → 筛选 → 收藏 → 勾选 → 本次规划草稿；不得出现用户选了酒店但结果静默忽略酒店的正式路径。

### M2：餐厅、酒店和多日状态

- 餐厅餐段偏好与重复餐段冲突；
- 单酒店每日锚点和次日起点；
- 多酒店日期分配；
- Day1/Day2 结果与冲突修订。

验收：酒店真正影响路线，而不是静态卡片。

### M3：右侧栏与 3D 地图回接

- solver 结果原生渲染到 `/travel`；
- 地图懒加载、路线绘制、右侧栏联动；
- 保留两点路线和地图交互；
- 手机端样式验收。

### M4：可选增强

- 收藏 JSON 导入/导出；
- 账号级收藏；
- 按收藏重新请求 Dify；
- 酒店价格/房态与日期联动；
- 手动添加地点和坐标纠错。

---

## 10. 需外部 AI 重点挑错的位置

1. “存储单主类 + 筛选多选 + 标签最多 3 个”是否仍有用户理解或实现漏洞。
2. 景点 7 类、美食 7 类是否违反“一级不超过 6 个”的原始要求；若要合并，怎样合并最不伤用户认知。
3. 收藏与本次选择拆分后，是否还需要“清单”“篮”“必去”等多个近似概念。
4. 酒店作为终点/次日起点是否足以覆盖两日游；退房后行李和起点问题是否会让结果明显失真。
5. 餐厅午晚餐偏好应该硬约束、软评分，还是让用户指定餐段；重复餐厅应自动取舍还是要求用户确认。
6. Dify 分类节点放在查询后、富化前还是最终组装前，延迟和失败降级最好。
7. 旧行程节点、天气/交通卡片和 3D 地图代码隐藏后，怎样避免破坏现有 `/travel` 初始化和 `/api/travel-plan/last` 恢复。
8. 当前 solver 最多 3 天、20:00 结束、每日同起点等限制，哪些必须在开发前明确写进产品提示。
