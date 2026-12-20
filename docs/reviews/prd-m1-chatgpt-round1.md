# ChatGPT 最终评审（M1 PRD v1.4）

> 来源：浏览器 ChatGPT 既有对话；评审附件为 `PRD-m1-discovery-favorites-basket.md` v1.4。

## 最终结论

**无 P0，ChatGPT 认为几乎没问题，可以交给 Codex 分模块开发。**

ChatGPT 认为 v1.4 已达到可拆任务、可定义接口、可写自动化测试的程度；分类筛选、稳定 ID、草稿版本、容量回填、`formDirty` 导入保护、同步 `429 QUEUE_FULL` 与异步 `QUEUE_STARVED` 区分均已明确。

## P1

1. **Chip 字段计数不一致。**
   - 文档称“8 个基础字段”，但字段清单和示例实际包含 9 个：`key/label/selection/support/runtimeStatus/source/queryBehavior/displayStyle/tooltip`。统一改为 9 个。

2. **手动 POI 存储字段需闭合。**
   - 明确 `provider="manual"`、`providerPoiId=null`、`tempFingerprint/dedupeKey/solverPoiId` 按指纹规则生成。
   - 手动 POI 必须有 `category=sight|food`；未选择一级/二级分类时 `primaryKey/secondaryKey=null`，不得伪造目录分类。

3. **跨标签页删除标记需结构化。**
   - Favorites 取消收藏和 Basket 移除条目都需要 tombstone/删除记录，避免旧标签页把已删除条目重新合并回来。

4. **分页超限行为二选一。**
   - 固定为服务端将 `pageSize` 钳制到最大 50，不返回 `400 INVALID_PAGINATION`；或全文档统一为 400。建议采用钳制。

## P2

- 损坏备份写入失败时不得清空原始数据。
- 测试不同页码和放宽状态下的缓存响应一致性。
- 测试 `unknown/cityConfirmed` 确认后旧 blocker 不残留。
- 跨过 09:00 时在提交动作前再次校验，不只依赖页面初始化状态。

## Solver 契约测试建议

ChatGPT 未访问本地代码，建议 Codex 将以下点直接转成 Flask 路由/请求映射测试：

- `adcode=null` 是否通过当前校验。
- 显式 `dayIndex:null` 是否按未指定处理。
- `openWindow.segments[].weekdays=[isoWeekday]` 是否只应用于指定日期。
- 422 `unplacedPoiIds/diagnostics/actions` 字段和类型。
- 同步 `429 QUEUE_FULL` 与异步 `QUEUE_STARVED` 两条错误路径。
- `amap_/tmp_` ID 在创建、查询和 revise 中保持匹配。

## 判断

不需要重新进行大规模方案讨论；可按 Task 1–6 开发。Task 2 落实手动 POI 与删除合并规则，Task 5 落实 Solver 契约测试。
