# DeepSeek 第二轮评审（M1 PRD v1.3）

> 来源：浏览器 DeepSeek 既有对话；评审附件为 `PRD-m1-discovery-favorites-basket.md` v1.3。

## 最终结论

**无 P0，可以交给 Codex 分模块开发。**

DeepSeek 认为 v1.3 已闭合第一轮 6 个 P0：ISO weekday、422 schema、`adcode=null`、`solverPoiId` 前缀、草稿 `draftId`、adcode 可选警告。剩余为 P1/P2，不阻塞 Task 1–3 启动。

## P1

1. **chip `selected/disabled` 的前后端责任需定死。**
   - 建议服务端 catalog 只返回 8 个基础字段和 `group`；`selected/disabled` 由前端按当前筛选状态计算，便于静态 catalog 缓存。

2. **`verificationState="unknown"` 是否阻断提交需明确。**
   - 不新增独立身份 blocker；若未知身份同时无法确认城市/坐标，则由既有 `missing_location` 或 `city_unverified` 阻断。城市和坐标可确认后允许进入草稿。

3. **重新生成草稿与容量失败标记的关系需明确。**
   - 仅生成新 `draftId` 不清除 `capacityRejected`；只有修改会改变 solver 请求体的字段后才清除。请求未变时旧诊断仍有参考价值，直接重试仍可能收到相同 422。

4. **`formDirty` 判定需可实现。**
   - `/solver/` 页面加载时置 `formDirty=false`；任一 solver 表单字段触发 `input/change` 后置为 `true`。新 `draftId` 到达时，`formDirty=true` 才弹覆盖确认，否则直接导入。

## P2

1. `removedPreferences` 只记录实际参与上游查询的 `soft_query/hard_filter` 项；`rank_only/display_only` 不进入该数组。
2. `referenceHours.weekCoverageComplete=false` 或 `confidence="low"` 时，派生 `reference_hours_unverified` 警告。
3. 搜索缓存保存完整响应体（含 `warnings`），缓存命中时原样返回。

## 代码事实核对

DeepSeek 未发现 v1.3 引用的 `solver/geo.py`、`validate_request()`、422 响应结构、`solver/hours.py` 与当前代码冲突。

## 循环停止依据

DeepSeek 原文结论：**“DeepSeek 认为几乎没问题：无 P0，v1.3 可以交给 Codex 分模块开发；剩余 P1 建议在 Task 1–2 启动前用一句话确认，P2 可后置。”**
