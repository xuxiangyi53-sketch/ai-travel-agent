# 巷味旅行 · 发现—收藏—路线清单 M1 PRD

> 版本：v1.5（DeepSeek/ChatGPT 最终评审收敛稿）
> 日期：2026-12-15
> 配套架构文档：`docs/explore-favorites-solver-integration.md` v1.3
> 目标：把“发现地点 → 收藏/直接加入清单 → 确认参数 → solver 生成路线”的最小闭环做成可开发、可测试、可验收的产品需求。
>
> v1.1 吸收千问第一轮意见；v1.2 对照 solver 代码吸收 DeepSeek 第一轮意见；v1.3 吸收千问第二轮意见，闭合 chip schema、草稿实例版本、手动 POI 指纹固化、缺失 adcode 时 `null` 提交四个 P0，并补齐 M1 chip 目录、分页、城市名标准化、状态/来源字段、`dayIndex=null`、跨标签页合并等 P1 歧义。DeepSeek 第二轮结论为“无 P0、几乎没问题”；v1.4 固化其 4 条非阻塞建议：catalog 选中态由前端计算、未知身份复用城市/坐标 blocker、新草稿不自动清除容量诊断、`formDirty` 事件判定。ChatGPT 最终轮同样结论为“无 P0、几乎没问题”；v1.5 补齐 chip 字段计数、手动 POI 存储字段、删除 tombstone 和分页钳制规则。`429 QUEUE_FULL` 与异步 `QUEUE_STARVED` 仍按真实代码分开处理。千问第三轮因账号 5 小时用量上限未取得新回复，其第二轮 4 个 P0 已在 v1.3/v1.4 闭合。

---

## 1. 产品定位

巷味旅行从“AI 直接生成完整攻略”扩展为三个相对独立的能力：

1. **POI Discovery**：按城市、分类和弱偏好发现地点。
2. **Favorites & Trip Basket**：长期收藏与本次路线清单分离。
3. **Route Optimization**：由现有 Python solver 计算时间轴、交通、营业时间冲突和调整方案。

AI/Dify 不决定用户必须去哪里；M1 不改造旧 Dify 跨城行程链路。

---

## 2. M1 范围

### 2.1 必做

- 5050 同源访问，不使用 5051 作为用户入口。
- 新增 `/explore/` 发现页和 M1 探索 API。
- 城市搜索；景点、美食两个大类。
- 首版开放分类：
  - 景点：自然风光、历史人文、城市休闲。
  - 美食：地方菜、小吃快餐、火锅烧烤、甜品饮品。
- 分类、二级分类和最多 3 个可选筛选 chip。
- 高德 POI 搜索、服务端放宽、分页、去重、缺图/缺坐标/失败状态。
- 卡片收藏、取消收藏。
- 搜索结果直接加入本次清单，不强制先收藏。
- 手动添加地点。
- 收藏夹按景点/美食分组。
- 本次路线清单管理、默认停留时长、必去、用餐备注。
- 跨城、缺坐标、营业时间格式等提交前阻断提示。
- solver `422 DAY_CAPACITY_EXCEEDED` 后按 `unplacedPoiIds` 回填容量失败状态。
- 清单写入同源草稿并跳转 `/solver/`，由现有 solver 页面确认参数后生成。
- 本地 `localStorage` 持久化、损坏备份和收藏 JSON 导出。

### 2.2 M1 不做

- 住宿搜索、收藏和路线锚点：M2 后再开放。
- 服务端收藏、账号、云同步：M2。
- 打开收藏夹时批量刷新全部 POI。
- 多日分天 UI：M1 产品流程只开放单日；solver 后端 1–3 天能力和测试保留。
- 用餐时段优化算法：M1 只保存/展示本地备注，不改变 solver 时间递推。
- 3D 地图回接：M3。
- 真实道路 polyline、住宿日终锚点、Dify 深度融合：M3/M4。
- 不删除旧首页、旧 Dify 表单和 `/api/travel-plan*`。

---

## 3. 核心用户流程

```text
打开 /explore/
→ 确认或修改城市
→ 选择景点/美食 → 一级分类 → 可选二级分类 → 0–3 个筛选
→ 浏览 POI 卡片
   ├── 点击爱心：收藏/取消收藏
   ├── 点击“加入本次”：直接进入路线清单
   └── 手动添加搜索不到的地点
→ 打开“收藏夹”或“本次清单”
→ 从收藏夹加入清单，或移除清单条目（不删收藏）
→ 选择本次目标城市并点击“去确认路线”
→ /solver/ 读取清单草稿并预填
→ 用户确认日期、起点、交通、停留时长、必去等
→ 创建 solver plan
→ 查看时间轴、冲突、矩阵表和调整操作
```

---

## 4. 页面、路由与入口

### 4.1 路由

| 路径 | 说明 |
|---|---|
| `/` | 原旅行站，保留旧 Dify 入口；增加“发现地点并精排”入口。 |
| `/explore/` | M1 发现、收藏夹、本次清单页面。 |
| `/api/explore/catalog` | M1 分类和 chip 目录。 |
| `/api/explore/search` | M1 POI 搜索，服务端负责关键词构造和结果放宽。 |
| `/solver/` | 现有 solver 页面；M1 增加清单草稿导入。 |
| `/solver/geocode` | 现有地址解析接口，M1 手动添加时复用。 |
| `/solver/plan`、`/solver/plan/<id>/...` | 现有 solver API，契约不变。 |
| `/planner` | 继续 302 到 `/solver/`。 |

M1 只在原站提供一个新版主入口；旧版跨城灵感行程仍保留在原页面，不删除旧路由。

### 4.2 `/explore/` 布局

顶部：

- 品牌和返回原站导航。
- 当前城市输入框初值优先级为“上次成功搜索/规划城市 → 演示默认普洱市”；浏览器定位只在用户主动点击定位按钮时申请，不做首次进入强制授权。
- “收藏夹”和“本次清单（N）”入口。

筛选区：

- 大类 Tab：景点 / 美食。
- 一级分类 chips，必选，默认选中第一个开放分类。
- 二级分类 chips，可“不限”。
- 可选筛选 chips；同一互斥维度切换不增加数量，不同维度和偏好多选合计最多 3 个。
- 清空筛选按钮。

结果区：

- 加载、结果列表、空结果、错误、限流/数据源失败状态。
- 自动放宽提示。
- 卡片网格，移动端单列。

收藏夹抽屉：

- 仅“景点 / 美食”两组，不提供二级筛选。
- 每条可“加入本次”“查看地址”“取消收藏”。

本次清单抽屉：

- 顶部提供“目标规划城市”选择器，默认使用当前搜索城市或第一个有效条目的城市。
- 按加入顺序展示条目。
- 支持展开编辑停留时长、必去、用餐备注、当日营业时间。
- 支持移除、清空、导出收藏、去确认路线。
- 阻断条目和容量失败条目分别显示原因与操作。

---

## 5. 分类、Catalog 与搜索契约

### 5.1 分类选择模型

```json
{
  "category": "sight",
  "primaryKey": "nature",
  "secondaryKey": "lake_mountain_sea",
  "facets": {
    "fee": "free",
    "environment": "outdoor"
  },
  "preferences": ["family"]
}
```

- `category`：`sight | food`。
- `primaryKey`：一级分类稳定 key。
- `secondaryKey`：二级分类稳定 key 或 `null`。
- `facets`：互斥维度的单值。
- `preferences`：可多选偏好。
- 一级、二级分类不计入“最多 3 个筛选”；`facets` 与 `preferences` 中实际选中的 chip 合计最多 3 个。

### 5.2 M1 开放分类

#### 景点

| key | 一级分类 | 二级 key/名称 |
|---|---|---|
| `nature` | 自然风光 | `lake_mountain_sea` 山水湖海；`forest_grassland` 森林草原；`canyon_waterfall` 峡谷瀑布 |
| `history_culture` | 历史人文 | `old_town_village` 古镇古村；`temple_historic` 寺庙古迹；`museum_red` 博物馆/红色 |
| `city_leisure` | 城市休闲 | `landmark_block` 地标街区；`park_greenway` 公园绿道；`business_night` 商圈夜景 |

#### 美食

| key | 一级分类 | 二级 key/名称 |
|---|---|---|
| `local_cuisine` | 地方菜 | `local_dish` 本地菜；`regional_cuisine` 菜系；`ethnic_cuisine` 民族菜 |
| `snack_fastfood` | 小吃快餐 | `local_snack` 地方小吃；`noodle_rice` 面食粉面；`breakfast_night` 早餐夜宵 |
| `hotpot_bbq` | 火锅烧烤 | `hotpot` 火锅；`bbq` 烧烤；`hotpot_pot` 涮锅 |
| `dessert_drink` | 甜品饮品 | `milk_tea_coffee` 奶茶咖啡；`pastry` 中式糕点；`ice_cream` 冰淇淋 |

M1 首版 chip 目录如下；一级/二级分类不计入 3 个 chip 上限：

| 大类 | chip key | 文案 | 维度/选择方式 | 查询行为 |
|---|---|---|---|---|
| 景点 | `fee_free` / `fee_paid` | 免费 / 收费 | `fee`，单选 | 强过滤或服务端可识别类型；无法可靠过滤时降级为排序意图 |
| 景点 | `environment_indoor` / `environment_outdoor` | 室内 / 室外 | `environment`，单选 | `soft_query` |
| 景点 | `family` | 亲子 | `preferences`，多选 | `soft_query` |
| 景点 | `couple` | 情侣 | `preferences`，多选 | `rank_only` |
| 景点 | `reservation_required` | 需预约 | `reservation`，单选 | `rank_only`，不得承诺已验证 |
| 美食 | `cost_low` / `cost_mid` / `cost_high` | 人均低 / 中 / 高 | `costLevel`，单选 | 有费用数据时过滤，否则排序意图 |
| 美食 | `flavor_spicy` / `flavor_light` | 辣 / 清淡 | `flavor`，单选 | `soft_query` |
| 美食 | `local_specialty` | 本地特色 | `preferences`，多选 | `soft_query` |
| 美食 | `dine_in` / `takeout` | 堂食 / 外带 | `serviceMode`，多选 | `rank_only` |
| 美食 | `queue_or_reservation` | 需排队/可预约 | `serviceNotice`，单选 | `rank_only`，不得承诺实时排队 |

Catalog 数据文件可以保留未来全量字典，但 `/api/explore/catalog` M1 只返回 `enabled=true` 的上述分类和 chip；未开放项不返回，前端不保留“或 disabled”的第二套断言。`catalogVersion` 随分类结构或 chip 枚举变化递增，M1 使用字符串版本 `explore-catalog-v1`；该字段不发送给 solver。

### 5.3 统一 Chip Schema

Catalog 和搜索结果中的可渲染标签必须包含以下 9 个基础字段，前端不得根据字段名自行猜测视觉样式；`group` 是额外静态分组字段。筛选 `selected/disabled` 属于前端交互状态，不要求服务端在静态 catalog 中返回：

```json
{
  "key": "family",
  "label": "亲子",
  "selection": "multi",
  "support": "query_intent",
  "runtimeStatus": "preference",
  "source": "catalog",
  "queryBehavior": "soft_query",
  "displayStyle": "outline",
  "tooltip": "搜索偏好，非平台已验证设施"
}
```

字段定义：

- `selection`：`single | multi`。
- `support`：目录能力等级 `verified | query_intent | user_only`。
- `runtimeStatus`：本次结果状态 `verified | derived | preference | unverified | stale | unavailable`。
- `source`：`amap_biz_ext | amap_type | catalog | user_input | heuristic`。
- `queryBehavior`：`hard_filter | soft_query | rank_only | display_only`。
- `displayStyle`：`solid | outline | muted | warning`。

目录层是 `query_intent`，但本次响应解析到真实字段时，表示为 `support="query_intent"`、`runtimeStatus="verified"`、`source="amap_biz_ext"`，不新增第四种 support 枚举。

M1 可作为真实展示字段的只有名称、地址、坐标、adcode、城市、评分、部分营业时间和成功解析的人均/费用；其余偏好必须使用描边或弱化样式，并带“搜索偏好，非平台已验证属性”提示。

### 5.4 `GET /api/explore/catalog`

响应：

```json
{
  "catalogVersion": "explore-catalog-v1",
  "categories": [
    {
      "key": "sight",
      "label": "景点",
      "enabled": true,
      "primaryGroups": [
        {
          "key": "nature",
          "label": "自然风光",
          "secondaries": [
            {"key": "lake_mountain_sea", "label": "山湖海"}
          ]
        }
      ]
    }
  ],
  "chips": [
    {
      "key": "family",
      "label": "亲子",
      "selection": "multi",
      "support": "query_intent",
      "runtimeStatus": "preference",
      "source": "catalog",
      "queryBehavior": "soft_query",
      "displayStyle": "outline",
      "tooltip": "搜索偏好，非平台已验证设施",
      "group": "preferences"
    }
  ]
}
```

结构约定：

- `categories[].enabled=false` 的分类可保留在服务端完整字典中，但 M1 响应只返回 `enabled=true` 的景点和美食。
- `primaryGroups[].secondaries[]` 只包含 M1 开放的二级分类。
- Catalog 响应的 `chips[]` 每项包含第 5.3 节的 9 个基础字段和额外静态分组字段 `group`，不返回 `selected/disabled`；选中态由前端根据当前 `facets/preferences` 与 chip key 计算，禁用态也由前端按交互规则计算。这样 catalog 是可缓存的静态字典。搜索结果中的事实 chip 同样不承载筛选选中态。

### 5.5 `POST /api/explore/search`

M1 搜索由新增探索后端统一编排，不允许前端直接循环调用 `/solver/place` 实现多轮放宽。`/solver/place` 可作为服务端内部下游或复用其高德请求封装，但不是前端放宽流程的一部分。

请求：

```json
{
  "city": "普洱市",
  "adcode": "530800",
  "category": "sight",
  "primaryKey": "nature",
  "secondaryKey": "lake_mountain_sea",
  "facets": {
    "fee": "free"
  },
  "preferences": ["family"],
  "page": 1,
  "pageSize": 20
}
```

服务端校验：

- `category`、`primaryKey` 必须属于当前 catalog。
- 可选 chip 总数超过 3 个时返回 `400 INVALID_FILTERS`。
- `city` 必填；为空时返回 `400 CITY_REQUIRED`。
- `adcode` 可选。缺失、格式非法或上游未返回时不阻断文本搜索，服务端使用 `city` 作为城市限定，响应 `query.adcode=null` 并在搜索响应 `warnings` 中加入 `adcode_missing`；只有 `city` 和 `adcode` 都无法形成有效城市限定条件时才返回 `400 CITY_REQUIRED`。
- `page` 默认 1；`pageSize` 默认 20、最大 50。小于 1 时回退默认值，大于 50 时由服务端统一钳制为 50，不因超限返回 `400`；非法 `page` 可回退第 1 页。M1 不向前端透传任意高德分页参数。
- 同一标准化查询键（城市、adcode、分类、二级分类、facets、preferences、页码和页大小）的成功结果可在服务端内存缓存 10 分钟；缓存保存完整响应体（含 `warnings` 和 `relaxedFilters`），命中时原样返回。搜索 API 按客户端会话/IP 独立限流，建议默认 60 次/分钟，超限返回 `429 SEARCH_RATE_LIMITED`。缓存和限流阈值必须可配置，但不要求 M1 接入 Redis。

成功响应：

```json
{
  "schemaVersion": 1,
  "catalogVersion": "explore-catalog-v1",
  "query": {
    "city": "普洱市",
    "adcode": "530800",
    "category": "sight",
    "primaryKey": "nature",
    "secondaryKey": "lake_mountain_sea",
    "facets": {"fee": "free"},
    "preferences": ["family"]
  },
  "items": [],
  "page": 1,
  "pageSize": 20,
  "total": null,
  "hasMore": false,
  "relaxedFilters": {
    "applied": false,
    "removedPreferences": [],
    "removedSecondary": null,
    "reason": null
  },
  "warnings": []
}
```

`total` 在高德文本搜索未提供可靠总数时允许为 `null`，前端不得显示伪造总数；`hasMore` 根据本页数量和上游分页状态计算。

### 5.6 ExplorePoi 结构

```json
{
  "provider": "amap",
  "providerPoiId": "B0FF...",
  "dedupeKey": "amap:B0FF...",
  "name": "洗马河公园",
  "address": "...",
  "lat": 22.791,
  "lng": 100.983,
  "adcode": "530800",
  "cityName": "普洱市",
  "districtName": "思茅区",
  "rating": 4.6,
  "costText": null,
  "photoUrl": null,
  "referenceHours": {
    "rawText": "08:00-18:00",
    "fetchedAt": "2026-12-15T21:00:00+08:00",
    "source": "amap_biz_ext",
    "kind": "open_window",
    "confidence": "mid",
    "referenceOnly": true,
    "weekCoverageComplete": false
  },
  "locationStatus": "ok",
  "classification": {
    "catalogVersion": "explore-catalog-v1",
    "primaryKey": "nature",
    "secondaryKey": "lake_mountain_sea",
    "facets": {},
    "preferences": []
  },
  "chips": [],
  "warnings": []
}
```

规则：

- 评分是 `0`、空字符串、`null` 或非数值时不渲染。
- 人均/费用只有成功解析时才生成 `costText` 或数值字段。
- 图片字段缺失时使用统一本地占位图，不出现裂图。
- `locationStatus` 枚举为 `ok | missing_coordinate | invalid_coordinate`；缺坐标或经纬度越界的 POI 可以返回，但不能作为可提交路线点。
- 第三方 `referenceHours.confidence` 只使用 `high | mid | low`；`user` 只用于用户显式填写或确认后构造的 solver `openWindow`，不能用于搜索抓取结果。
- `chips[]` 由服务端按第 5.3 节统一组装：catalog 中选中的分类/偏好生成 `runtimeStatus="preference"` 的 chip；高德字段可直接证明的费用、评分等生成 `runtimeStatus="verified"` 或对应状态 chip。前端只按 `displayStyle` 渲染，不把搜索偏好改写成已验证事实。
- 搜索结果与请求城市明显不一致时保留结果但返回 `warnings=["city_mismatch"]`，由用户确认，不静默丢弃。

### 5.7 服务端放宽顺序

一次用户搜索只展示最终页结果，前端不展示多轮中间结果。单次请求内部最多执行 3 次上游检索：

1. 首次请求使用城市、一级/二级分类核心词或高德 type；`fee` 等可识别强过滤条件进入上游参数，亲子、情侣、拍照、预约等弱偏好只用于本地排序或少量高区分度关键词，不得全部拼成长关键词。
2. 若首次请求无结果，移除真正参与上游检索的弱偏好关键词/排序约束；`removedPreferences` 只记录本次实际移除的偏好 key。
3. 仍无结果时移除二级分类，仅保留城市和一级分类。
4. 仍为空则返回空列表和清空筛选建议。

`relaxedFilters.removedPreferences` 只记录 `queryBehavior` 为 `soft_query` 或 `hard_filter`、且实际进入首次上游请求后又被移除的 key；`rank_only/display_only` 偏好从未作为上游查询条件，不进入该数组。仅用于本地排序、未发送给上游的偏好不能伪造为“从上游查询中移除”：

```json
{
  "applied": true,
  "removedPreferences": ["family", "reservation"],
  "removedSecondary": "lake_mountain_sea",
  "reason": "NO_RESULT_AFTER_SOFT_FILTERS"
}
```

`reason` 取值：

- `NO_RESULT_AFTER_SOFT_FILTERS`：移除弱偏好后仍无结果，继续移除二级分类。
- `NO_RESULT_AFTER_SECONDARY`：移除二级分类后仍无结果。
- `NO_RESULT_AFTER_ALL_RELAX`：保留城市和一级分类后仍为空。

UI 文案示例：

```text
未找到完全匹配结果，已优先移除弱偏好：亲子、需预约。
```

---

## 6. 去重、名称归一化与手动 POI

### 6.1 稳定键

有平台 ID 时：

```text
dedupeKey = "amap:" + providerPoiId
```

无平台 ID 的手动或临时 POI：

```text
tempFingerprint = "fp_" + sha256(normalizeName + "|" + adcodeOrCity + "|" + lat5 + "," + lng5).slice(0, 16)
dedupeKey = "manual:" + tempFingerprint
```

其中 `lat5/lng5` 为坐标保留 5 位小数；缺少坐标时使用固定占位 `no-coordinate`，仍以名称和城市生成首次指纹。`tempFingerprint`、`dedupeKey` 和后续 `solverPoiId` 都在手动 POI 首次创建时固化；用户之后通过地理编码或经纬度编辑修正坐标时只更新 `identity`、`locationStatus` 和确认状态，不重新计算指纹，避免同一手动地点的收藏、清单引用和 solver ID 漂移。

`dedupeKey` 是收藏和清单加入时的幂等键；`basketItemId` 只是浏览器行实例 ID，不能承担跨入口去重或 solver POI 主键职责。

### 6.2 名称相似判定

自动合并采用保守规则：

1. Unicode NFKC 归一化、转小写、去除所有空白。
2. 去除括号补充说明，例如“（古城店）”仅作为分店信息，不参与主名称强匹配。
3. 两个平台 POI 之间，若同 adcode、归一化名称完全相同且距离不超过 100 米，可由服务端保守判为同一 POI 并去重。
4. 名称相似度 `difflib.SequenceMatcher.ratio() >= 0.85` 且距离不超过 100 米，可提示“可能重复”。该相似提示适用于平台点之间以及手动点与平台点之间；M1 不自动合并手动点与平台点，只提示并让用户选择是否移除。
5. 同名连锁、距离较远或置信不足时只给非阻断重复提示。

城市名标准化使用同一套保守规则：NFKC、去首尾空白、转小写，并去除末尾常见行政后缀“市、区、县、自治州、地区、盟”等；无法确定时保留原值并交给 `city_unverified`，不做激进别名合并。

搜索服务端至少保证同页按 `providerPoiId` 去重；前端维护本次会话跨页 `seenDedupeKeys`，避免加载更多时重复卡片。

### 6.3 手动添加

手动添加必须让用户选择类别：景点或美食。支持两种方式：

手动 POI 的存储字段固定为：

```json
{
  "provider": "manual",
  "providerPoiId": null,
  "tempFingerprint": "fp_...",
  "dedupeKey": "manual:fp_...",
  "category": "food",
  "classification": {
    "catalogVersion": "explore-catalog-v1",
    "primaryKey": null,
    "secondaryKey": null,
    "facets": {},
    "preferences": []
  }
}
```

M1 手动添加只强制 `category=sight|food`；用户未选择一级/二级分类时，`primaryKey/secondaryKey` 必须为 `null`，不得伪造目录分类或默认归入某个 key。

- 输入名称、地址和城市，调用 `/solver/geocode`，展示解析出的标准地址和坐标，用户确认后保存。
- 直接填写名称、纬度、经度；地址和 adcode 可空，但提交 solver 前必须能确认城市。

`/solver/geocode` 现有契约：

- 成功返回 `name/address/lat/lng/adcode/provinceName/cityName/districtName`。
- 地址为空返回 `400 ADDRESS_REQUIRED`。
- 未解析到返回 `404 GEOCODE_NOT_FOUND`。

M1 只自动采用第一个地理编码结果，但必须在保存前展示完整地址并要求用户确认；解析失败时保留经纬度手动输入入口。

---

## 7. 收藏夹本地模型

### 7.1 存储 Key

```text
xwy_favorites_v1
```

### 7.2 Favorite 结构

```json
{
  "schemaVersion": 1,
  "favoriteId": "fav_...",
  "clientMutationId": "cmid_...",
  "provider": "amap",
  "providerPoiId": "B0...",
  "tempFingerprint": null,
  "dedupeKey": "amap:B0...",
  "category": "sight",
  "classification": {
    "catalogVersion": "explore-catalog-v1",
    "primaryKey": "nature",
    "secondaryKey": "lake_mountain_sea",
    "facets": {},
    "preferences": []
  },
  "identity": {
    "name": "洗马河公园",
    "address": "...",
    "lat": 22.791,
    "lng": 100.983,
    "adcode": "530800",
    "cityName": "普洱市"
  },
  "referenceHours": {
    "rawText": "08:00-18:00",
    "fetchedAt": "2026-12-15T21:00:00+08:00",
    "source": "amap_biz_ext",
    "kind": "open_window",
    "confidence": "low",
    "referenceOnly": true,
    "weekCoverageComplete": false
  },
  "verificationState": "fresh",
  "lastVerifiedAt": "2026-12-15T21:00:00+08:00",
  "verificationSource": "amap_text_search",
  "createdAt": "2026-12-15T21:00:00+08:00",
  "updatedAt": "2026-12-15T21:00:00+08:00"
}
```

收藏时必须快照当时的 `classification`（含 `facets/preferences`）和完整 `referenceHours`；`referenceHours` 与 `ExplorePoi.referenceHours` 同构，不能只保存原始文本。

身份字段分开写入：

- 搜索结果加入：`verificationState="fresh"`、`verificationSource="amap_text_search"`、`lastVerifiedAt=本次搜索时间`。
- 用户通过地理编码或经纬度确认手动地点：`verificationState="fresh"`、`verificationSource="user_geocode_confirm"` 或 `"user_manual_coordinates"`、`lastVerifiedAt=确认时间`；`user_confirmed` 不是状态枚举。
- 手动创建但城市/坐标尚未确认：`verificationState="unknown"`、`verificationSource="user_input"`，`lastVerifiedAt` 可为 `null`。

M1 的 `unknown` 是在架构 `fresh/stale/needs_confirmation/invalid` 四态之外新增的本地未验证状态；M2 接入服务端时再映射为 `needs_confirmation` 或 `invalid`。

### 7.3 收藏交互规则

- 爱心是唯一收藏操作；不实现双击收藏。
- 空心表示未收藏，实心表示已收藏，按钮必须有 `aria-pressed` 并支持键盘操作。
- 收藏成功显示轻动效和“已加入收藏夹”，可撤销。
- 同一 `dedupeKey` 幂等收藏，不产生重复 Favorite。
- 取消收藏不删除清单条目；若该 POI 仍在清单中，提示：

```text
已取消收藏，本次清单中的地点仍保留。
```

- 收藏夹 UI 只按景点/美食分组，但存储保留完整分类。

### 7.4 导出与损坏备份

M1 提供“导出收藏 JSON”，文件名形如：

```text
xiangwei-favorites-YYYYMMDD.json
```

当 `xwy_favorites_v1` JSON 解析失败时：

1. 将原始字符串和失败时间写入固定 key `xwy_favorites_v1__corrupt_latest`：

```json
{
  "corruptedAt": "2026-12-15T21:00:00+08:00",
  "originalText": "..."
}
```

2. 只保留最近 1 份损坏备份。
3. 只有损坏备份写入成功后，才允许重置正式 key；若备份 key 也因存储空间不足写入失败，不得清空原始字符串，应提示用户先复制损坏数据或导出收藏。
4. 收藏夹空状态提供“复制损坏数据”入口，便于用户自救。

清单 key `xwy_route_basket_v1` 使用相同策略，备份 key 为 `xwy_route_basket_v1__corrupt_latest`。

### 7.5 跨标签页合并

M1 不做实时协同，只处理同一浏览器多个标签页的 `storage` 事件：

- BasketItem、草稿参数等带 `updatedAt` 的单条记录采用条目级 last-write-wins。
- Favorites 按 `dedupeKey` 做并集合并；同一 `dedupeKey` 下优先保留 `updatedAt` 更新的记录，取消收藏以较新的 tombstone 为准，避免旧标签页把已取消收藏重新写回。
- Basket 移除条目时同样写入按 `basketItemId` 或 `dedupeKey` 键控的删除记录；旧标签页的未删除快照与 tombstone 冲突时，以 `deletedAt/updatedAt` 更新者为准，不能把已移除条目重新合并回清单。
- 合并后重新派生 blockers/warnings，不直接信任其他标签页缓存的派生结果。

统一删除记录结构：

```json
{
  "recordType": "favorite | basket_item",
  "recordKey": "amap:B0... 或 basketItemId",
  "deletedAt": "2026-12-15T21:00:00+08:00",
  "updatedAt": "2026-12-15T21:00:00+08:00",
  "clientMutationId": "cmid_..."
}
```

M1 可将 tombstone 与正式记录保存在同一存储结构或独立的 `xwy_*_tombstones_v1` key 中；删除记录至少保留 30 天并在每次成功合并后清理过期项，不要求永久保存。

---

## 8. 本次路线清单

### 8.1 存储 Key

```text
xwy_route_basket_v1
```

### 8.2 BasketItem 结构

```json
{
  "schemaVersion": 1,
  "basketItemId": "bi_uuid",
  "favoriteId": "fav_...",
  "source": "favorite | search_direct | manual",
  "provider": "amap",
  "providerPoiId": "B0...",
  "tempFingerprint": null,
  "dedupeKey": "amap:B0...",
  "solverPoiId": "amap_B0...",
  "category": "sight",
  "name": "洗马河公园",
  "address": "...",
  "lat": 22.791,
  "lng": 100.983,
  "adcode": "530800",
  "cityName": "普洱市",
  "stayMin": 120,
  "stayMinSource": "default",
  "mustGo": false,
  "mealPeriod": null,
  "mealPeriodNote": null,
  "dayIndex": null,
  "hoursInput": null,
  "verificationState": "fresh",
  "lastVerifiedAt": "2026-12-15T21:00:00+08:00",
  "verificationSource": "amap_text_search",
  "cityConfirmed": false,
  "blockers": [],
  "blockersDerivedAt": "2026-12-15T21:00:00+08:00",
  "warnings": [],
  "capacityRejected": false,
  "lastCapacityDiagnostic": null,
  "createdAt": "2026-12-15T21:00:00+08:00",
  "updatedAt": "2026-12-15T21:00:00+08:00"
}
```

字段说明：

- M1 单日流程中 `dayIndex` 始终为 `null`，不展示分天选择。
- `mealPeriod` 可选值为 `breakfast | lunch | afternoon_tea | dinner | night_snack`；它和 `mealPeriodNote` 都只是本地备注，不进入 solver 请求。
- `hoursInput` 形如 `{"openTime":"11:00","closeTime":"14:00"}`，未填写为 `null`，不得默认全天。
- `warnings` 放非阻断提示，例如 `possible_duplicate`。
- `blockers` 是由 `deriveBlockers(item, targetCity, draftParams)` 派生的当前阻断集合，示例中的空数组只是初始快照；每次渲染、目标城市变化或条目字段变化后必须重算。localStorage 可缓存 `blockersDerivedAt`，但加载后仍需用当前目标城市和草稿参数重新派生，不能把旧 blocker 当作最终事实。
- `capacityRejected` 是上一次 solver 容量失败后的临时回填状态；任何会改变 `/solver/plan` 请求体的修改都必须清除旧容量标记和诊断，包括目标城市、日期、起点、`taxiAllowed`、步行参数、条目增删、`stayMin`、`mustGo`、`hoursInput/openWindow` 等。只修改 `mealPeriod`、`mealPeriodNote`、卡片备注或 UI 折叠状态时不清除，因为这些字段不进入 solver 请求。

### 8.3 稳定 Solver POI ID

`solverPoiId` 是同一逻辑 POI 在未来新方案中的稳定请求 ID：

- 高德 POI：沿用 `/solver/place` 现有格式 `amap_<providerPoiId>`。
- 手动/临时 POI：`solverPoiId = "tmp_" + tempFingerprint`；由于 `tempFingerprint` 已以 `fp_` 开头，结果形如 `tmp_fp_xxxxxxxxxxxxxxxx`。`manual:` 只是 `dedupeKey` 前缀，不参与 `solverPoiId` 拼接。
- 同一 `dedupeKey` 从搜索、收藏或手动入口重复加入时，使用相同 `solverPoiId` 并按 `dedupeKey` 幂等合并，不生成重复清单项。

当前 solver 生产代码只把 `poiId` 作为字典键和 patch 匹配键，不校验 `amap_`/`tmp_` 前缀、字符集或长度；M1 仍必须保证每次创建 plan 时 `poiId` 非空且在该请求内唯一。`amap_`/`tmp_` 是 M1 侧稳定 ID 命名约定，solver 不解析前缀。空 ID、`null` 或同一请求内重复 ID 不受 M1 支持。

已创建的 solver plan 不可变。旧方案 revise 中的 `stayOverrides`、`removedPoiIds` 必须使用该旧方案请求快照里的 `poiId`；不能用浏览器当前 basket 的新 ID 改写历史 patch。当前 basket 稳定 ID 只保证未来新 plan 和清单内引用一致。

### 8.4 默认停留时长

| 类型 | 默认值 |
|---|---:|
| 景点 `sight` | 120 分钟 |
| 美食 `food` | 90 分钟 |

M1 只有景点和美食两个添加入口，不展示 `other=40` 默认项；手动添加也必须二选一。

用户修改后写入：

```text
"stayMinSource": "user"
```

后续重新导入草稿或合并重复条目时，不得用默认值覆盖用户值。solver 自身的 `merge_pois` 也遵循“任一来源为 user 时保留用户值”的现有逻辑。

### 8.5 用餐时段

M1 允许在清单条目中选择早餐、午餐、下午茶、晚餐、夜宵，并在清单和导入前确认页展示为备注。该字段不参与 solver 排序、营业时间推断或时间约束；不得在结果页声称 solver 已按用餐时段优化。

### 8.6 营业时间输入映射

只有用户同时填写合法 `HH:MM` 且 `openTime < closeTime` 时，才在创建 solver 请求时根据本次 `startDate` 构造 `openWindow`。例如 `startDate=2026-12-20`（周日，ISO weekday=7）：

```json
{
  "kind": "open_window",
  "confidence": "user",
  "weekCoverageComplete": true,
  "source": "manual_input",
  "segments": [
    {
      "openTime": "11:00",
      "closeTime": "14:00",
      "weekdays": [7]
    }
  ]
}
```

`solver/hours.py` 将 `weekdays: []` 定义为“全周有效”，不是“仅当前规划日期”。因此 M1 单日请求必须发送 `[isoWeekday(startDate)]` 单元素数组；只有从第三方数据解析出的全周营业时段才允许使用 `[]`。现有 `solver_web/plan_page.html` 的空数组写法只在其单日表单语义下恰好覆盖所选日期，M1 桥接层不沿用该简写，避免未来复用多日能力时把用户单日声明误当成全周声明。

校验规则：

- 时间格式非法、空值不完整或 `openTime >= closeTime` 时写入 M1 前端 blocker `invalid_hours`，提交前拦截。
- M1 不支持跨午夜时段；例如 22:00–02:00 提示用户拆分为次日或暂不填写。
- `hoursInput=null` 时请求中的 `openWindow` 也必须为 `null`，不能伪造成全天营业。
- `INVALID_HOURS_INPUT` 是 solver 对绕过前端的非法 `openWindow` 请求返回的服务端校验码；M1 正常路径应先由 `invalid_hours` blocker 拦截，不能依赖 solver 400 做主要表单校验。

### 8.7 清单移除与清空

- 移除清单条目只删除 BasketItem；若 `favoriteId` 存在，Favorite 保留。
- 清空清单需二次确认；不清空收藏夹。
- 取消收藏不自动删除 BasketItem，只提示清单仍保留。

### 8.8 数量提示

M1 不复制 solver 的 first-fit、步行预算或营业时间装箱算法，只做硬计数和预期提示：

- M1 单日清单最多保留 6 个可规划点，达到 6 个时禁止继续加入并提示“单日最多 6 个点”。
- 全程 18 个是 solver 在 `dayCount<=3` 时的总量上限；M1 单日 UI 不触发多日 18 点场景，但请求映射仍保留 solver 校验。
- 默认景点 120 分钟、美食 90 分钟，未计路程时 4 个景点已接近单日时间窗，因此输入区固定提示：

```text
默认停留时长下单日通常更适合 3–4 个点；最多可添加 6 个，但能否在 09:00–20:00 内走完以 solver 结果为准。
```

前端计数不能替代 solver 校验；`DAY_CAPACITY_EXCEEDED`、`TOO_MANY_POIS` 和时间冲突仍以服务端响应为准。

---

## 9. 城市、身份与阻断状态

### 9.1 收藏可跨城，规划按目标城市隔离

- 收藏和搜索阶段不限制城市，允许跨城收藏。
- Basket 可暂存不同城市条目。
- 清单抽屉必须提供“目标规划城市”选择器；默认取当前搜索城市，其次取第一个有效条目城市。
- 非目标城市条目写入 `out_of_city` blocker，不能提交到当前 solver plan。
- 用户可切换目标城市、移除条目，或保留在清单但不提交。
- M1 前端城市判定必须与当前 `solver/geo.py` 的 `city_scope_code()` 保持一致：6 位 adcode 中，北京、天津、上海、重庆取前 2 位，其他城市取前 4 位；两侧前缀均有效且不相等时判为 `out_of_city`。
- 任一 adcode 缺失或不是 6 位数字时，solver 当前不会返回 `POI_OUT_OF_CITY`。M1 用标准化城市名做补充判断：两侧城市名均非空且明确不同，可判为 `out_of_city`；城市名相同但 adcode 缺失时不阻断，记录条目级 `adcode_missing` 警告并允许提交，请求中对应 `adcode` 传 `null`；仍无法确认是否同城时写入 `city_unverified`，由用户确认城市或坐标。用户显式确认后设置 `cityConfirmed=true` 并清除该 blocker。
- 对缺少 adcode 但已有完整坐标的手动点，M1 可提供“尝试地址解析补全”按钮，但不强制在提交前补成 adcode。代码核对结果：`validate_request()` 只强制起点 `name/lat/lng`，`start.adcode` 或 POI `adcode` 为空时跳过跨城前缀校验，因此 `adcode=null` 不会因字段类型被拒；但 M1 不得把它描述成 solver 已完成城市校验。
- M1 不声称当前 solver 已实现“adcode 缺失时回退城市名严格相等”；城市名比较只是 M1 前端阻断/放行策略。前端允许提交的有效 adcode 条目不得与 solver 的 `POI_OUT_OF_CITY` 规则冲突。

### 9.2 身份新鲜度

M1 不批量刷新收藏夹。身份字段 TTL 为 24 小时，但只在以下时机处理：

- 用户点击“生成路线”前，对本次选中且 `verificationState` 为 `stale/needs_confirmation` 的条目提示确认。
- 缺坐标时调用地理编码或要求手动补坐标。
- 用户也可主动点击“重新校验”。

状态含义：

| `verificationState` | 含义 | 是否允许提交 |
|---|---|---|
| `fresh` | 本次搜索/解析或 24h 内确认过 | 允许 |
| `stale` | 超过身份新鲜期 | 用户确认沿用已保存坐标后允许，或刷新后提交 |
| `needs_confirmation` | 坐标/adcode/名称存在差异或城市无法确认 | 用户显式选择沿用、刷新或修正后允许 |
| `invalid` | 缺有效坐标、明确跨城未处理或 POI 不可用 | 不允许 |
| `unknown` | 手动数据未验证且无 adcode | 不单独按状态拦截；坐标、城市和营业时间 blocker 清除后允许 |

`verificationState="unknown"` 本身不产生新的 solver 字段，也不单独构成 blocker：若缺少坐标则由 `missing_location` 拦截，若城市无法确认则由 `city_unverified` 拦截；坐标有效且目标城市可按城市名/adcode/用户选择确认时，可进入草稿，同时保留本地未验证来源。

营业时间独立于身份新鲜度；即使坐标是 `fresh`，第三方营业时间仍只是参考，不能升级为用户确认事实。

### 9.3 Blockers 与 Warnings 分离

`blockers[]` 使用稳定 code：

- `missing_location`：缺少有效经纬度。
- `out_of_city`：与目标城市/adcode 不一致。
- `city_unverified`：无法判断城市。
- `invalid_hours`：用户输入营业时间非法或跨午夜。
- `invalid_coordinates`：经纬度超出合法范围。

`ExplorePoi.locationStatus` 与提交 blocker 的映射为：`missing_coordinate` → `missing_location`；`invalid_coordinate` → `invalid_coordinates`；`ok` 不产生坐标 blocker。

`warnings[]` 使用稳定 code：

- `possible_duplicate`：可能与另一条清单重复。
- `default_stay`：仍使用默认停留时长。
- `reference_hours_unverified`：营业时间仅来自第三方参考；当 `referenceHours.weekCoverageComplete=false`、`confidence="low"` 或存在原始文本但无结构化时段时派生。
- `meal_period_local_only`：用餐时段仅为备注，不参与排程。
- `adcode_missing`：清单条目或目标城市缺少有效 adcode，当前依据城市名/坐标继续，solver 可能无法执行跨城诊断。

搜索响应中的 `warnings=["adcode_missing"]` 是查询层提示，只描述本次城市检索；加入清单后是否生成条目级 `adcode_missing` 由 `deriveBlockers/deriveWarnings` 重新计算，两层警告不自动复制传递。

Warnings 不阻断提交；Blockers 未清除时不能写入规划草稿。

---

## 10. 容量失败回填

当前 solver 在请求容量校验阶段返回 HTTP 422，响应体结构已经固定为：

```json
{
  "error": "DAY_CAPACITY_EXCEEDED",
  "layer": "request_validation",
  "unplacedPoiIds": ["amap_B0..."],
  "diagnostics": [
    {
      "poiId": "amap_B0...",
      "name": "洗马河公园",
      "distanceM": 0,
      "travelModeEstimate": "walk_optimistic",
      "estimatedTravelSec": 0,
      "staySec": 7200,
      "estimatedSinglePoiSec": 7200,
      "dayPackingLimitSec": 32400,
      "exceedsSinglePoiLimit": false
    }
  ],
  "actions": [
    "remove_poi",
    "increase_day",
    "assign_day_index",
    "enable_taxi",
    "change_local_start"
  ]
}
```

该响应不创建 `planId`，也没有可调用的 revise 冲突 patch。前端必须：

1. 保留 basket、草稿、日期、起点、交通和停留参数。
2. 读取 `unplacedPoiIds`、`diagnostics` 和 `actions`；字段名以当前 `solver_web/routes_plan.py` 为准。
3. 用 `diagnostics[].poiId` / `unplacedPoiIds[]` 与 basket 的 `solverPoiId` 匹配，设置 `capacityRejected=true` 和完整 `lastCapacityDiagnostic`。
4. 在对应条目上显示“当前安排未放入”，并展示距离、估算交通、停留和单日装箱上限等诊断。
5. 只渲染 M1 单日产品支持的响应动作：
   - `remove_poi`：允许移出本次清单；
   - `enable_taxi`：当前未允许打车时引导开启；已允许时禁用或隐藏；
   - `change_local_start`：引导修改起点。
   `increase_day`、`assign_day_index` 属于 solver 已保留但 M1 多日 UI 未开放的动作，M1 不渲染对应控件，改为提示“减少点数、缩短停留、启用打车或更换起点后重试”。
6. “缩短停留”是 M1 提供的本地编辑快捷入口，不是 422 `actions` 中的服务端动作；用户修改后重新发起创建请求。
7. 不自动删除收藏，不静默丢弃未放置点。

任何会改变 `/solver/plan` 请求体的修改都会清除全部条目的旧 `capacityRejected` 和 `lastCapacityDiagnostic`，包括目标城市、日期、起点、交通参数、条目增删、停留、必去、营业时间；仅修改本地用餐备注不清除。用户从 `/explore/` 重新生成草稿或获得新 `draftId` 本身也不清除容量标记，因为草稿快照对应的 solver 请求体可能尚未变化；只有上述请求字段实际变化后才清除。若用户未改请求直接重试，旧诊断继续展示，solver 仍可能返回相同 422。

---

## 11. 规划草稿与 Solver 桥接

### 11.1 草稿 Key 与 TTL

```text
xwy_plan_draft_v1
```

草稿结构：

```json
{
  "draftVersion": 1,
  "draftId": "draft_uuid",
  "city": "普洱市",
  "adcode": "530800",
  "startName": "普洱学院",
  "startLat": 22.777,
  "startLng": 100.966,
  "startAdcode": "530800",
  "startDate": "2026-12-20",
  "dayCount": 1,
  "taxiAllowed": true,
  "walkMaxM": 3000,
  "walkBudgetM": 6000,
  "basketItemIds": ["bi_..."],
  "createdAt": "2026-12-15T21:00:00+08:00",
  "updatedAt": "2026-12-15T21:00:00+08:00",
  "expiresAt": "2026-12-16T21:00:00+08:00"
}
```

草稿 TTL 为 24 小时。`draftVersion` 是草稿 schema 版本，不用于判断同一次生成是否变化；每次从 `/explore/` 点击“去确认路线”都生成新的 `draftId` 和 `expiresAt`，同一次生成内更新参数时保留同一 `draftId` 并刷新 `updatedAt`。过期后 `/solver/` 不自动预填，并提示“清单草稿已过期，可返回发现页重新生成”。草稿过期只影响 solver 预填快照，不清空 `xwy_route_basket_v1` 清单；用户返回 `/explore/` 后可再次生成草稿。

### 11.2 导入分支

`/solver/` 只在页面首次加载且用户尚未手动修改表单时，按 `draftId` 自动读取一次有效草稿和 basket：

- **全部命中**：预填表单和 POI 行，显示导入横幅。
- **部分命中**：预填仍存在的条目，并提示“N 个清单条目已不存在或被移除”。
- **0 条命中**：忽略草稿，不显示空 POI 行，不阻塞 solver 原页面使用。
- 草稿过期：不覆盖当前表单，显示“返回发现页重新生成”入口；清单仍保留。
- `formDirty` 用事件标志判定，而不是深度比较草稿：页面加载或成功导入后初始化为 `false`，任一 solver 表单字段触发 `input/change` 后设为 `true`。首次自动导入后，页面不再监听 basket 变化并自动覆盖用户正在编辑的日期、起点、交通或 POI 行。用户从 `/explore/` 再次点击“去确认路线”会生成新的 `draftId`；`/solver/` 比较上次导入的 `draftId`：相同则不重复覆盖；不同且 `formDirty=true` 时必须先弹确认：“重新导入会覆盖当前未生成方案的表单修改，是否继续？”用户确认后才覆盖并重置 `formDirty=false`；若 `formDirty=false`，可直接导入新 `draftId`。

草稿中的 `startDate` 只是日期选择器初值；用户在 `/solver/` 确认页修改日期后，提交和营业时间 `weekdays` 映射一律以最终 `startDate` 为准。
- 草稿中的 `basketItemIds` 不删除，用户仍可返回 `/explore/` 修改。

导入横幅：

```text
已从本次清单导入 N 个地点。请确认日期、起点、交通和停留时间后生成路线。
```

若存在 `stayMinSource="default"` 的条目，在提交按钮上方显示：

```text
有 N 个地点使用默认停留时间（景点 120 分钟、美食 90 分钟），可逐项修改后再生成。
```

该提示必须在首次提交前展示，不能等 solver 返回后才出现。

### 11.3 完整请求映射

M1 提交到 `POST /solver/plan` 的请求体为：

```json
{
  "city": "普洱市",
  "adcode": "530800",
  "startDate": "2026-12-20",
  "dayCount": 1,
  "taxiAllowed": true,
  "walkMaxM": 3000,
  "walkBudgetM": 6000,
  "start": {
    "name": "普洱学院",
    "lat": 22.777,
    "lng": 100.966,
    "adcode": "530800"
  },
  "pois": []
}
```

顶层字段映射：

| Solver 字段 | 来源/默认值 |
|---|---|
| `city` | 草稿目标城市名，必填 |
| `adcode` | 草稿目标 adcode；无法取得时传 `null`，不得传空字符串或伪造行政区划码 |
| `startDate` | 以 `/solver/` 确认页最终值为准；草稿值仅作初值，默认明天 |
| `dayCount` | M1 产品入口固定 `1`，导入后隐藏或禁用多日选择；solver 后端 1–3 日能力和测试保留 |
| `taxiAllowed` | 草稿值；默认 `true`，与现有 solver 页面一致 |
| `walkMaxM` | 默认 `3000`，允许范围以 solver 校验为准 |
| `walkBudgetM` | 默认 `6000`，允许范围以 solver 校验为准 |
| `start` | 用户确认的每日同一起点；`adcode` 缺失时同样传 `null`，起点名称、纬度、经度仍必填 |

每个 POI 映射为：

```json
{
  "poiId": "amap_B0...",
  "name": "洗马河公园",
  "lat": 22.791,
  "lng": 100.983,
  "adcode": "530800",
  "kind": "sight",
  "stayMin": 120,
  "mustGo": false,
  "dayIndex": null,
  "openWindow": null
}
```

映射规则：

- `kind` 使用 solver 现有枚举；M1 只产生 `sight | food`，`other` 仅在历史数据或缺省值兼容时由 solver 处理，M1 新增/手动添加必须显式选择 `sight | food`。
- M1 显式发送 `"dayIndex": null`，表示未指定日期，由 solver 在单日请求内处理；当前 solver 对缺省和 `null` 均按未指定处理，但显式传值可避免请求 DTO/测试快照歧义。
- `stayMin`、`mustGo` 来自 basket；`openWindow` 由 `hoursInput` 和顶层 `startDate` 映射，用户单日时段的 `segments[].weekdays` 必须是 `[isoWeekday(startDate)]`，未填写时为 `null`。
- `mealPeriod`、`mealPeriodNote`、`classification`、`favoriteId`、`basketItemId`、`dedupeKey`、`warnings`、`blockers`、`capacityRejected`、`lastCapacityDiagnostic` 等 solver 未声明字段不得发送，避免请求快照膨胀。

### 11.4 日期和请求错误

- 日期选择器最早为今天；Asia/Shanghai 当前时间超过 09:00 时，前端提示选择明天并禁用当日提交。该判断不能只在页面初始化时执行：用户停留跨过 09:00 后，点击生成时必须再次校验，再决定是否发起 `/solver/plan`。
- 服务端 `START_TIME_PASSED`、`PAST_DATE`、`INVALID_DATE` 仍是最终权威。
- `POI_OUT_OF_CITY`、`START_INVALID`、`INVALID_DAY_COUNT`、`TOO_MANY_POIS` 等错误按 solver `details` 展示，不创建 planId。
- `422 DAY_CAPACITY_EXCEEDED` 按第 10 节回填；该错误发生在创建 plan 前，不返回 `planId`。
- 创建接口 `429 QUEUE_FULL` 显示“当前试用人数较多，请稍后再试”。这是同步队列容量错误码，不能改写成 `queue_starved`。
- plan 创建成功后，若异步状态进入 `failed` 且错误码为 `QUEUE_STARVED`（内部排队饿死判定使用 `queue_starved_while_waiting`），solver 页面按现有失败/重试文案展示；M1 不把它与同步 `429 QUEUE_FULL` 合并为同一个分支。

---

## 12. 状态流转

### 12.1 收藏

```text
未收藏 --点击爱心--> 已收藏
已收藏 --再次点击--> 未收藏
取消收藏时 BasketItem 保留并提示
```

### 12.2 清单条目

```text
搜索直接加入 / 收藏加入 / 手动添加
→ 根据坐标、城市、营业时间生成 blockers/warnings
→ blockers 为空：可导入草稿
→ blockers 非空：定位问题并允许修正/移除
→ solver 容量 422：capacityRejected=true
→ 用户修改后清除容量标记并可重新提交
```

移除清单不会删除收藏；清空清单不会删除收藏。

### 12.3 Solver 方案

沿用 solver 状态：

```text
queued → running → feasible | indeterminate | infeasible | failed | cancelled
```

`infeasible` 文案必须保持“当前 P0 贪心营业段选择、有限排列枚举和缩短策略下未找到安排”，不得表述为客观无解或 `provenHardImpossibility=true`。

---

## 13. 异常文案

| 场景 | 用户提示 |
|---|---|
| 搜索无结果 | 没有找到完全匹配的地点，可清空筛选、减少条件或手动添加。 |
| 自动放宽 | 已移除弱偏好：xxx；或已移除二级分类。 |
| 搜索服务失败 | 地点搜索暂时不可用，可重试或手动添加。 |
| 缺少坐标 | 该地点缺少有效坐标，请重新搜索或手动填写经纬度。 |
| 跨城 | 该地点不属于当前规划城市，可切换城市或移出本次清单。 |
| 城市待确认 | 无法判断该地点城市，请确认地址、adcode 或坐标。 |
| 营业时间非法 | 请填写合法且不跨午夜的当日营业时间，或清空后提交。 |
| 可能重复 | 可能与清单中的另一个地点重复，请确认是否仍要加入。 |
| 达到数量上限 | 单日最多 6 个点；默认停留时长下通常 3–4 个点更稳妥。 |
| 过 09:00 | 今天已过 09:00，请选择明天。 |
| 容量失败 | 有 N 个点当前未排入，请根据距离和停留诊断减少点、缩短时间或调整交通。 |
| 草稿过期 | 清单草稿已过期；本次清单仍保留，可返回发现页重新确认并生成。 |
| 草稿部分丢失 | 部分清单条目已不存在，已导入剩余 N 个地点。 |
| 清单已变更 | 导入后若返回清单修改，请重新点击“去确认路线”覆盖旧草稿。 |
| 本地存储损坏 | 本地数据已损坏，已将原始内容复制到固定备份 key 并重置；可复制备份文本自救。M1 只提供收藏 JSON 导出，不承诺 JSON 导入恢复。 |
| 存储已满 | 浏览器本地存储已满，请导出收藏 JSON 并删除部分收藏后重试。 |

---

## 14. 验收标准

### 14.1 Catalog 与搜索

- [ ] 从 5050 首页可进入 `/explore/`，浏览器地址始终在 5050。
- [ ] 景点和美食首版分类与 PRD 一致，未开放分类不渲染。
- [ ] 一级分类必选；二级可不限；可选 chip 合计最多 3 个，超限后其余禁用。
- [ ] 超过 3 个筛选的直接 API 请求返回 `400 INVALID_FILTERS`。
- [ ] `adcode` 缺失但 `city` 存在时仍可搜索，响应 `query.adcode=null` 且包含 `adcode_missing` 警告；城市也缺失时返回 `400 CITY_REQUIRED`。
- [ ] `/api/explore/catalog` 的 `primaryGroups` 和 `chips` 均包含 PRD 规定的 9 个基础字段和 `group`，不依赖服务端返回 `selected/disabled`；M1 未开放分类和 chip 不返回。
- [ ] 弱偏好不显示为平台已验证事实，chip 使用 `runtimeStatus="preference"` 和 `displayStyle` 指定样式。
- [ ] `pageSize` 默认 20、上限 50；`pageSize=100` 被钳制为 50，非法页码回退第 1 页。
- [ ] 零结果时服务端最多执行 3 次上游检索，并返回实际 `relaxedFilters`。
- [ ] 搜索结果按平台 ID 去重，跨页不重复展示同一 `dedupeKey`。
- [ ] 图片失败、缺坐标、接口错误和空结果均有对应 UI，不白屏。

### 14.2 收藏、导出与清单

- [ ] 爱心可收藏/取消，刷新后保留；不响应双击收藏。
- [ ] 收藏夹只按景点/美食分组，存储包含完整 `classification` 和与搜索结果同构的 `referenceHours` 快照。
- [ ] 同一 POI 从搜索、收藏或手动入口重复加入时按 `dedupeKey` 幂等，且 `solverPoiId` 在同一逻辑 POI 上保持稳定。
- [ ] 手动 POI 补全或修正坐标后不重算 `tempFingerprint/dedupeKey/solverPoiId`，只更新身份坐标和验证字段。
- [ ] 跨标签页收藏按 `dedupeKey` 并集合并，清单条目按 `updatedAt` 执行 last-write-wins。
- [ ] `verificationState="unknown"` 不单独阻断；缺坐标或城市无法确认时分别由 `missing_location/city_unverified` 阻断，可确认后允许进入草稿。
- [ ] 修改目标城市、坐标、城市确认状态或营业时间后，blockers 由纯函数重新派生；只改用餐备注不触发无关容量状态清除。
- [ ] 搜索结果可不收藏直接“加入本次”。
- [ ] 手动地点可通过地址解析或经纬度加入，类别必选；存储为 `provider="manual"`、`providerPoiId=null`，未选二级分类时分类字段为 `null` 而非伪造 key。
- [ ] 收藏取消和清单移除均生成 tombstone；旧标签页同步后不会把已删除记录合并回来。
- [ ] 从清单移除不删除收藏；取消收藏不删除清单并给出提示。
- [ ] 美食/景点默认停留分别为 90/120 分钟，用户修改后 `stayMinSource=user` 且不被覆盖。
- [ ] 用餐时段可选择并仅作为本地备注，请求体不包含该字段。
- [ ] 收藏 JSON 可导出；损坏 JSON 会写入固定备份 key 且页面可恢复。

### 14.3 城市、草稿与 Solver 桥接

- [ ] 收藏可跨城；目标城市选择器可切换，非目标城市条目不能提交；adcode 同城前缀规则与 `solver/geo.py` 一致。
- [ ] 城市名相同但 adcode 缺失的有效坐标点可提交，请求中 `adcode/start.adcode` 为 `null`，并显示 `adcode_missing` 警告；城市名明确不同或无法确认时按 blocker 处理。
- [ ] 缺坐标、城市未确认、营业时间非法时显示对应 blocker。
- [ ] 用户填写 11:00–14:00 且最终 `startDate=2026-12-20` 时，请求中的 `openWindow.segments[].weekdays` 为 `[7]`，不是 `[]`；确认页改期后按新日期重算。
- [ ] M1 单日清单达到 6 个时禁止继续加入，并显示默认时长下通常 3–4 个点的提示。
- [ ] 过 09:00 后前端禁止提交当日方案，服务端错误仍可兜底。
- [ ] 草稿包含 `draftVersion`、`draftId`、`updatedAt` 和 `expiresAt`；过期、部分丢失和全部丢失均有明确分支，过期后清单仍可重新生成草稿。
- [ ] `/solver/` 首次加载按 `draftId` 自动导入一次；`formDirty` 由表单 `input/change` 事件维护，新 `draftId` 到达且 `formDirty=true` 时必须确认覆盖，未修改时直接导入。
- [ ] 仅重新生成草稿或更换 `draftId` 不清除 `capacityRejected`；只有 solver 请求字段实际变化后才清除旧容量诊断。
- [ ] `/solver/` 能按完整请求映射预填，显式发送 `dayIndex:null`，且不发送 solver 未声明字段。
- [ ] `422 DAY_CAPACITY_EXCEEDED` 后，`unplacedPoiIds` 对应条目显示 `capacityRejected` 和诊断；响应 `actions` 按 M1 单日能力渲染，修改任意 solver 请求字段后清除旧标记。
- [ ] 创建接口 `429 QUEUE_FULL` 与异步 `QUEUE_STARVED` 失败状态分别处理。
- [ ] solver 成功后展示现有时间轴、矩阵和冲突操作。

### 14.4 自动化与人工验收分层

自动化测试不得依赖真实高德网络：

- Catalog 参数校验、筛选计数和放宽响应构造使用单元测试。
- 草稿映射、稳定 ID、营业时间映射、blocker 计算、容量 ID 回填使用纯函数测试。
- Flask 路由测试 mock 高德和 `PlanService`，断言 `/api/explore/search`、草稿桥接和 `/solver/plan` 请求体。
- 现有 solver 全量测试继续通过。

真实高德链路仅做人工冒烟：

- 普洱真实 POI 搜索、地理编码、加入清单、生成方案。
- 记录真实矩阵、营业时间未知和跨城错误，不把外部网络波动作为 CI 必过条件。

### 14.5 工程约束

- 所有用户输入（名称、地址、备注、错误文案中的 POI 名）必须使用 `textContent` 或等价转义渲染，禁止字符串拼接 `innerHTML`。
- 不 commit、不 push，除非用户明确改变要求。
- 不修改 v23 solver 时间规则、状态枚举和 `policyVersion=8`。
- 5051 仅作为开发调试入口，不作为 M1 用户入口。

---

## 15. Codex 任务拆分

### Task 1：Catalog、探索页骨架与搜索契约

- 新增版本化 catalog 数据和 `/api/explore/catalog`。
- 新增 `/explore/` 模板、导航、分类联动、chip 计数、清空筛选。
- 定义搜索请求/响应类型和服务端放宽顺序。
- 单测覆盖 catalog、`INVALID_FILTERS` 和放宽原因。

### Task 2：本地 Store、收藏夹与清单状态

- 实现 `FavoritesStore`、`BasketStore`、`PlanDraftStore`。
- 处理版本、损坏备份、配额、导出、幂等键和跨标签页 `storage` 事件。
- 实现收藏夹抽屉、清单抽屉、停留/必去/用餐备注/营业时间编辑。
- 纯函数测试覆盖稳定 ID、指纹、默认值不覆盖、blockers/warnings 派生、ISO 星期映射和数量提示。

### Task 3：搜索卡片、直接加入与手动添加

- 接入 `/api/explore/search`。
- 实现分页/加载更多、去重、图片兜底、错误/空态/放宽提示。
- 卡片爱心和“加入本次”操作。
- 手动添加、地理编码确认、经纬度校验和重复提示。

### Task 4：城市校验、容量回填与草稿

- 实现目标城市选择、基于 adcode 前缀/城市名/用户确认的跨城、缺坐标和营业时间 blocker。
- 按真实 422 schema 处理 `unplacedPoiIds`、`diagnostics`、`actions` 和修改后清除。
- 生成带 TTL 的规划草稿，并保证过期草稿不清空 basket、可重新生成。

### Task 5：Solver 草稿导入

- 修改 `solver_web/plan_page.html` 读取草稿和 basket，只在首次加载自动导入，后续覆盖需确认。
- 实现全命中、部分命中、0 命中、过期分支和默认时长提示。
- 按完整请求映射生成 `/solver/plan` 请求；用户营业时间按 `startDate` 映射为单元素 ISO weekday，不发送扩展字段。
- 增加 Flask test client 或前端映射测试。

### Task 6：真实浏览器冒烟与验收

- 使用普洱真实 POI 走通：搜索 → 收藏/直接加入/手动添加 → 移除 → 确认 → solver 结果。
- 验证刷新后收藏和清单仍在。
- 验证容量失败、跨城、过期草稿和控制台错误。
- 运行现有 solver 全量测试并记录结果。

---

## 16. M2 之后

- SQLite + 匿名设备会话、CSRF、本地数据幂等迁移。
- POI 懒刷新、临时 ID 回填、清单条目级 API 与版本冲突控制。
- 多日分天 UI 和容量失败后的分天调整。
- 住宿收藏、独立地图图层和 M4 日终锚点。
- 每日矩阵表与 3D 路线地图。
- 用餐时段进入 solver 偏好或时间约束模型。
- 账号体系和跨设备同步。

M1 的验收标准不是“分类数量完整”，而是用户能在最少步骤内把自己选中的地点成功送入 solver，并清楚区分：哪些是平台事实、哪些只是偏好、哪些是默认估算、哪些错误需要自己处理。
