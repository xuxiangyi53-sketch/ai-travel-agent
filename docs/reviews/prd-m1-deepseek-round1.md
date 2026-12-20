# DeepSeek 第一轮评审（M1 PRD v1.1）

> 来源：浏览器 DeepSeek 既有对话；评审附件为 `PRD-m1-discovery-favorites-basket.md` v1.1。
> 说明：以下为页面回复的结构化留存；其中代码相关结论已在 v1.2 修订时对照本地源码复核。

## 总结论

不能直接交给 Codex 分模块开发。v1.1 已补齐搜索契约、稳定 POI 键、chip schema、草稿 TTL、容量回填、完整请求映射，但仍有 6 个 P0 会让实现者在缺少额外沟通时写错，或使验收项无法通过。修完 6 个 P0 后可以开工。

## P0

1. **solverPoiId 前缀兼容性未确认。**
   - 担心 `amap_` / `tmp_` 前缀不符合 solver `poiId` 校验。
   - 代码复核：当前 solver 未发现前缀、字符集或长度校验；M1 仍需保证非空且请求内唯一。

2. **`openWindow.weekdays: []` 语义冲突。**
   - DeepSeek 认为 `[]` 在 solver 中是“全周”，不是“仅当日”。
   - 代码复核：`solver/hours.py` 确实将空数组视为全周；M1 应按 `startDate` 发送单元素 ISO weekday。

3. **草稿 TTL 过期后 `/explore/` 与 `/solver/` 状态不一致。**
   - 草稿过期只影响 solver 预填，不应清空 basket；用户应能返回发现页重新生成草稿。

4. **422 `DAY_CAPACITY_EXCEEDED` 字段需核对。**
   - 代码复核：`solver_web/routes_plan.py` 实际返回 `error/layer/unplacedPoiIds/diagnostics/actions`。
   - `actions` 当前为 `remove_poi/increase_day/assign_day_index/enable_taxi/change_local_start`，不包含“缩短停留”。缩短停留是前端本地编辑后重新提交，不是 422 action。

5. **跨城判定规则需与 solver 对齐。**
   - 代码复核：`solver/geo.py` 对直辖市取 adcode 前 2 位，其他城市取前 4 位；adcode 缺失或非法时返回 `None`，当前 `validate_request()` 不会生成 `POI_OUT_OF_CITY`。
   - v1.2 不能声称 solver 已实现城市名回退；城市名严格比较只作为 M1 前端补充策略。

6. **搜索接口 `adcode` 必填性不明。**
   - v1.2 明确 `city` 必填、`adcode` 可选；adcode 缺失时用城市名搜索并返回 `adcode_missing` 警告。

## P1

1. `relaxedFilters.removedSecondary` 类型应统一为 `string | null`。
2. 第三方营业时间置信度应使用 `high | mid | low`，不要使用 `medium`。
3. `Favorite.referenceHours` 应与 `ExplorePoi.referenceHours` 同构并完整快照。
4. `blockers` 应定义为派生字段，在渲染、目标城市或条目字段变化时重算。
5. 容量失败标记应在任何影响 solver 请求体的字段变化后清除；仅改本地用餐备注不清除。
6. `/solver/` 草稿只应在首次加载自动导入；用户已修改后再次导入需确认覆盖。
7. `/api/explore/catalog` 应展开 `primaryGroups` 和 `chips` 结构。
8. DeepSeek 建议将 `429 QUEUE_FULL` 改为 `queue_starved`。**该条经代码复核不采纳**：同步创建接口当前明确返回 `429 QUEUE_FULL`；`QUEUE_STARVED` 是异步求解失败状态，内部判定函数为 `queue_starved_while_waiting`。

## P2

- 明确 `ExplorePoi.chips` 由 catalog 偏好和可验证字段统一组装。
- M1 不展示 solver 矩阵来源详情。
- M1 只承诺收藏 JSON 导出，不承诺 JSON 导入恢复。
- `locationStatus` 应补入 `ExplorePoi` 结构。
- `invalid_hours` 是 M1 blocker；`INVALID_HOURS_INPUT` 是绕过前端时 solver 的服务端校验错误。

## 应保留设计

- `dedupeKey` 幂等键与 `basketItemId` 行实例 ID 分离。
- 旧 plan revise 必须使用旧请求快照中的 `poiId`。
- blockers 与 warnings 分离。
- 服务端单次请求内完成最多 3 次放宽并返回 `relaxedFilters`。
- chip 8 字段 schema 与 `displayStyle`。
- 草稿 TTL 和全命中/部分命中/0 命中分支。
- 容量失败回填和诊断。
- 本地损坏数据备份与收藏导出。
- 用餐时段仅本地备注。
- 5050 同源、保留旧路由、5051 仅调试。
- 自动化测试 mock 外部服务，真实高德链路仅人工冒烟。

## DeepSeek 判断

修完 6 个 P0，P1 可在开发中同步补齐，即可开工；P2 为可选优化。
