# 千问第二轮评审（M1 PRD v1.2）

> 来源：浏览器千问既有对话；评审附件为 `PRD-m1-discovery-favorites-basket.md` v1.2。

## 总结论

还不能交给 Codex 分模块开发，剩 4 条 P0。4 条均为同一文档内字段/句子互相矛盾或依赖不存在字段，不是产品方向问题；每处只需少量修订。改完后可按 Task 1–6 下发。

## P0

1. **Chip 契约自相矛盾且使用枚举外值。**
   - `runtimeStatus` 枚举为 `verified | derived | preference | unverified | stale | unavailable`，但 v1.2 示例写了 `preference_only`。
   - catalog 示例字段与“8 字段 schema”不一致；`group/selected/disabled` 应定义为附加字段，不能替代基础字段。

2. **草稿覆盖判断缺少可比较版本标识。**
   - `draftVersion=1` 是 schema 版本，不是草稿实例版本；需要 `draftId`（或等价实例 ID）和更新时间，才能判断是否为新草稿并触发覆盖确认。

3. **`tempFingerprint` 与 `manual:` 前缀关系矛盾，且未定义何时固化。**
   - `tempFingerprint` 自身以 `fp_` 开头，`manual:` 只存在于 `dedupeKey`；`solverPoiId` 不应“去掉 `manual:` 前缀”。
   - 指纹若随坐标修正重算，会导致同一手动 POI 的收藏、清单和 solver ID 漂移。首次创建后应固化。

4. **允许缺失 adcode 提交与请求映射示例冲突。**
   - 需明确缺失 adcode 时是先地理编码补齐，还是允许 `adcode=null` 提交。
   - 代码复核：当前 solver `validate_request()` 只要求起点名称和经纬度；起点或 POI adcode 缺失时跳过 `POI_OUT_OF_CITY` 判定，因此 M1 可允许 `null`，但必须在请求映射中写清。

## P1（摘要）

- 补齐 M1 景点/美食实际 chip 目录、维度、单选/多选和查询行为。
- 放宽检索步骤需区分强过滤、弱偏好排序和真正移除的条件。
- 明确搜索缓存与独立限流。
- `dayIndex` 显式传 `null`。
- 拆分 `verificationState` 与 `verificationSource`，不要把 `user_confirmed` 写进状态枚举。
- 说明 M1 新增 `unknown` 状态与架构四态的映射关系。
- 平台 POI 自动合并规则不得覆盖“手动点与平台点只提示、不自动合并”。
- 城市名标准化规则需可实现。
- `locationStatus` 与 blocker code 建立映射。
- 草稿 `startDate` 仅作初值，最终以确认页日期为准，营业时间 weekday 按最终日期重算。
- 分页 `pageSize` 默认 20、上限 50。
- 跨标签页存储采用条目级 last-write-wins，收藏按 `dedupeKey` 并集合并。
- 搜索层 `adcode_missing` 警告与清单条目警告作用域不同。

## 明确保留

- solver 不校验 `amap_/tmp_` 前缀，只要求 M1 侧 ID 非空且请求内唯一。
- 用户单日营业时间发送 `[isoWeekday(startDate)]`，不使用 `[]`。
- 草稿过期不清空 basket，可重新生成。
- 422 字段和 actions 以 `routes_plan.py` 为准，M1 不渲染未开放的多日动作。
- `429 QUEUE_FULL` 与异步 `QUEUE_STARVED` 不合并。
- 直辖市前 2 位、其他城市前 4 位的 adcode 判定，以及“M1 城市名策略不等于 solver 已实现”的边界说明。
- blockers/warnings 分离、容量标记清除条件、solver 未声明字段不发送、默认停留提示、爱心唯一、本地备份和导出。

## 判断

修完 4 条 P0 后，PRD 可进入 Codex 任务拆分；P1 可在对应 Task 开工前补齐或随实现测试固化。
