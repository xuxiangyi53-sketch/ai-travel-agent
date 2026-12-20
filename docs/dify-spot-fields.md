# Dify 卡片评分、费用预约与筛选字段契约

前端和 Flask 归一化层已经兼容以下字段。Dify 工作流需要在 `cards_json` 的 `sights.items[]`、`foods.items[]`、`hotels.items[]` 中按同一结构输出；不确定的信息使用 `unknown`，不要把空值当成“免费”或“无需预约”。

## 1. 四类评分（三类卡片都输出）

每个 item 增加 `scoreDetails`，四项均为 `0–100` 整数或一位小数：

```json
{
  "scoreDetails": {
    "reputation": 88,
    "fit": 82,
    "value": 76,
    "completeness": 91
  }
}
```

| 子分 | 含义 | 打分依据 |
|---|---|---|
| `reputation` 口碑 | 游客评价、评分、评论质量、品牌/历史口碑 | 高德/美团评分、评论量、差评风险；无可靠评价时给 60–70，不要伪装成高分 |
| `fit` 适配度 | 与本次城市、日期、同行人、偏好、行程节奏的匹配程度 | 是否顺路、是否符合亲子/情侣/美食/休闲等需求、停留时长是否合理 |
| `value` 费用 | 价格与体验匹配度，不是单纯“越便宜越高” | 门票/人均/房价、同类价格、是否有隐形消费、性价比 |
| `completeness` 信息完整度 | 地址、坐标、图片、营业时间、费用、预约/设施等字段是否完整 | 字段越完整越高；关键信息缺失应明显扣分 |

后端汇总权重固定为：

```text
recommendScore =
  reputation * 0.35
  + fit * 0.30
  + value * 0.20
  + completeness * 0.15
```

后端会把汇总结果写入 `recommendScore` 和 `scoreInfo`。如果 Dify 只返回部分子分，缺失项由本地规则临时补齐，并在详情页标注“混合评分”；四项齐全时标注为 Dify 评分。

## 2. 景点费用、预约和开放时间

```json
{
  "name": "示例景点",
  "openTime": "09:00-18:00，最晚进入17:00",
  "ticketType": "paid",
  "ticketPrice": 40,
  "ticketNote": "成人票40元；学生/老人优惠以景区公告为准",
  "reservationRequired": "yes",
  "reservationNote": "节假日建议提前在官方公众号实名预约",
  "ticketSourceUrl": "https://example.com/ticket-page",
  "reservationSourceUrl": "https://example.com/official-notice",
  "bookingCheckedAt": "2026-12-18T22:00:00+08:00",
  "taxonomy": {
    "primaryCode": "history",
    "secondaryCode": "museum_red",
    "facets": {
      "fee": "paid",
      "environment": "indoor"
    },
    "featureTags": ["family", "reservation_required"]
  }
}
```

枚举：

- `ticketType`：`free` / `paid` / `unknown`。
- `reservationRequired`：`yes` / `no` / `unknown`。
- `facets.fee`：`free` / `paid`。
- `facets.environment`：`indoor` / `outdoor`。
- `featureTags`：最多 5 个，只放 `family`、`couple`、`reservation_required`。

规则：

- 只有明确“免费”“0 元门票”或票价为 0 时才能输出 `free`。
- 只有明确收费金额、收费门票或购票提示时才能输出 `paid`。
- 查不到门票时输出 `unknown`，不要输出 `free`。
- 只有明确“需预约/提前预约/实名预约”时才把 `reservationRequired` 设为 `yes` 并加 `reservation_required`。
- “可预约”不等于“必须预约”；此时 `reservationRequired` 可为 `unknown`，预约说明写进 `reservationNote`。
- 非全天开放的景点必须保留完整 `openTime`；如果有“最晚入园/停止入场”，原样保留在同一字符串中，前端会重点高亮。
- 有可靠门票或预约来源时，分别填写 `ticketSourceUrl`、`reservationSourceUrl` 和 `bookingCheckedAt`；没有来源 URL 时不要编造链接。
- 前端详情页还会提供高德、携程门票、美团票务和网页核验入口；这些是用户主动核验入口，不代表平台已实时出票或锁价。

## 3. 美食筛选字段

```json
{
  "name": "示例餐厅",
  "cost": 68,
  "taxonomy": {
    "primaryCode": "local_cuisine",
    "secondaryCode": "local_dish",
    "facets": {
      "priceLevel": "mid",
      "taste": "spicy"
    },
    "featureTags": ["local_specialty", "dine_in", "reservable"]
  }
}
```

- `priceLevel`：`low`（人均 <40）、`mid`（40–99）、`high`（≥100）。
- `taste`：`spicy` / `light`；无法判断时留空，不要把所有烧烤都强制标辣。
- `featureTags` 可选：`local_specialty`、`dine_in`、`takeout`、`queue_expected`、`reservable`。
- 菜品名、招牌菜继续放在 `tags` 或 `highlights`，不要塞进 `featureTags`；`featureTags` 只放可筛选枚举。
- 排队、订座信息不确定时不要打标签，可写入 `tips`。

## 4. 住宿筛选字段

住宿是多维度筛选，不同组是 OR/多选关系，不要全部塞进 `featureTags`：

```json
{
  "name": "示例酒店",
  "price": 320,
  "taxonomy": {
    "primaryCode": "hotel",
    "secondaryCode": "mid_business",
    "facets": {
      "priceLevel": "mid",
      "locationFeature": ["downtown", "transport_convenient"],
      "crowd": ["business", "couple"],
      "facility": ["parking", "pool"],
      "feature": ["free_cancellation"]
    }
  }
}
```

- `priceLevel`：`low`（<200）、`mid`（200–449）、`high`（≥450）。
- `locationFeature`：`near_scenic`、`downtown`、`transport_convenient`。
- `crowd`：`family`、`couple`、`business`。
- `facility`：`parking`、`pool`、`pet_friendly`。
- `feature`：`free_cancellation`。
- 退改政策不确定时不要输出 `free_cancellation`，可把政策原文放入 `cancelPolicy` 或 `priceNote`。

## 5. 可直接粘到 Dify Prompt 的片段

```text
每个景点、美食、住宿 item 都必须输出 scoreDetails，包含 reputation、fit、value、completeness 四个 0-100 子分。评分必须结合真实评价、本次行程适配度、价格体验和字段完整度，不能所有项目都给同一分数；信息缺失要在 completeness 扣分。

景点必须输出 ticketType、ticketPrice、ticketNote、reservationRequired、reservationNote、openTime；有可靠网页来源时同时输出 ticketSourceUrl、reservationSourceUrl、bookingCheckedAt。门票或预约不确定时使用 unknown，不能把缺失信息推断为免费或无需预约，也不能编造来源链接。非全天开放时必须保留开放时间和最晚入园/停止入场说明。

美食必须输出人均 cost、priceLevel、taste 和可筛选 featureTags；住宿必须按 locationFeature、crowd、facility、feature 分组输出多选标签。招牌菜、设施描述、政策原文放在普通文本字段，不要混入枚举标签。

所有分类 code 必须使用给定 taxonomy-v1 枚举；无法判断时分类可为 null，facets 和标签只输出有依据的值。
```

## 6. Dify 迭代核验节点搭建步骤

仅修改最终 LLM 提示词不够稳，因为模型可能在没有搜索结果时猜测。推荐在景点清洗数组之后、`生成 cards_json` 之前增加“景点门票/预约核验”迭代链路。

### 6.1 节点顺序

```text
景点清洗结果 sights
  → 迭代节点（逐项处理 sight）
      → 联网搜索 / HTTP 搜索节点
      → 门票预约信息抽取 LLM（只输出 JSON）
  → 代码合并节点
  → 生成 cards_json
```

迭代输入必须是 `Array[Object]` 类型的 `sights`。如果上游是 JSON 字符串，先用参数提取器或代码节点解析成数组。

### 6.2 搜索 Query

每个景点使用当前迭代项和城市变量拼接：

```text
{{destination}} {{item.name}} 门票 价格 预约 官方公告
```

搜索结果只保留前 5 条，字段至少包含 `title`、`url`、`snippet`、`publishedAt`（如有）。

### 6.3 抽取 LLM 输出 Schema

```json
{
  "name": "景点名称",
  "amapId": "",
  "ticketType": "unknown",
  "ticketPrice": null,
  "ticketNote": "",
  "reservationRequired": "unknown",
  "reservationNote": "",
  "ticketSourceUrl": "",
  "reservationSourceUrl": "",
  "bookingCheckedAt": "",
  "evidence": []
}
```

抽取提示词：

```text
你只能根据搜索结果判断门票和预约政策，不能使用常识猜测。

1. 只有搜索结果明确写“免费”“0元门票”时，ticketType 才能是 free。
2. 只有明确票价、收费门票或购票页时，ticketType 才能是 paid，并填写 ticketPrice/ticketNote。
3. 查不到可靠信息时 ticketType 输出 unknown，不能因为多数城市公园免费就推断免费。
4. 只有明确写“需预约”“必须预约”“实名预约”时，reservationRequired 才是 yes。
5. “可预约”不等于“必须预约”，这种情况输出 unknown，并把说明放入 reservationNote。
6. ticketSourceUrl 和 reservationSourceUrl 必须来自搜索结果真实链接；没有就留空，禁止编造。
7. evidence 中保留支持结论的原文短句和来源标题。
8. 只输出 JSON，不要输出 Markdown 代码块或解释。
```

### 6.4 合并代码节点

输入变量：

- `sights`：原始景点数组，`Array[Object]`；
- `bookingResults`：迭代节点输出数组，`Array[Object]`。

```python
def main(sights: list, bookingResults: list) -> dict:
    def key_of(item):
        return str(item.get("amapId") or item.get("id") or item.get("name") or "").strip()

    booking_map = {}
    for result in bookingResults or []:
        if isinstance(result, dict) and key_of(result):
            booking_map[key_of(result)] = result

    fields = [
        "ticketType", "ticketPrice", "ticketNote",
        "reservationRequired", "reservationNote",
        "ticketSourceUrl", "reservationSourceUrl",
        "bookingCheckedAt"
    ]

    for sight in sights or []:
        if not isinstance(sight, dict):
            continue

        extra = booking_map.get(key_of(sight), {})
        for field in fields:
            value = extra.get(field)
            if value not in (None, "", []):
                sight[field] = value

        taxonomy = sight.setdefault("taxonomy", {})
        facets = taxonomy.setdefault("facets", {})
        tags = taxonomy.setdefault("featureTags", [])

        if sight.get("ticketType") in ("free", "paid"):
            facets["fee"] = sight["ticketType"]

        if sight.get("reservationRequired") == "yes" and "reservation_required" not in tags:
            tags.append("reservation_required")

    return {"sights": sights}
```

代码节点输出声明为 `sights: Array[Object]`，再连接原有 `生成 cards_json`。

### 6.5 防止 cards_json 丢字段

如果 `生成 cards_json` 是手动构造字典，必须把以下字段加入每个景点的输出对象；否则前置节点查到的数据会在最终卡片协议中被删除：

```text
ticketType
ticketPrice
ticketNote
reservationRequired
reservationNote
ticketSourceUrl
reservationSourceUrl
bookingCheckedAt
taxonomy.facets.fee
taxonomy.featureTags
```

发布后必须重新运行旅行工作流。旧缓存不会自动获得 Dify 实时核验结果；仅点击“查火车/机票”也不会重跑 Dify。

## 7. 验证

1. 生成一次昆明→重庆或其他城市结果；
2. 检查景点详情是否出现“免费/收费/费用待确认”“需预约/可预约/预约政策待确认”和开放时间高亮；
3. 检查详情页“推荐分构成”是否显示四项子分和权重；
4. 分别点击美食、住宿筛选标签，确认有真实结构化字段的卡片能被筛出；
5. 旧缓存不重新生成也会由后端归一化补出本地估算分和未知态，但 Dify 四项评分需要重新生成后才会出现。
