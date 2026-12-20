# v23 58 条验收与自动化映射

当前执行：

```bash
cd /Users/xiang/dev/food_web
.venv/bin/python -m unittest discover -s tests_solver
```

V23 矩阵冻结时的结果为 **87 tests OK**。该数字是历史验收记录；当前 `main` 已在其后增加餐段偏好、游览时段、住宿锚点、前端契约和 V24 产品规则等测试，当前全量数量以 README 和实际测试运行为准。

另含原 Flask 网站挂载测试 `test_original_app_mount.py`，覆盖 `/`、`/travel`、`/planner` 跳转、`/solver/` 页面和 `/solver/plan` API 前缀。当前产品层场景见 [`../../docs/V24_PRODUCT_EVAL_MATRIX.md`](../../docs/V24_PRODUCT_EVAL_MATRIX.md)。

图例：

- ✅ 已有自动化断言。
- ◐ 核心规则已自动化；页面文案/真实外部数据仍需浏览器或真实 key 走查。

| # | 验收点 | 状态 | 对应测试/实现 |
|---:|---|---|---|
| 1 | leg 字段完整、失败入 unknowns | ✅ | `test_golden_snapshots.py::test_05_failed_then_drive_override`；`test_plan_api.py::test_refresh_failed_leg_revises_with_fresh_matrix` |
| 2 | 多天聚合与空天跳过 | ✅ | `test_acceptance_contract.py::test_empty_days_are_skipped_when_aggregating_integrity` |
| 3 | C/U 判定、U 首位与 stale | ✅ | `test_acceptance_contract.py::test_v_and_u_arrangements_coexist_day_is_indeterminate`；`test_matrix_decision.py::test_stale_walk_is_preserved_as_stale` |
| 4 | 纯 unknown 中断、0 失败段 | ✅ | `test_golden_snapshots.py::test_04_unknown_integrity_and_not_computed` |
| 5 | replay、零网络、owner、warnings | ✅ | `test_plan_api.py::test_replay_success_does_not_request_matrix`、`test_replay_policy_mismatch_returns_409`；`test_authz_api.py` |
| 6 | 暴力枚举排序与 permIndex | ◐ | 7 个黄金快照覆盖字典序和 C/V/U 选择；尚未另写独立参考排列实现 |
| 7 | 决策表与 overLimit 字段 | ✅ | `test_matrix_decision.py` 五个决策分支 |
| 8 | 未开打车时 drive override 仍生效 | ✅ | `test_golden_snapshots.py::test_05_failed_then_drive_override`（`taxiAllowed=False`） |
| 9 | CLOSED_DAY、删除/声明、ISO 星期 | ✅ | `test_hours_rules.py::test_complete_coverage_missing_today_is_closed`；`test_plan_api.py::test_force_open_today_revises_closed_day` |
| 10 | 工作日/周末多营业段 | ✅ | `test_acceptance_contract.py::test_multi_segment_weekday_selection` |
| 11 | 等待推进 | ✅ | `test_golden_snapshots.py::test_02_wait_and_open_violation_diagnostic` |
| 12 | 中间站 all_day 超时 | ✅ | `test_acceptance_contract.py::test_overtime_can_occur_at_middle_station_and_continue_timeline` |
| 13 | 29 秒向上取整与 5 分钟下限 | ✅ | `test_acceptance_contract.py::test_open_shrink_rounds_up_and_respects_five_minute_floor` |
| 14 | 多点累试与无动作 | ✅ | `test_golden_snapshots.py::test_06_overtime_multi_shrink_verified`；`test_plan_api.py::test_overtime_conflict_revise_recomputes_feasible` |
| 15 | 跨午夜降 unknown | ✅ | `test_hours_rules.py::test_cross_midnight_is_unknown_not_violation` |
| 16 | 不可重试错误不显示重试 | ✅ | `test_acceptance_contract.py::MatrixConflictPolicyTest` |
| 17 | first-fit 确定性、锚点挤位与多天矩阵 | ✅ | `test_planning_rules.py::FirstFitTest`；`test_plan_api.py::test_two_day_first_fit_returns_separate_day_matrices` |
| 18 | 默认参数与越界 clamp | ✅ | `test_planning_rules.py::test_invalid_core_fields_and_clamping` |
| 19 | INVALID_USER_KEY 首调终止 | ✅ | `test_matrix_infra.py::test_invalid_key_terminates_before_other_destination_requests` |
| 20 | 每天同一起点 | ✅ | 黄金快照每日首条 leg 均从 `__start__` 出发；`test_01_happy_path` |
| 21 | deadline/超时预算优先级 | ✅ | `test_matrix_infra.py::test_budget_and_queue` |
| 22 | 合并 dayIndex、删空天、cancel、删除点 | ✅ | `test_planning_rules.py`；`test_plan_api.py::test_sequential_revise_accumulates_removed_pois`、`test_cancelled_result_has_nullable_integrity_fields` |
| 23 | 默认停留与晚餐提示 | ◐ | 输入页静态提示已实现；尚未做前端 DOM 自动化 |
| 24 | closeTime 关门语义 | ✅ | `test_hours_rules.py::test_over_close_is_deterministic_violation` |
| 25 | 缩短消除营业违规 | ✅ | 缩短公式与 `test_golden_snapshots.py::test_02`；API 累试重算另见 revise 测试 |
| 26 | 多段按时间选择而非输入顺序 | ✅ | `hours.py` 候选按 effective/open/close 排序；`test_acceptance_contract.py::test_infeasible_segments_select_largest_slack` |
| 27 | OVERTIME 缩短范围不含后续站 | ✅ | `test_golden_snapshots.py::test_06` 仅返回违反站及前序站 |
| 28 | OPEN 违规后诊断时间线 | ✅ | `test_golden_snapshots.py::test_02_wait_and_open_violation_diagnostic` |
| 29 | CLOSED 归 V 且保留前置违规 | ✅ | `test_golden_snapshots.py::test_03_closed_day_v_with_prior_violation` |
| 30 | finishAt 目标函数 | ✅ | `test_golden_snapshots.py::test_01_happy_path`；C 排序键见 `enumerate.py` |
| 31 | acceptedAt 08:59:59/09:00:00 边界 | ✅ | `test_request_rules.py`；`test_time_geo.py::test_boundary_uses_shanghai_instant` |
| 32 | 周覆盖不完整不能判闭馆或确定超时 | ✅ | `test_hours_rules.py::test_incomplete_coverage_missing_today_is_unknown`、`test_incomplete_daily_segment_does_not_become_hard_violation`、`test_parse_simple_reference_hours_and_keep_week_schedule_unconfirmed` |
| 33 | 用户 stayMin 优先 | ✅ | `test_planning_rules.py::test_duplicate_close_same_name_merges_must_go_and_user_stay` |
| 34 | 等待时使用开门时间递推 | ✅ | `test_golden_snapshots.py::test_02`（effectiveArrive=39600） |
| 35 | not_computed 三因与字段区分 | ✅ | `test_golden_snapshots.py::test_04`；`timeline.py` 设置 `interruptReason` |
| 36 | 空天跳过与 deadline 截断 | ✅ | `test_plan_api.py::test_sequential_revise_accumulates_removed_pois`；`DayBudget.processing_end` 测试 |
| 37 | remainingBudget/stalledSec/终态 0 | ✅ | `test_matrix_infra.py::test_budget_and_queue` |
| 38 | replay policyVersion 409 | ✅ | `test_plan_api.py::test_replay_policy_mismatch_returns_409` |
| 39 | V+U 并存且 C 空时 indeterminate | ✅ | `test_acceptance_contract.py::test_v_and_u_arrangements_coexist_day_is_indeterminate` |
| 40 | C+U 并存时 feasible 且记录未计算数 | ✅ | `test_acceptance_contract.py::test_c_and_u_arrangements_coexist_day_is_feasible_with_uncomputed_count` |
| 41 | force/supply 审计字段 | ✅ | `test_hours_rules.py` 两个 override 审计测试；`test_plan_api.py::test_repeated_supply_hours_keeps_history_and_latest_value` |
| 42 | adopted 与未采用矩阵格 | ✅ | `test_matrix_infra.py::test_fetch_day_uses_14_rule_scaled_to_2_nodes` |
| 43 | 中断 finishAt=null | ✅ | `test_golden_snapshots.py::test_03`、`test_04` |
| 44 | 打车跨轮去重 | ✅ | `test_acceptance_contract.py::test_drive_override_is_not_recommended_again` |
| 45 | 时间门控前序 gain=0 | ✅ | `test_golden_snapshots.py::test_07_gated_predecessor_gain_zero` |
| 46 | 累试传播重算与必去第二轮 | ✅ | `test_golden_snapshots.py::test_06`；`test_plan_api.py::test_must_go_shrink_requires_confirm_then_revises` |
| 47 | 14 HTTP/7×7 矩阵口径 | ✅ | `test_matrix_infra.py::test_seven_nodes_use_fourteen_destination_type_requests` |
| 48 | 排队饿死阈值 | ✅ | `test_matrix_infra.py::test_budget_and_queue`；`test_queue_timeout.py` |
| 49 | force/supply patch 校验与非法时段 400 | ✅ | `test_plan_api.py::test_invalid_supply_hours_*`、`test_supply_hours_date_outside_plan_rejected` |
| 50 | 指定/未指定 POI 使用同一 first-fit | ✅ | `test_planning_rules.py::FirstFitTest`；`test_two_day_first_fit_returns_separate_day_matrices` |
| 51 | 无可行营业段时取最大 slack | ✅ | `test_acceptance_contract.py::test_infeasible_segments_select_largest_slack` |
| 52 | 城市缓存键前缀 | ✅ | `test_time_geo.py::test_city_normalize_and_cache_key` |
| 53 | infeasible 策略口径与禁止“客观无解” | ✅ | 黄金 03/06/07 断言 `provenHardImpossibility=False`、scope/limitations；页面文案限定当前策略 |
| 54 | 容量 422 且无 planId/目录 | ✅ | `test_plan_api.py::test_capacity_422_has_no_plan`、`test_invalid_supply_hours_is_synchronous_400_without_plan` |
| 55 | cancel 可空 schema、未开始天省略与矩阵阶段停止 | ✅ | `test_plan_api.py::test_cancelled_result_has_nullable_integrity_fields`、`test_matrix_phase_cancellation_writes_cancelled_terminal`；`test_matrix_infra.py::test_cancel_check_stops_before_matrix_http` |
| 56 | low-confidence 不产生违规 | ✅ | `test_hours_rules.py::test_low_confidence_is_unknown`；黄金 04 |
| 57 | 同站双冲突分别计算、合并展示 | ✅ | `test_acceptance_contract.py::test_same_poi_two_violations_merge_card_but_keep_data`；实际 patch 仍由 shorten/propagate 生成 |
| 58 | supplyHistory、日期范围与 20:00 边界 | ✅ | `test_plan_api.py::test_repeated_supply_hours_*`；`test_request_rules.py`；`test_golden_snapshots.py::test_06`（leave=72000） |

## 仍建议人工走查

1. 浏览器实际点击搜索、定位、生成、冲突按钮、补充营业时间、矩阵 tab。
2. 真实高德 key 的 geocode/place/distance 字段与错误码。
3. 多天、跨城起点切换和西双版纳长距离场景。
4. 活动外部 HTTP 卡住时的取消体验；当前取消在天之间和排队阶段可靠，单次 HTTP 依赖超时收尾。
