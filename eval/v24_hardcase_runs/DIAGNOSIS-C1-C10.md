# C1 / C10 首跑失败定位（v1：8/10）

- 首跑快照：`v1-initial/hardcase-v1-8of10.md/.json/.csv`
- 定位时间：2026-12-20
- 口径：离线内存距离矩阵；未调用高德、12306、Dify 或外部票务接口。

## 结论先行

| 用例 | solver 实际行为 | 判定 | 不是什么问题 |
|---|---|---|---|
| C1 每日 8 小时预算 | 请求里的 `dailyBudgetSec=28800` 未被 `validate_request`、`assign_days_first_fit` 或 `solve_day` 读取；当前装箱阈值固定为 `PACKING_DAY_LIMIT_SEC=11h`。首跑状态 `feasible`，`conflicts=[]`，没有 `CAPACITY_OR_BUDGET`。 | **真缺口：每日预算字段未接入** | 不能直接记成“solver 已判定超载”。当前合成样本按停留+路程估算约 4.35–4.70 小时/天，本身并未超过 8 小时；若要验证“超载报冲突”，还需要一个确实超过预算的样本。 |
| C10 跨区路程过载 | 原始 leg 已带 `overLimit=true`、`reason=walk_over_limit`，距离/时长也在 leg 上；但 `timeline.propagate` 没有把该路段转成 violation，单日结果 `violations=[]`，最终 `conflicts=[]`，没有 `TRAVEL_OVERLOAD`。 | **真缺口：超长步行路段未升级为结构化冲突** | 不是单纯“期望码名和现有码名不一致”。底层已检测到步行超限，但结果层没有暴露给冲突卡片。 |

## C1 证据

### 输入

- 天数：2；必去景点：S1、S2、S3、S4、S5、S6。
- 请求字段：`dailyBudgetSec: 28800`（8 小时）。
- 期望冲突码：`CAPACITY_OR_BUDGET`。

### 首跑结果

- solver 状态：`feasible`。
- 结构化冲突：空数组。
- 未生成 `CAPACITY_OR_BUDGET`。

### 代码定位

- `solver/planning.py`：`day_fits()` 只与 `PACKING_DAY_LIMIT_SEC` 比较；`assign_days_first_fit()` 没有接收或读取每日预算秒数。
- `solver/constants.py`：`PACKING_DAY_LIMIT_SEC = 11 * 3600`。
- `solver/service.py`：创建规划时未把请求中的每日预算传给分天装箱。

### 当前合成样本估算

按 `route_estimate_sec()` 用坐标估算：

| 分组 | 估算时长 |
|---|---:|
| S1 → S2 → S3 | 4.35 h |
| S4 → S5 → S6 | 4.55 h |
| S1 → S3 → S5 | 4.70 h |
| S2 → S6 → S4 | 4.55 h |

因此当前 C1 不能被表述为“已证明超过 8 小时”。产品侧缺口是：**每日预算字段没有进入装箱和冲突诊断**；样本侧还需要一个真实超过预算的用例来验证冲突路径。

## C10 证据

### 输入

- 天数：1；点位：S1（A 区）、S3（B 区）、S6（C 区）、M1（B 区）、M4（B 区）。
- 期望冲突码：`TRAVEL_OVERLOAD`。

### 首跑结果

- solver 状态：`feasible`。
- 结构化冲突：空数组。
- 原始 leg 中存在多条步行超限标记：
  - `reason=walk_over_limit`
  - `overLimit=true`
  - `distanceM=126000` 或 `42000`
  - `durationSec=1800` 或 `600`
- 单日 `violations=[]`，没有 `TRAVEL_OVERLOAD` 或其他路程过载 violation。

### 代码定位

- `solver/matrix.py::decide_leg()`：无打车权限且步行距离超过 `walk_max_m` 时，返回 `overLimit=true`、`reason=walk_over_limit`，但仍批准步行。
- `solver/timeline.py::propagate()`：只把闭馆、营业超时、夜间超时写入 `violations`；未把 `leg.overLimit=true` 转成路程过载 violation。
- `solver/enumerate.py::solve_day()`：因此分类时把该排列视为 `C feasible`，没有进入 `V infeasible`。

## v2 修复结果（2026-12-20 21:10）

- v1 快照：`v1-initial/hardcase-v1-8of10.*`。
- v2 快照：`v2-fixed/hardcase-v2-9of10.*`。
- 当前基线提交：`07501dcf3063bb0e051cd27896d8809e43c4d9f7`；本次 solver/评测改动尚未单独提交，v2 报告对应工作区，不能把未提交改动写成已入库提交。
- C10 已修复：超长步行且无可用打车方式时，`timeline.propagate()` 生成 `TRAVEL_OVERLOAD` violation；单日枚举分类为 infeasible。回归测试：`test_v24_product_rules.py::V24TravelOverloadEval`。
- C1 已补每日预算字段链路：`dailyBudgetSec` 可从请求传入 `assign_days_first_fit()` 装箱判断；回归测试：`test_planning_rules.py::test_daily_budget_sec_keeps_overload_poi_unplaced`。
- C1 仍未通过 v2：当前合成样本估算约 4.35–4.70 小时/天，本身没有超过 8 小时，因此不能为了凑 10/10 强行报 `CAPACITY_OR_BUDGET`。该用例属于“样本负载未达到期望冲突条件”，需要后续换成确实超过每日预算的真实/构造样本后再验证。

## 修复边界

1. 保留 v1 首跑 8/10 记录，不回写或删除。
2. 产品行为修复只动 solver/评测桥接，不改 v1 输入和期望。
3. 修复后单独跑 v2；若 C1 样本仍不满足预算超载，应保留为“样本/期望待校准”，不得为了 10/10 强行判通过。
4. v2 需要记录提交号、脚本版本、模型名、温度、提示词原文、原始输出、token、耗时和错误日志。
