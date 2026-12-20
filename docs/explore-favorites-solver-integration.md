# 发现、收藏、路线清单与 Solver 融合方案

> 状态：设计方案 v1.3，尚未实施。
> 目标：在原 Flask 网站和 5050 端口内，把“分类发现地点 → 收藏 → 组本次路线清单 → solver 精排 → 原站 3D 地图/矩阵表展示”串成一条完整链路；保留旧 Dify 跨城行程能力，不把确定性时间规则搬进 Dify。
>
> v1.1 吸收第二轮评审意见；v1.2 补齐标签支持等级、默认停留时长、日期限制、住宿地图边界和验收；v1.3 定稿入口/版本/revise/城市/TTL/身份/迁移等开工阻塞项。若前文与第 15–17 节冲突，以第 15–17 节为准。

## 1. 已确认的架构原则

1. **同源部署**：用户入口统一为 `http://127.0.0.1:5050`。
   - 原站：`/`
   - Solver：`/solver/`
   - 后续发现页：`/explore/`
   - `/planner` 继续跳转到 `/solver/`。
2. **5051 仅作独立开发入口**，不作为正式产品入口；不同端口的 `localStorage`、Cookie 不共享，不做跨端口收藏桥。
3. **模块化单体**：仍是一个 Flask app、一个端口，但旧 Dify、探索收藏、solver 分成独立模块，不继续全部堆进 `app.py`。
4. **四种状态分离**：
   - 搜索条件与搜索结果；
   - 长期收藏；
   - 本次路线清单；
   - solver 已生成方案。
5. **收藏不等于加入路线**；从路线清单移除不删除收藏。
6. **收藏数据进入 solver 前必须重新校验**，不能把旧快照当成当前坐标、城市、营业时间或营业状态。
7. **住宿第一阶段只做发现、收藏和地图标记**，不伪装成普通游览点进入时间递推。
8. **Dify 保留为信息聚合、跨城行程和文案层**；到达时刻、营业时间判定、容量、缩短、patch 重算以 Python solver 为准。

## 2. 目标用户流程

```text
进入原站
→ 打开“发现地点”
→ 选择景点/美食/住宿、一级分类、可选二级分类和筛选偏好
→ 查看真实 POI 卡片
→ 点击爱心收藏
→ 打开“本次路线清单”
→ 从收藏中勾选景点/美食
→ 确认城市、日期、天数、每日起点、交通偏好
→ 创建 solver 方案
→ 查看时间轴、冲突卡片和调整结果
→ 在原站 3D 地图查看最终采用路线
```

住宿可以被收藏和在地图上展示，但第一阶段不进入“生成路线”的 POI 列表。

## 3. 后端模块划分

建议新增：

```text
explore/
  __init__.py
  catalog.py              # 分类字典、版本、筛选维度、搜索映射
  poi_normalize.py        # 高德 POI 归一化、adcode/城市/营业时间处理
  favorites_store.py      # 收藏与路线清单存储接口
  sqlite_store.py         # 第一版服务端实现（如采用后端持久化）
  revalidate.py           # 收藏进入路线前的刷新、去重、城市校验

explore_web/
  __init__.py
  routes_explore.py       # /api/explore、/api/favorites、/api/route-basket

static/journey/
  explore-catalog.js      # 前端分类渲染辅助（数据仍以后端 catalog 为准）
  favorites-client.js     # 收藏/清单 API 或同源 localStorage 适配
  route-basket.js         # 本次清单状态、容量提示、加入 solver
  route-map.js            # 从旧 travel.html 抽出的可复用 3D 地图组件

templates/
  explore.html            # 发现与收藏页，复用原站视觉变量和导航
```

`app.py` 只负责：

- 加载环境变量和原站路由；
- 初始化 `PlanService`；
- 初始化探索/收藏存储；
- 注册 solver 与 explore Blueprint；
- 保留旧 `/api/travel-plan*`、酒店、地图代理和页面路由。

注册形态：

```python
app.register_blueprint(solver_bp, url_prefix="/solver")
app.register_blueprint(explore_bp, url_prefix="/api/explore")
```

页面路由可放在 explore Blueprint：

```text
GET /explore/
```

## 4. 分类模型

### 4.1 稳定字段

分类不直接存中文展示名，而存稳定 key：

```json
{
  "catalogVersion": 1,
  "category": "sight",
  "primaryKey": "nature",
  "secondaryKey": "lake_mountain_sea",
  "facets": {
    "fee": "free",
    "priceLevel": "mid",
    "environment": "outdoor"
  },
  "preferences": ["family", "photography"]
}
```

字段含义：

- `category`：`sight | food | hotel`。
- `primaryKey`：必选的一级分类。
- `secondaryKey`：可选二级分类；空值表示“不限”。
- `facets`：有明确维度和取值方式的筛选条件，例如价格区间、费用、室内外。
- `preferences`：兴趣偏好，主要影响搜索词、召回排序或作为用户标记，不代表平台已验证。

### 4.2 筛选逻辑

- 一级分类：单选。
- 二级分类：单选或“不限”。
- 互斥属性：单选，例如免费/收费、价格低/中/高、辣/清淡。
- 可多选兴趣：同一维度内 OR，例如“亲子、情侣”。
- 不同筛选维度之间 AND。
- 不选二级分类、不选标签时也可以直接搜索。
- 提供“清空筛选”。

### 4.3 数据支持等级

每个筛选项必须声明：

```json
{
  "key": "reservation",
  "label": "需预约",
  "selection": "single",
  "support": "query_intent",
  "queryKeywords": ["预约"],
  "amapTypes": []
}
```

支持等级：

- `verified`：数据源有稳定字段，可真实过滤或展示。
- `query_intent`：只能映射为搜索关键词或高德 type，可能漏召回或误召回。
- `user_only`：仅作为用户偏好、收藏备注或排序信号，不能显示成平台已确认事实。

“可预约、可退改、宠物友好、是否排队、辣度、亲子友好”等，如果当前高德响应没有稳定字段，默认只能是 `query_intent` 或 `user_only`。

## 5. 分类字典内容

### 5.1 景点

一级与二级：

| 一级分类 | 二级选项 |
|---|---|
| 自然风光 | 山水湖海、森林草原、峡谷瀑布 |
| 历史人文 | 古镇古村、寺庙古迹、博物馆/红色 |
| 主题乐园 | 游乐园、动物园/海洋馆、亲子乐园 |
| 城市休闲 | 地标街区、公园绿道、商圈夜景 |
| 乡村田园 | 采摘农庄、梯田花海、古村民宿 |
| 冰雪温泉 | 滑雪、温泉、避暑康养 |
| 夜游演艺 | 夜市、灯光秀、实景演出 |

筛选维度：

- 费用：不限 / 免费 / 收费。
- 价格：低 / 中 / 高。
- 人群偏好：亲子、情侣、朋友结伴。
- 环境：室内、室外。
- 预约：需预约、免预约。

其中只有价格、评分、地址、坐标、部分营业时间等接口真实返回的信息可作为事实展示；其余为搜索偏好。

### 5.2 美食

| 一级分类 | 二级选项 |
|---|---|
| 地方菜 | 本地菜、川湘粤等菜系、民族菜 |
| 小吃快餐 | 地方小吃、面食粉面、早餐夜宵 |
| 火锅烧烤 | 火锅、烧烤、涮锅 |
| 甜品饮品 | 奶茶咖啡、中式糕点、冰淇淋 |
| 异国料理 | 日韩、东南亚、西餐 |
| 素食清真 | 素食、清真、养生餐 |
| 美食街区 | 夜市、小吃街、美食市集 |

筛选维度：

- 人均：低 / 中 / 高。
- 口味：辣、清淡、其他偏好。
- 本地特色。
- 用餐方式：堂食、外带。
- 排队/预约偏好。

### 5.3 住宿

| 一级分类 | 二级选项 |
|---|---|
| 酒店 | 经济快捷、中端商务、高端度假 |
| 民宿 | 乡村民宿、海景山景、设计师民宿 |
| 度假村 | 温泉度假、海滨度假、滑雪度假 |
| 青旅客栈 | 青年旅舍、古城客栈、家庭旅馆 |
| 公寓短租 | 服务公寓、短租公寓、别墅 |
| 营地特色 | 帐篷营地、房车营地、特色住宿 |

筛选维度：

- 价格：低 / 中 / 高。
- 位置偏好：景区、市区、交通方便。
- 人群：亲子、情侣、商务。
- 设施偏好：停车、泳池、宠物。
- 退改偏好。

住宿第一阶段不进入 solver 时间轴；“可退改、泳池、宠物”等没有可靠数据源时不能标记为已验证。

## 6. 收藏与本次路线清单

### 6.1 推荐持久化方式

正式版建议使用轻量服务端存储，原因是收藏是核心产品资产，且需要跨原站页面和 `/solver/` 页面复用。

第一版可不做登录，使用匿名设备标识：

- 首次访问生成高熵 `device_id`；
- 写入 HttpOnly Cookie 或由前端保存设备 token；
- 收藏和清单按 `device_id` 隔离；
- 后续接入账号时增加 `user_id` 并迁移设备数据。

数据库可使用 Python 内置 SQLite，文件放在：

```text
runtime/explore.db
```

若只做单机快速验证，可先实现同源 `localStorage`，但存储访问必须封装成 `FavoritesRepository`，避免页面逻辑直接散落 `JSON.parse`。

### 6.2 收藏结构

```json
{
  "id": "fav_...",
  "deviceId": "dev_...",
  "category": "sight",
  "provider": "amap",
  "providerPoiId": "B0...",
  "classification": {
    "catalogVersion": 1,
    "primaryKey": "nature",
    "secondaryKey": "lake_mountain_sea",
    "preferences": ["family"]
  },
  "identity": {
    "name": "洗马河公园",
    "address": "...",
    "lat": 22.791,
    "lng": 100.983,
    "adcode": "530800",
    "cityName": "普洱市"
  },
  "userNote": "",
  "createdAt": "2026-12-15T21:00:00+08:00",
  "updatedAt": "2026-12-15T21:00:00+08:00",
  "lastVerifiedAt": null
}
```

不长期保存完整图片数组、实时价格、评分和营业时间快照；这些字段在搜索或详情刷新时重新获取。可保存少量展示缓存，但必须标记缓存时间，且不能参与 solver 判定。

幂等规则：

- 有平台 POI ID 时按 `provider + providerPoiId` 去重。
- 无平台 ID 时使用坐标、名称、地址生成临时 ID。
- 重复点击爱心为取消收藏，不产生重复记录。

### 6.3 本次路线清单结构

```json
{
  "id": "basket_...",
  "deviceId": "dev_...",
  "city": "普洱市",
  "items": [
    {
      "basketItemId": "bi_...",
      "favoriteId": "fav_...",
      "source": "favorite",
      "category": "sight",
      "name": "洗马河公园",
      "lat": 22.791,
      "lng": 100.983,
      "adcode": "530800",
      "stayMin": 120,
      "mustGo": false,
      "dayIndex": null,
      "hoursInput": null,
      "validationState": "fresh | stale | needs_confirmation | invalid",
      "sortOrder": 0
    }
  ],
  "updatedAt": "..."
}
```

清单只保存“准备规划”的点和用户显式设置，不保存 solver 结果。生成成功后可保留清单，方便用户再次调整；已生成方案通过 `planId` 与 owner token 管理。

### 6.4 本地存储降级键

若后端收藏尚未完成，第一阶段可先使用同源本地键：

```text
xwy_favorites_v1
xwy_route_basket_v1
xwy_plan_draft_v1
```

必须处理：

- JSON 损坏：备份原始内容并回退空集合；
- 存储配额异常：提示删除部分收藏；
- 重复 ID：幂等合并；
- 版本升级：按 `schemaVersion` 迁移；
- 用户清除浏览器数据：明确提示本地收藏会丢失。

## 7. 收藏进入 Solver 前的校验

从清单点击“生成路线”时，先执行轻量刷新与确认，再调用 `/solver/plan`。

### 7.1 必校验项

1. **POI 身份**：优先按平台 ID 匹配；匹配不到时按名称、城市、坐标重新搜索。
2. **城市一致性**：使用 adcode 前缀和城市名判断是否与当前规划城市一致；无法确认时不直接误杀，提示用户确认。
3. **坐标有效性**：经纬度缺失、越界或明显漂移时要求重新选择。
4. **营业时间**：
   - 高德简单时段只能作为 `referenceOnly/medium/weekCoverageComplete=false`；
   - 周覆盖不完整、跨午夜、星期不可解析时保持 unknown；
   - 用户在当前规划中显式填写后，才作为 user 高可信输入。
5. **重复点**：按平台 ID、adcode+名称、近距离+相似名称提示合并。
6. **容量**：考虑重复合并、已指定日期、未指定日期 first-fit、每日 6 点和全程 18 点。

前端容量提示只是预校验；最终参数、跨城、容量和装箱错误仍以 solver 返回为准，尤其是：

```text
400 VALIDATION_FAILED
422 DAY_CAPACITY_EXCEEDED
429 QUEUE_FULL
```

容量不足文案必须说明是“本次路线容量不足”，不是收藏夹上限。

### 7.2 映射为 solver 请求

景点和美食映射为：

```json
{
  "poiId": "...",
  "name": "...",
  "lat": 22.791,
  "lng": 100.983,
  "adcode": "530800",
  "kind": "sight | food",
  "stayMin": 120,
  "mustGo": false,
  "dayIndex": null,
  "openWindow": null
}
```

住宿不映射为普通 solver POI。用户手动补充的营业时间才构造为：

```json
{
  "kind": "open_window",
  "confidence": "user",
  "weekCoverageComplete": true,
  "source": "manual_input",
  "segments": [
    {
      "openTime": "09:00",
      "closeTime": "20:00",
      "weekdays": []
    }
  ]
}
```

## 8. API 设计

### 8.1 分类与搜索

```text
GET /api/explore/catalog?category=sight
GET /api/explore/search
    ?city=普洱市
    &category=sight
    &primary=nature
    &secondary=lake_mountain_sea
    &fee=free
    &preferences=family,photography
    &keyword=
    &page=1
```

搜索响应统一为：

```json
{
  "catalogVersion": 1,
  "items": [
    {
      "provider": "amap",
      "providerPoiId": "...",
      "name": "...",
      "category": "sight",
      "address": "...",
      "lat": 22.791,
      "lng": 100.983,
      "adcode": "530800",
      "cityName": "普洱市",
      "rating": null,
      "priceText": null,
      "referenceHours": null,
      "sourceFields": ["name", "address", "location", "adcode"],
      "preferenceOnly": ["family"]
    }
  ],
  "warnings": ["部分标签仅作为搜索偏好，不代表平台已验证。"]
}
```

### 8.2 收藏

```text
GET    /api/favorites?category=sight
POST   /api/favorites
DELETE /api/favorites/<favoriteId>
```

`POST` 按设备和平台 POI 幂等；重复提交返回同一条收藏和 `alreadyFavorite: true`。

### 8.3 本次清单

```text
GET /api/route-basket
PUT /api/route-basket
POST /api/route-basket/items
PATCH /api/route-basket/items/<itemId>
DELETE /api/route-basket/items/<itemId>
```

清单更新只保存规划草稿，不创建 solver plan。

### 8.4 校验与创建方案

可增加只读校验接口，避免无效创建：

```text
POST /api/route-basket/validate
```

但它只能做身份、城市、坐标、重复和基础数量检查；是否能在每日时间窗内走完，仍由 `/solver/plan` 异步计算。

最终创建仍调用：

```text
POST /solver/plan
X-Plan-Owner: <新方案由服务端生成>
```

多轮调整继续使用：

```text
POST /solver/plan/<planId>/revise
POST /solver/plan/<planId>/cancel
GET  /solver/plan/<planId>/progress
GET  /solver/plan/<planId>
```

## 9. 前端交互

### 9.1 发现页

- 顶部显示当前城市，可修改。
- 右上角“分类筛选”按钮打开抽屉。
- 景点 / 美食 / 住宿使用三个大 Tab。
- 一级分类必选；二级分类和筛选条件可清空。
- 不选偏好标签也能搜索。
- 卡片右下角为唯一收藏入口：带 `aria-pressed` 的爱心按钮。
- 不把双击卡片作为收藏操作，避免和详情、地图、触屏手势冲突。
- 收藏成功可播放短暂动画，并提供“查看收藏夹”。

### 9.2 收藏夹

- 只按景点、美食、住宿分组。
- 不再要求按一级/二级分类筛选。
- 景点和美食条目提供“加入路线清单”。
- 住宿条目只提供“查看位置”和“地图显示”。
- 已加入清单的点显示选中态和移除操作，但不删除收藏。

### 9.3 本次路线清单与 solver

在 `/solver/` 的“想去的点”区域增加：

```text
从收藏夹选择
```

交互要求：

- 弹窗中多选景点/美食；
- 显示已加入、重复、跨城、缺少坐标、营业时间待确认等状态；
- 超过本次容量时禁止继续添加并说明原因；
- 添加后仍可修改停留时长、日期、必去和营业时间；
- 用户确认日期、起点、天数后才点击“生成路线”。

日期、起点和天数属于本次规划参数，不写入长期收藏。

## 10. 3D 地图集成

### 10.1 不直接依赖旧 Dify 地图锚点

当前 `travel.html` 中的 `#trip-map` 是旧 Dify 结果渲染后动态生成的区域，不是稳定静态路由。直接跳转 `/#trip-map` 在没有旧行程结果时可能没有地图容器。

建议新增独立地图视图：

```text
/solver/plan/<planId>/map
```

或在 solver 结果页增加“3D 地图”Tab。

地图复用：

- `/api/travel-map-config` 获取 JS Key；
- `/_AMapService/...` 安全代理；
- 原站 3D 地图样式、marker 分类颜色和弹窗风格；
- 后续抽取出的 `static/journey/route-map.js`。

### 10.2 地图 payload

建议后端增加可测试的归一化接口：

```text
GET /solver/plan/<planId>/map-payload
X-Plan-Owner: <token>
```

返回：

```json
{
  "planId": "...",
  "policyVersion": 8,
  "days": [
    {
      "dayIndex": 0,
      "date": "2026-12-20",
      "points": [],
      "adoptedLegs": [],
      "unknownLegs": [],
      "failedLegs": []
    }
  ]
}
```

绘制规则：

- 不同日期分开，提供日期切换；
- 不画跨天连线；
- 最终采用的相邻有向段使用确认路线样式；
- unknown、failed、仅诊断假设的路段使用灰色虚线或警告样式；
- N×N 矩阵中的未采用候选格不画成路线；
- 没有真实道路 polyline 时只画虚线示意，并标注“路线示意，非实时导航轨迹”；
- 真实步行/驾车轨迹后续通过路径规划接口获取并缓存。

## 11. Dify 与旧站处理

保留：

```text
/api/travel-plan/start
/api/travel-plan/status/<jobId>
/api/travel-plan/last
/api/map-route
/api/travel-map-config
```

旧 Dify 模式继续负责：

- 跨城交通；
- 酒店和车次；
- 美团/大众点评类信息聚合；
- 大行程文案和 Markdown 结果；
- 原有 3D 地图展示。

新模式负责：

- 同一城市内逐日时间轴；
- 步行/打车矩阵；
- 营业时间和超时冲突；
- 删除、缩短、改交通、补充营业时间后的重算；
- 可解释 C/V/U 结果。

前端可明确提供两个入口：

```text
跨城灵感行程（旧版）
本地逐日精排（新版）
```

不在第一阶段强行把 solver 结果转换成旧 Dify `display_plan` 大结构；如旧页面必须展示 solver 摘要，再单独写只读 adapter。

## 12. 测试与验收

### 12.1 后端测试

新增测试至少覆盖：

- catalog 版本、稳定 key、一级/二级结构和标签数量；
- 搜索条件到高德关键词/type 的映射；
- 收藏幂等、设备隔离、删除和重复提交；
- 清单增删改、收藏移除不影响清单；
- 收藏 POI 刷新、跨城、缺坐标、低可信营业时间；
- 重复 POI 合并提示；
- 住宿不能转成 solver 游览 POI；
- basket 到 `/solver/plan` 请求映射；
- map-payload 按天聚合、不跨天连线、区分 adopted/unknown/failed；
- 未授权访问收藏、清单和 plan map payload。

现有测试继续全量通过：

```bash
cd /Users/xiang/dev/food_web
.venv/bin/python -m unittest discover -s tests_solver
```

### 12.2 浏览器验收

真实走查路径：

1. 从 5050 原站导航进入 `/explore/`。
2. 选择“景点 → 自然风光”，不选标签直接搜索。
3. 收藏两个 POI，刷新后仍存在。
4. 从收藏夹加入本次清单，移除清单后收藏仍在。
5. 填入起点、日期和天数，创建 solver 方案。
6. 验证冲突调整和结果刷新仍使用 `/solver/...` 前缀。
7. 打开 3D 地图视图，确认只画当天采用段，切换日期不出现跨天连线。
8. 验证住宿只能收藏和查看位置，不能加入时间轴。

## 13. 分阶段落地

### M1：同源主链路，最小可用

- 5050 导航和 `/explore/` 页面骨架。
- 景点/美食少量分类和高德搜索。
- 同源本地收藏与本次清单。
- 清单选择后写入 solver 表单草稿或直接构造请求。
- 复用现有 `/solver/plan`，不改变 v23 规则。

### M2：服务端收藏与校验

- 匿名设备 ID、SQLite 收藏和清单。
- 收藏刷新、城市/adcode 校验、重复提示。
- 收藏夹、清单和 solver 页面共享后端数据。
- 增加对应 API 测试。

### M3：3D 地图回接

- 抽出可复用 `route-map.js`。
- 增加 map-payload 接口和独立地图视图。
- 支持日期切换、分类 marker、采用段和异常段样式。
- 直线示意与真实 polyline 明确区分。

### M4：住宿与 Dify 协同

- 住宿分类、收藏和地图标记。
- 住宿作为每日结束锚点接入 solver。
- Dify 负责跨城信息和文案，solver 负责本地精排。
- 视使用情况增加账号登录和收藏云同步。

## 14. 明确不做

- 不把完整路线、owner token 或用户数据放进 URL。
- 不通过 5051/5050 跨端口 `localStorage` 传收藏。
- 不把未经验证的标签显示成平台事实。
- 不把住宿按普通景点停留时长塞进时间轴。
- 不把矩阵所有候选格画成最终路线。
- 不为了融合而删除旧 Dify 跨城、酒店、车次能力。
- 不承诺 P0 已证明客观无解；`infeasible` 仍表示当前贪心选段、有限排列和缩短策略下未找到可行安排。

## 15. 第二轮评审修正定稿

本节用于钉死会影响正确性和后续返工的规则；与前文不一致时以本节为准。

### 15.1 搜索筛选不能把所有偏好做 AND 硬过滤

`verified` 维度才允许作为后端硬过滤或返回后精确过滤；`query_intent` 和 `user_only` 条件不能全部拼成高德搜索词。

搜索词构造顺序：

1. 城市 + 一级/二级分类的核心关键词或高德 type。
2. 仅加入少量高区分度主意图词，例如“火锅”“古镇”“亲子乐园”。
3. “需预约、宠物友好、情侣、拍照、可退改”等弱意图不参与整串关键词拼接，只用于：
   - 结果本地排序加权；
   - 卡片偏好标记；
   - 用户收藏分类，不声称 POI 已满足。

结果为 0 或明显过少时自动逐级放宽，并在响应中返回 `relaxedFilters`：

```text
先移除弱偏好词
→ 再移除二级分类
→ 保留城市和一级分类
→ 仍为空则展示明确空状态和“清空筛选”
```

前端必须提示“已放宽哪些条件”，不能把关键词塌缩导致的空结果表述为“当地没有相关地点”。

### 15.2 可选筛选总数最多 3 个

一级、二级分类不计入“标签最多 3 个”；除此之外，用户当前选中的可选筛选 chip（包括结构化 facet 和偏好标签）总数最多为 3。

- 同一互斥维度切换取值不增加数量。
- 前端在达到 3 个后禁用其余可选项，并提示“最多选择 3 个筛选条件”。
- 后端搜索接口再次校验，超过返回 `400 INVALID_FILTERS`。
- “清空筛选”一次清空二级分类以外的全部可选条件；二级分类也可单独清空。

### 15.3 POI 新鲜度只能有一个负责人

探索/清单侧负责创建方案前的身份与坐标刷新；solver 不重复调用 POI 详情或地理编码接口。

清单条目保存：

```json
{
  "verificationState": "fresh | stale | needs_confirmation | invalid",
  "lastVerifiedAt": "2026-12-15T21:00:00+08:00",
  "verificationSource": "amap_text_search | user_confirmed | cache"
}
```

规则：

- 用户本次勾选并点击生成时，只对**本次选中的点**懒校验。
- 打开收藏弹窗、浏览收藏夹时不批量刷新全部 POI。
- `fresh` 的身份、坐标、adcode 可直接提交给 solver；solver 只做请求内城市、坐标、容量和时间规则校验，不再发起第二轮 POI 刷新。
- 超过身份新鲜期或关键字段缺失时，先刷新并要求用户确认差异，再创建方案。
- 营业时间不因为 `lastVerifiedAt` 较新就变成高可信；仍按完整周覆盖、用户显式输入等既有 hours 规则判定。
- 矩阵耗时、距离和缓存仍由 solver/matrix 层负责，不属于 POI 身份刷新。

### 15.4 临时收藏 ID 可回填为平台 ID

无 `providerPoiId` 的临时收藏在后续搜索或懒校验中命中同一平台 POI 时，不新建第二条收藏，而是升级原记录：

- 保留原 `favoriteId`、首次收藏时间、用户备注和分类。
- 回填 `provider`、`providerPoiId`、标准地址、adcode 和坐标。
- 自动合并采用保守阈值：名称归一化后高度相似，且坐标距离很近；初始距离阈值可设为约 100 米，并做成配置。
- 名称相似但距离较远、同名连锁或置信不足时不自动合并，返回“可能是同一地点”让用户选择。
- 已有关联清单条目同步指向回填后的收藏，不产生重复 basket item。

### 15.5 前端不复制 solver 装箱算法

前端只做不会随时间算法漂移的硬计数提示：

- 全程最多 18 个点；
- 单日表单行数/已指定到该日的点最多 6 个；
- 住宿不计入游览点数量；
- 重复合并、first-fit、停留时长、交通耗时和当日装箱是否通过，均不做前端预测。

提示文案固定为：

```text
数量限制可先检查；能否在每日 09:00–20:00 内走完，以生成结果为准。
```

最终容量和装箱错误以 solver 的 `422 DAY_CAPACITY_EXCEEDED` 为准。

### 15.6 清单并发控制与接口收敛

不提供无版本保护的整表 `PUT /api/route-basket`，避免两个标签页互相覆盖。

第一版只保留条目级操作：

```text
POST   /api/route-basket/items
PATCH  /api/route-basket/items/<itemId>
DELETE /api/route-basket/items/<itemId>
```

清单聚合响应带 `version` 或 `ETag`。如后续确需批量排序/批量加入，使用带版本号的批量接口：

```text
POST /api/route-basket/batch
If-Match: "<basketVersion>"
```

版本冲突返回 `409 BASKET_VERSION_CONFLICT`，由前端重新拉取后合并或提示用户覆盖。M1 本地清单也按条目更新，避免整表覆盖其他标签页写入。

### 15.7 M1 本地收藏到 M2 服务端收藏的迁移

M2 首次连接服务端并取得匿名 `device_id` 后，执行一次性迁移：

1. 读取 `xwy_favorites_v1` 和本地清单。
2. 为每条本地记录生成幂等 `clientMutationId`。
3. 调用批量迁移接口，例如 `POST /api/favorites/migrate`。
4. 服务端按平台 ID、临时 ID 合并规则和 `clientMutationId` 幂等写入。
5. 全部成功后把本地键标记为 `migratedAt` 并备份，再清理原数据；任一条失败则保留本地数据并允许重试。
6. 迁移不覆盖服务端更新时间更晚的同 ID 记录，冲突记录返回让用户选择。

不能只在 M2 生成新 device 后直接切到空服务端列表。

### 15.8 卡片必须区分“数据源事实”和“用户偏好”

卡片标签分两种视觉样式：

- **事实标签**：实心或高对比样式，仅用于接口真实返回或用户明确填写的字段，例如价格文本、评分、地址、用户确认营业时间。
- **偏好标签**：描边/低对比样式，并带提示“搜索偏好，非平台已确认”，例如亲子、情侣、宠物友好、可预约偏好。

`preferenceOnly` 字段不能渲染成与 `verified` 相同的实心认证标签。

### 15.9 收藏操作只保留爱心

爱心按钮是唯一明确的收藏/取消收藏操作，支持键盘聚焦、回车/空格触发和 `aria-pressed`。

不把双击卡片作为收藏操作，避免与卡片详情、地图拖拽、触屏缩放和文本选择冲突。收藏成功可以有轻动效和“查看收藏夹”入口。此条是对早期“双击收藏”设想的明确替换。

### 15.10 用户手填营业时间的空 weekdays 语义

仅当营业时间满足以下条件时，`weekdays: []` 表示周一到周日每天适用：

```json
{
  "confidence": "user",
  "weekCoverageComplete": true,
  "source": "manual_input"
}
```

非用户显式确认、周覆盖不完整或第三方解析结果中的空 `weekdays` 不能解释为“每天营业”，仍按 unknown 处理。用户输入仍必须是同一日期内 `open < close` 的合法时间段；跨午夜按现有规则拒绝或降为 unknown。

### 15.11 距离矩阵表和地图是两个视图

“看见各 POI 之间的距离/耗时”由**矩阵表视图**承担，不由地图承担。

每个日期提供一张有向 N×N 表：

- 行是起点，列是终点；
- 单元格展示步行/驾车距离与耗时；
- 标记 `adopted`、候选、失败、stale、估算等状态；
- 数据直接来自 solver 每日 matrix cells；
- 最终采用的相邻段高亮，其他格可查询但不代表都进入时间轴。

3D 地图只画最终采用路线和必要异常段。第一版 solver 没有真实道路 polyline 时，只画虚线直线示意，并明确标注“路线示意，非真实导航轨迹”；真实轨迹后续调用步行/驾车路径规划接口获取。

因此 M3 验收包含两个并列产物：

```text
每日距离/耗时矩阵表
每日采用路线地图示意
```

### 15.12 住宿终点锚点需要独立时间语义

M4 不能直接把住宿作为普通 POI 加入现有“到达—停留—离开”递推，也不能简单放宽所有站点的 20:00 上限。

若引入住宿，应建模为当日终态：

- `dayEndAnchor` / `lodging`；
- 只计算最后一个游览点到住宿的交通段；
- 不产生游览停留时长和后续离开时刻；
- 住宿到达时间可晚于 20:00，不触发 `STATION_OVERTIME`；
- 不把跨天住宿连线到第二天首个起点之外的游览安排；
- 每天仍从设定起点开始，除非后续版本另行支持住宿作为次日起点。

该模型属于 M4，不改变 M1–M3 的 v23 时间规则。

### 15.13 端口入口纪律

用户可见导航、README 演示地址和页面跳转只暴露 5050 同源入口：

```text
/
/explore/
/solver/
```

5051 仅用于后端开发隔离和自动化调试，不在原站页面放置可点击的 5051 链接，避免用户在不同 origin 间切换后误以为收藏丢失。

### 15.14 补充测试清单

在第 12 节基础上额外覆盖：

- 多 `query_intent` 条件叠加零结果时的放宽顺序和 `relaxedFilters`；
- 可选筛选超过 3 个时前后端拦截；
- 打开收藏弹窗不触发批量 POI 刷新；
- 仅本次勾选项触发懒校验和超龄重验；
- 临时收藏 ID 回填真实平台 ID，且不产生重复收藏/清单条目；
- 前端不存在 second-fit/装箱算法副本，硬计数之外不预测可行性；
- basket 并发版本冲突和条目级更新；
- localStorage 到服务端收藏的一次性幂等迁移；
- 事实标签与偏好标签的样式/文案区分；
- 用户手填空 `weekdays` 为每天，第三方空覆盖仍为 unknown；
- 矩阵表渲染全部查询格，地图只渲染采用段；
- 住宿终态锚点不参与 20:00 游览离开判定（M4 模型测试可在 M4 落地时补齐）。

## 16. 第三轮评审补全：标签能力、清单默认值与交互边界

### 16.1 标签数据支持等级总表

`verified` 表示当前接入的数据源有稳定、可解析、可测试的字段；`conditional` 不是第四种持久等级，而是目录层为 `query_intent`、运行时解析到真实字段后可升级为本次响应中的事实值；`query_intent` 表示只能影响搜索词/召回；`user_only` 表示只作为用户偏好、收藏标记或排序信号。

所有 `query_intent` 条件都遵守 §15.1：不与主分类关键词硬拼成必然为空的长查询，不承诺 POI 已满足。

#### 景点

| 用户看到的标签 | 初始支持等级 | 实际处理方式 |
|---|---|---|
| 免费/收费 | `query_intent`；若后续接入费用字段可升为 `verified` | 第一版只作为搜索意图和偏好标记；不根据名称臆断收费状态。 |
| 亲子 | `query_intent`，部分可由“亲子乐园/动物园”等分类映射 | 优先映射二级分类或 POI type，其余用于排序加权，不显示成平台认证亲子设施。 |
| 情侣 | `user_only` | 仅作为偏好、排序和收藏标记；不作为高德硬过滤词。 |
| 室内/室外 | `query_intent` + 分类派生启发式 | 博物馆、室内乐园、公园等可按分类加权；没有真实场所属性字段时不标为已验证。 |
| 需预约 | `query_intent` / `user_only` | 可作为弱搜索词和用户偏好；没有预约字段时不显示“支持预约/必须预约”。 |

#### 美食

| 用户看到的标签 | 初始支持等级 | 实际处理方式 |
|---|---|---|
| 人均低/中/高 | 目录层 `query_intent`；响应解析到 `biz_ext.cost` 等数值时为本次 `verified` | 有数值才按城市阈值分档；无数值时只作为搜索偏好，不编造人均。 |
| 辣/清淡 | `query_intent` + `user_only` | 可映射菜系/关键词并做排序；不能据此断言每家店实际口味。 |
| 本地特色 | `query_intent` | 优先映射本地菜、民族菜、小吃等分类和本地关键词。 |
| 堂食/外带 | `user_only`；若未来接入服务字段再升级 | 第一版只保存用户偏好，不显示平台服务能力。 |
| 需排队/可预约 | `query_intent` / `user_only` | 不根据 POI 名称判断排队或预约状态；仅作搜索意图和偏好标记。 |

#### 住宿

| 用户看到的标签 | 初始支持等级 | 实际处理方式 |
|---|---|---|
| 价格低/中/高 | 目录层 `query_intent`；住宿数据源返回价格时为本次 `verified` | 高德普通 POI 不保证实时房价；未接酒店报价源时不展示实时价格事实。 |
| 景区/市区/交通方便 | `query_intent` + 可计算派生指标 | 景区/市区可结合分类、adcode、坐标和参考点距离估算；“交通方便”需明确距离/站点口径，否则只作偏好。 |
| 亲子/情侣/商务 | `query_intent` / `user_only` | 可映射酒店类型关键词，但不作为已验证服务标签。 |
| 停车/泳池/宠物 | `query_intent` / `user_only` | 高德普通 POI 无稳定设施字段时仅作偏好，不显示“有停车场/可带宠物”。 |
| 可退改 | `user_only`；接入带取消政策的酒店预订源后才可升级 | 第一版不能根据酒店名称或电话信息承诺可退改。 |

价格分档阈值按城市或数据源配置，不写死成全国统一数值；缺少价格时不做价格硬过滤。

### 16.2 清单条目的默认停留时长和来源

景点/美食首次加入本次清单时写入 solver 默认值，并记录来源：

```json
{
  "stayMin": 120,
  "stayMinSource": "default",
  "mustGo": false,
  "dayIndex": null,
  "hoursInput": null
}
```

默认值：

- `sight`：120 分钟；
- `food`：90 分钟；
- `other`：40 分钟；
- 住宿不生成可规划游览条目。

用户手动修改后，`stayMinSource` 改为 `user`。solver 结果页首屏若存在 `stayMinSource="default"` 的点，显示提示条：

```text
有 N 个地点使用默认停留时间（景点 120 分钟、美食 90 分钟），可在下方逐项修改后重算。
```

提示条提供“逐项调整”定位入口；不把默认时长解释为平台推荐的真实游览时长。

### 16.3 日期选择限制

发现和清单阶段不要求日期；进入 solver 表单后：

- 日期选择器最早可选今天。
- 若当前为 Asia/Shanghai 时间且已过 09:00，选中今天时前端提示“今天已过 09:00，请选择明天”，并禁用生成按钮。
- 服务端 `START_TIME_PASSED` 仍是最终权威校验，前端限制只用于提前提示。
- 跨日、时区和 `acceptedAt` 继续使用 solver 现有时间表示，不另造日期口径。

### 16.4 数量硬限制的前端行为

前端只做不会复刻装箱算法的计数限制：

- 未指定日期的点不预测会被分到哪一天。
- 全程有效游览点达到 18 个时，禁止继续加入并提示“全程最多 18 个点”。
- 已明确指定到某一天的点达到 6 个时，禁止继续把新点指定到该天。
- 自动分天的点不提前判定单日是否超限，提示“能否在当天时间窗内走完以 solver 结果为准”。
- 重复合并、first-fit、交通耗时、停留时长和容量诊断均由 solver 返回。

### 16.5 收藏夹展示与存储

收藏夹 UI 第一版只提供“景点 / 美食 / 住宿”三个分组，不提供二级分类筛选；但后端和本地存储必须保留完整 `classification`：

```json
{
  "primaryKey": "...",
  "secondaryKey": "...",
  "facets": {},
  "preferences": []
}
```

加入清单时的 `kind` 来自收藏顶层 `category` 到 solver 类型的映射：

```text
sight → sight
food  → food
hotel → 不加入游览清单
```

### 16.6 住宿 marker 的显示边界

- M1–M3：住宿只在 `/explore/` 的收藏夹地图或发现页地图中显示为住宿 marker。
- solver 每日路线地图不自动绘制未被选为当日终点的收藏住宿。
- M4 引入 `dayEndAnchor` 后，才在对应日期路线末端绘制用户选定的住宿，并使用独立终点样式。
- 不把所有收藏住宿和 solver 采用路线混在同一张时间轴地图里。

### 16.7 矩阵表状态展示

每日矩阵表直接使用 solver 返回的 cells：

- 最终排列采用的相邻有向格：`adopted` 高亮。
- 普通查询候选格：`candidate`。
- 请求失败或无结果：`failed/no_result` 灰显。
- 超过缓存 TTL 但仍被采用：`stale` 并标“旧缓存”。
- 使用乐观速度或直线估算的容量诊断数据：标“估算”。
- 步行和驾车在同一格内分两行展示，不把矩阵所有格画成地图连线。

### 16.8 零结果放宽的可见反馈

搜索接口在自动放宽时返回：

```json
{
  "items": [],
  "relaxedFilters": {
    "removedPreferences": ["family", "reservation"],
    "removedSecondary": null,
    "reason": "NO_RESULT_AFTER_SOFT_FILTERS"
  }
}
```

结果区顶部显示：

```text
未找到完全匹配结果，已优先移除弱偏好：亲子、需预约。
```

若移除二级分类后仍为空，再提示清空城市/主分类条件或更换城市，不得表述为“该城市没有相关地点”。

### 16.9 原站入口

首页和导航保留两个明确入口：

1. **跨城灵感行程（旧版）**：进入现有 `#planner` Dify 表单，负责跨城交通、酒店、车次和大行程文案。
2. **本地逐日精排（新版）**：进入 `/explore/` 发现收藏流程或 `/solver/` 直接规划。

不在第一版删除旧 Dify 入口，也不把两个模式的状态和缓存混用。

### 16.10 M1/M2 必带验收项

M1 本地同源版本至少验收：

- 只通过爱心收藏，不响应双击收藏。
- 可选筛选达到 3 个后其余 chip 禁用。
- 弱筛选不拼成长关键词，零结果时有放宽提示。
- 收藏夹只分三类，但存储保留分类字段。
- 景点/美食加入清单时有默认停留来源和结果页调整提示。
- 超过 18 个或指定日超过 6 个时前端禁止继续添加。
- 过 09:00 后不能在前端提交当日方案。
- 住宿不能加入游览清单或 solver 路线地图。
- 矩阵表与路线地图作为两个视图验收。

M2 服务端收藏版本额外验收：

- 打开收藏弹窗不批量刷新全部 POI。
- 仅本次勾选项触发懒校验和超龄刷新。
- 临时收藏 ID 回填真实平台 ID，不产生重复收藏和重复清单条目。
- 本地收藏通过 `clientMutationId` 幂等迁移到 `device_id`。
- 清单条目级更新带版本/ETag，并发冲突返回 `409`。
- 事实标签与偏好标签使用不同视觉样式和提示文案。

## 17. 第四轮评审阻塞项定稿（v1.3）

本节是开工前的唯一集成口径；与早期“5051 独立服务、不改原站入口、policyVersion=7”等历史表述冲突时，以本节和当前代码为准。

### 17.1 最终运行架构

最终产品架构为**同一个 5050 Flask 应用、同一个 origin、模块化 Blueprint**：

```text
/                 原旅行站
/planner          跳转到 /solver/
/solver/          solver 页面与 API
/explore/         后续发现/收藏页面
/api/explore/*    分类、搜索、收藏、清单 API
```

`plan_app.py` 的 5051 仅保留为 solver 独立开发/测试入口，不是用户入口，也不承诺与 5050 共享浏览器存储。早期“完全不修改 `app.py`”的只读边界被用户明确要求的“并回原网站”取代；但不提交、不推送 Git，不删除旧 Dify 路由。

### 17.2 Solver 版本以代码为准

当前代码和测试均为：

```text
规格：v23
POLICY_VERSION = 8
```

矩阵缓存键、快照写入、回放版本校验和地图 DTO 均使用 `policyVersion=8`。历史文档中的 v22 / `policyVersion=7` 不再作为当前实现依据。回放时版本不一致返回 `409 POLICY_VERSION_MISMATCH`。

### 17.3 Revise 是复制旧请求并生成新 plan，不改写旧 plan

现有 `POST /solver/plan/<planId>/revise` 已采用 copy-on-write：

1. 通过 `X-Plan-Owner` 校验旧方案 owner。
2. 读取旧 plan 的原始 request、累积 patch 和 `acceptedAt`。
3. 校验本轮 patch；非法输入返回 `400`，容量错误返回 `422`，队列满返回 `429`。
4. 合并 patch：
   - `legOverrides` 按 `(fromId,toId)` 覆盖；
   - `stayOverrides` 按 `poiId` 覆盖；
   - `removedPoiIds` 多轮累积；
   - `segmentOverride`、`forceOpenTodayOverride`、`supplyHoursOverride` 为单值替换/保留；
   - `supplyHistory` 追加提交时间和原始状态。
5. 保留原 `acceptedAt`，调用 `create_plan()` 生成**新的 planId**，owner token 不变。
6. 旧 plan 状态、快照和结果目录保持不变。

成功响应与创建方案一致：

```json
{ "planId": "plan_new...", "ownerToken": "<same-token>", "status": "queued" }
```

`mustGoShrinkDay` 和 `refreshFailedDay` 是动作型参数：服务端分别生成缩短 override 或指定日期失败矩阵强刷参数，不属于前端直接拼接的普通 patch。

### 17.4 收藏可跨城，路线清单按单规划城市提交

- 收藏夹允许保存不同城市的 POI，不强制所有收藏属于同一城市。
- 路线清单是“当前规划城市的候选集合”；加入清单时记录 `planningCity/adcode`。
- 同一清单可暂存跨城收藏，但创建 solver plan 前必须按城市分组：
  - 用户选择一个目标规划城市；
  - 非该城市的条目不能提交，标记为 `out_of_city`；
  - 可选择移除、切换到该 POI 所在城市分别规划，或保留在收藏夹。
- 一个 solver plan 只提交同一行政市的有效点；跨城判断沿用 adcode 前缀和无法确认时不误杀的现有规则。

### 17.5 POI 新鲜度 TTL、差异阈值和失败策略

身份类数据与营业时间分开管理。

| 数据 | 有效期/策略 | 过期或失败处理 |
|---|---|---|
| 平台 POI ID、名称、地址、adcode | 24 小时内可直接采用 | 超过 24h 标记 `stale`，生成前懒刷新。 |
| 坐标 | 24 小时内可直接采用 | 刷新坐标偏移超过约 100 米、adcode 改变或名称明显不匹配时进入 `needs_confirmation`。 |
| 营业时间 | 不因为刷新成功而变成高可信 | 仍按完整周覆盖、跨午夜、第三方参考时段和用户显式输入规则判定。 |
| 价格、评分、照片 | 仅展示缓存，不参与规划 | 刷新失败不阻塞路线生成。 |

刷新接口失败时：

- 24h 内已验证数据可在用户本次显式确认后继续使用；
- 超过 24h 或关键字段冲突时不能静默标为 `fresh`，必须进入 `needs_confirmation`；
- 无坐标、adcode 城市冲突未确认或 POI 明确失效时标记 `invalid`，禁止提交；
- 提供“重试刷新”“使用已保存坐标继续”“重新搜索选择”三个动作；是否允许继续由用户确认并记录来源。

打开收藏列表和收藏弹窗不触发批量刷新；只在用户勾选后点击“校验/生成”时处理本次选中项。

### 17.6 统一标签 Schema

后端 catalog 和搜索结果统一使用机器可渲染结构，前端不根据字段名猜测样式：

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

字段固定为：

- `support`：目录能力等级 `verified | query_intent | user_only`。
- `runtimeStatus`：本次结果状态 `verified | derived | preference | unverified | stale | unavailable`。
- `queryBehavior`：`hard_filter | soft_query | rank_only | display_only`。
- `source`：`amap_biz_ext | amap_type | catalog | user_input | heuristic`。

“目录层是 query_intent，但本次解析到真实价格”的情况表示为 `support=query_intent`、`runtimeStatus=verified`、`source=amap_biz_ext`，不新增第四种 support 枚举。

### 17.7 搜索放宽在服务端单次请求内完成

一次用户搜索只返回最终页结果和 `relaxedFilters`，前端不依次展示多轮中间结果。

服务端放宽顺序固定为：

1. 主分类/二级分类核心词 + 高区分度主意图；
2. 移除弱偏好词（预约、宠物、情侣、拍照等）；
3. 移除二级分类，仅保留城市和一级分类；
4. 仍为空则返回空列表和清空筛选建议。

单次搜索请求内部最多执行 3 次上游检索，并复用搜索缓存；搜索接口单独限流。`relaxedFilters` 必须列出实际移除的条件和原因。

### 17.8 容量失败回填清单

前端不预测 first-fit 和装箱结果。solver 返回 `422 DAY_CAPACITY_EXCEEDED` 时：

- 保留清单和用户已填参数；
- 根据 `unplacedPoiIds` 把对应条目标记为 `capacity_rejected`；
- 展示后端 `diagnostics` 和 `actions`；
- 提供删除点、增加天数、指定日期、启用打车、更换本地起点等现有动作；
- 不自动删除收藏，也不把未分配点静默丢弃。

### 17.9 ID 回填和历史快照边界

临时收藏升级为平台 POI ID 时：

- 保留原 `favoriteId`、创建时间、备注和分类；
- 建立 `oldClientId/providerPoiId → favoriteId` 映射；
- 同步更新当前未生成方案的 basket 引用；
- 已创建的 solver plan、request、snapshot 和结果目录保持不变，不做回写。

### 17.10 本地收藏和清单迁移

M2 首次建立服务端身份时，先迁移收藏，再迁移清单：

1. 每条本地收藏生成稳定 `clientMutationId`，调用 `/api/favorites/migrate`。
2. 服务端返回 `clientFavoriteId → serverFavoriteId` 映射。
3. 清单条目替换为服务端 `favoriteId` 后调用 `/api/route-basket/migrate`。
4. 清单迁移同样使用 `clientMutationId` 幂等。
5. 全部成功后备份并清理本地键；任一步失败则保留本地数据，重试不产生重复收藏或重复清单项。

### 17.11 匿名身份与 CSRF

M1 无服务端身份，使用同源 localStorage。

M2 采用：

- HttpOnly、`SameSite=Lax`、30 天有效的设备会话 Cookie；
- 写接口要求双提交 CSRF token 或等价的同源校验头；
- 服务端只保存设备 ID 和收藏数据，不把设备 Cookie 当作 solver owner token；
- solver plan 仍使用 `X-Plan-Owner`，owner token 保存在 localStorage；
- Cookie 过期或丢失时提供设备恢复码；未保存恢复码时，旧匿名服务端收藏不能自动恢复，只能重新从本地迁移备份或重新收藏。

不采用“localStorage 设备 token + Cookie”可互换方案；M2 开工时必须二选一并补安全测试。

### 17.12 清单并发

不提供无版本的整表 `PUT /api/route-basket`。使用条目级 POST/PATCH/DELETE；批量排序或迁移接口必须携带 `version/ETag`。版本冲突返回 `409 BASKET_VERSION_CONFLICT`，客户端重新拉取后合并或让用户选择覆盖。

### 17.13 地图 DTO 与 owner

`GET /solver/plan/<planId>/map-payload` 从已落盘 `PlanResult` 派生版本化 DTO，并要求 `X-Plan-Owner`。M3 开工前必须用一个真实/黄金快照锁定字段映射：

- 每日点和日期来自 `days[]`；
- `adoptedLegs` 来自最终选中排列相邻段及其 timeline/matrix 状态；
- 失败段来自 matrix/leg 错误；
- unknown 段来自 `unknowns` 或无法计算到达时刻的相邻段；
- `hypotheticalAfterViolation` 等诊断假设必须带 `diagnosticOnly=true`，不能画成已确认道路或时刻；
- 不跨天连线；
- 住宿 marker 在 M4 前只属于 `/explore/` 收藏地图，不进入 solver 路线地图。

地图页从当前浏览器 owner token 存储读取 token；token 缺失或 403 时显示“无权查看该方案地图”，不泄露路线点。地图瓦片、地理编码和路径请求会把相关坐标发送给高德，页面隐私说明需明确这一点。

### 17.14 首版范围收缩和效果度量

M1 不一次铺开全部七大类、住宿、酒店实时价、旧 Dify 重构和地图组件抽象。先做小闭环：

- 城市与起点仍在生成前确认；
- 景点仅开放：自然风光、历史人文、城市休闲；
- 美食仅开放：地方菜、小吃快餐、火锅烧烤、甜品饮品；
- 住宿只保留“暂不参与精排”的收藏占位或直接延后；
- 收藏、本次清单、默认停留、提交 solver、查看现有结果可用。

其余分类保留 catalog 配置但标记 `experimental`，等真实查询相关性验证后开放。

记录最小产品指标：

- 每个 POI 从搜索到确认的步数；
- 首屏结果无效率、零结果放宽率；
- 收藏率、收藏加入清单率；
- 清单生成成功率和主要 4xx/422 原因；
- 生成后修改率和容量失败率。

若分类筛选没有改善这些指标，应减少分类和弱标签，而不是继续增加选项。
