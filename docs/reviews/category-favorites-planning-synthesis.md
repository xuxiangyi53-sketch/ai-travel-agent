# 分类、收藏、二次规划改造：三 AI 评审汇总与建议定稿口径

> 时间：2026-12-15
> 评审对象：`category-favorites-planning-review-brief.md`
> 原始回复：千问、DeepSeek、ChatGPT 第一轮评审记录。
> 说明：千问会话中同时带有旧版 M1 PRD 附件，因此它额外指出“旧独立 `/explore` PRD 与新 `/travel` 主方向冲突”。该提醒成立；DeepSeek、ChatGPT 主要评审新背景包。

---

## 1. 三方一致结论

三方都认为新主链路成立：

```text
Dify 生成景点 / 美食 / 住宿
  → 受控分类筛选
  → 详情弹层收藏
  → 收藏夹二次筛选
  → 勾选本次规划地点
  → solver 生成 Day1/Day2
  → 时间轴、右侧地点栏、3D 地图
```

但**不建议立刻让 Codex 同时改 Dify、前端、solver 和 3D 地图**。共同前置条件是先冻结数据契约，否则最容易出现：

- Dify 分类自由文本和前端枚举对不上；
- 收藏、清单、solver 三处地点 ID 不一致；
- 酒店被当成“停留 120 分钟的景点”；
- 收藏夹全选后把几百个收藏全部送入 solver；
- Dify 旧行程和 solver 新时间轴两套结果互相冲突；
- 3D 地图重复初始化或残留旧标记。

---

## 2. 必须先定的 5 个 P0

### P0-1：分类必须带 `domain`，避免跨类重名

“夜市”“古村民宿”“温泉”等名称会同时出现在两个分类体系中。只存 `primaryCategory/secondaryCategory` 会导致景点、美食、住宿筛选串类。

每个卡片必须有：

```json
{
  "domain": "sight | food | hotel",
  "primaryCategory": "一级分类",
  "secondaryCategory": "二级分类或 null"
}
```

前端继续复用现有景点 / 美食 / 住宿 Tab，不额外造一层“跨域总分类”。

### P0-2：不能只用扁平 `tags`，互斥属性要结构化

用户看到的仍是“标签按钮”，但存储层不建议把所有内容都放进自由字符串数组。否则 Dify 可能同时输出“人均低”和“人均高”，前端只能靠 prompt 祈祷它不犯错。

建议拆成：

- `primaryCategory`：一级分类；
- `secondaryCategory`：二级分类；
- `facets`：同组互斥的单值属性，如价格、口味、服务方式、室内外；
- `featureTags`：可多选的非互斥特色，如亲子、情侣、本地特色、停车。

示例：

```json
{
  "domain": "food",
  "primaryCategory": "地方菜",
  "secondaryCategory": "本地菜",
  "facets": {
    "priceLevel": "low",
    "taste": "local",
    "serviceMode": "dine_in"
  },
  "featureTags": ["local_specialty"]
}
```

UI 仍可把 `facets + featureTags` 统一渲染成标签 chips；用户不需要理解底层拆分。筛选规则保持：

- 一级、二级分类可多选；
- 普通标签最多选 3 个；
- 同一互斥组内只能选一个；
- 不选标签也能浏览全部结果。

### P0-3：统一地点身份，不能用数组下标

建议使用带域的稳定键：

```text
poiKey = domain:provider:providerPoiId
```

无平台 ID 时：

```text
poiKey = domain:fp:sha1(标准化名称 + 坐标5位小数 + 地址摘要)
```

手动地点：

```text
poiKey = domain:manual:uuid
```

收藏、本次选择、草稿、solver 请求和结果回接都使用 `poiKey`。数组下标只能用于渲染，不能作为跨刷新、跨接口的身份。

ChatGPT 还建议区分 `itemId`（本次 Dify 卡片记录）和 `poiId`（物理地点）。第一版可以先只落地 `poiKey`；如果未来要支持“同一物理地点同时是景点、餐厅、酒店”，再补独立 `physicalPoiId`。

### P0-4：收藏和“本次规划选择”必须拆成两个状态

- `favorite`：长期收藏池，可跨行程保存；
- `selectedForTrip` / 现有 basket：本次明确加入规划的地点，带日期、必去、停留、用餐备注等行程字段。

收藏夹二次筛选后的“全选”只选中当前筛选结果，并且需要用户明确点击“加入本次规划”。不能因为用户收藏了 30 个地点，就自动把 30 个全部送入 solver。

建议本地键升级为：

```text
xwy_favorites_v2
xwy_trip_selection_v2
```

旧 `xwy_explore_favorites_v1`、`xwy_route_basket_v1` 可做一次性迁移。删除继续使用 tombstone，避免跨标签页把已删除数据合并回来。

### P0-5：酒店和餐厅不能按普通景点排程

三方都认为“酒店参与规划”不能只是给现有 `sight` 加一个 `kind=hotel`。

最小调度语义：

- `sight`：游玩节点，有停留时长和开放时间；
- `food`：用餐节点，有午餐 / 晚餐时间窗，不按普通景点处理；
- `hotel`：跨日住宿资源和每日起终点锚点，不按“游玩 120 分钟”处理。

默认规则建议：

- 只选 1 个酒店：默认同一酒店入住整个行程的 `travelDays - 1` 晚；
- 选多个酒店：必须指定每家酒店的入住 / 退房日期，否则返回 `hotel_dates_required`；
- 餐厅未指定餐段时，由 solver 在合理午 / 晚餐窗口中选择；同一餐段多家候选时，默认只排一家，其余标记为未采用，而不是全部塞进同一天；
- 退房后行李移动、换酒店通勤等复杂语义第一版不做。

这些 solver 实现可以放在 M2，但字段名和错误码应在 M0 冻结，避免 M2 重写排程器。

---

## 3. Dify 与后端改造口径

### 3.1 输出 `cards_json v3`，不新增独立分类 JSON

建议在现有 `sights/foods/hotels.items[]` 内直接增加：

```json
{
  "schemaVersion": "cards_v3",
  "taxonomyVersion": "2026-12-15",
  "sights": { "items": [] },
  "foods": { "items": [] },
  "hotels": { "items": [] }
}
```

不建议新增需要二次 join 的 `taxonomy_json`。分类是地点自身属性，放在 item 内最不容易出现卡片和分类不一致。

Flask 需要：

- 按 `schemaVersion` 兼容旧缓存；
- 校验 `domain`、一级 / 二级枚举、facets 枚举和互斥值；
- 非法枚举归入 `other/unknown` 或置空并标记 `needsReview`，不能导致整页白屏；
- 统一生成或补齐 `poiKey`；
- 增加 `candidate_to_solver_node()` 转换层，不把 Dify 原始 JSON 直接传给 solver。

### 3.2 Dify 分类节点按域拆分

建议在景点、美食、酒店各自查询和清洗后，分别接一个批量分类 LLM / 代码节点，而不是：

- 每个 POI 单独调用一次 LLM；
- 或最后用一个大 LLM 统一分类全部三类数据。

按域批量处理的好处是 prompt 短、枚举不容易串、单域分类失败不影响其他卡片展示。最终枚举校验和互斥处理放在代码节点与 Flask，不只依赖 LLM。

### 3.3 旧行程节点“停用但不物理删除”

Dify 中的“整合每日旅行草案”“行程输出”不应再作为最终排程来源，否则会和 solver 冲突。建议先断开主输出或加版本分支，保留节点用于回滚；`itinerary_json` 可标记 deprecated，Flask 新主流程不再消费它渲染每日行程。

天气、交通、路线摘要等节点不要仅凭截图删除，先确认是否仍被 `cards_json` 或其他变量引用。

---

## 4. `/travel` 页面与地图口径

- `/travel` 是唯一主入口和主工作区。
- `/explore` 不再作为用户必须跳转的新产品页；已有 `store.js`、草稿、图片、tombstone、solver bridge 应抽成无 DOM 依赖模块复用。
- `/solver` 求解核心和独立调试页保留，但正式体验应逐步内嵌回 `/travel`。
- 候选阶段只展示景点 / 美食 / 住宿卡片、筛选、详情和爱心；旧 AI 每日长文案、跨城交通大模块、原始 JSON 等旧行程 UI 隐藏或删除。
- 收藏夹和候选区复用同一套分类筛选组件，只切换数据源。
- 3D 地图不在候选阶段初始化；solver 返回 Day 结果后再初始化，使用单例并在换方案时清理旧 marker / route。
- 右侧栏顺序以 solver 最终时间轴为准。手动拖拽后不立即改结果，而是显示“顺序已修改，重新求解”。

---

## 5. 建议里程碑

### M0：契约冻结（先做）

产出：

1. 三套分类枚举和 facets 互斥组；
2. `poiKey` / 手动 POI / 旧 ID 迁移规则；
3. `cards_json v3` 示例和 JSON Schema；
4. `favorite` 与 `selectedForTrip` 状态结构；
5. `sight/food/hotel` solver 字段和酒店日期错误码；
6. 一份可并行开发的 mock JSON。

### M1：`/travel` 候选、分类、收藏、选择闭环

- Dify 分类输出或前端 mock 并行；
- 卡片筛选、详情爱心、收藏夹二筛；
- 收藏 → 本次规划选择 → 草稿；
- 可先复用现有 sight/food solver 跑单日闭环；
- 不接 3D 地图也可作为中间验收态。

### M2：餐饮、住宿和多日 solver

- 餐厅时间窗；
- 酒店入住 / 退房 / 每晚锚点；
- Day1/Day2 多日结果；
- solver 结果内嵌 `/travel`，减少跳页。

### M3：3D 地图和右侧栏收尾

- 地图懒加载和单例；
- Day 切换、marker、路线、两点导航；
- 右侧栏与时间轴一致；
- 手动调序后重算。

### M4：跨设备能力（后置）

- 账号级收藏表；
- 收藏 / 选择云端同步；
- `fp:*` 到平台真实 ID 的回填。

---

## 6. 建议直接采用的默认产品决策

如果没有额外修改，可按以下口径写入最终 PRD：

1. 多个酒店必须指定入住 / 退房日期；不允许 solver 猜住宿晚数。
2. 同一餐段选择多家餐厅时，solver 只安排一家，其余作为未采用候选并解释原因。
3. 第一版收藏使用浏览器本地存储 + JSON 导出 / 导入，不立即做账号系统。
4. `/explore`、`/solver` 保留代码和调试入口，但主导航与主流程回到 `/travel`。
5. Dify 继续作为候选内容主来源；高德实时搜索 / 手动添加作为补充来源，后续再合并 `poiKey`。
6. 单日默认停留偏长导致容量不足时，前端只做软时间预算提示，最终以 solver 冲突结果为准，不提前硬封死用户选择。

---

## 7. 下一步

先把以上结论整理成新的 `/travel` 分类收藏与多日规划 PRD v2.0，明确废弃旧“独立 `/explore` M1 PRD”的产品形态，再拆 Dify、Flask、前端、solver 任务。当前仍未提交或推送代码。
