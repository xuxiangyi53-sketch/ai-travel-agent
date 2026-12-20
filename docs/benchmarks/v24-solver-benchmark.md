# Solver 离线 Benchmark 结果

生成时间：2026-12-20T18:12:35+08:00

## 口径

- 仅测量本机确定性 solver：固定 POI、内存距离矩阵、无网络请求、无大模型调用。
- 耗时包含分天与每日排列求解，不包含高德矩阵、12306、同程、Dify 或前端渲染。
- solver 硬上限为单次最多 18 个 POI、最多 3 天、每天最多 6 个 POI；20/30 个点用于验证超限拦截，不代表可生成行程。
- 样本量小，结果只作为当前实现的本机性能基线，不能外推为线上 P95。

## 求解耗时

| POI 数 | 天数 | 样本类型 | 迭代次数 | 平均 ms | 中位 ms | P95 ms | 最小 ms | 最大 ms | 评估排列数 |
|---:|---:|---|---:|---:|---:|---:|---:|---:|---:|
| 10 | 2 | realistic_mix_default_stay | 30 | 9.953 | 9.361 | 13.99 | 7.703 | 14.546 | 240 |
| 15 | 3 | realistic_mix_default_stay | 30 | 31.991 | 18.555 | 55.192 | 13.551 | 344.471 | 360 |
| 18 | 3 | synthetic_short_stops | 30 | 79.887 | 67.538 | 116.463 | 61.863 | 366.397 | 2160 |
| 20 | - | 超限拦截 | - | - | - | - | - | - | - |
| 30 | - | 超限拦截 | - | - | - | - | - | - | - |

## 超限样本

| POI 数 | 拦截错误 | 说明 |
|---:|---|---|
| 20 | TOO_MANY_POIS | solver 单次最多 18 个 POI，未进入排列求解。 |
| 30 | TOO_MANY_POIS | solver 单次最多 18 个 POI，未进入排列求解。 |

## 已知异常/冲突样本

构造样本：**5/5** 个出现预期规则信号。该数字是小样本验收结果，不是冲突检出率。

| ID | 场景 | 期望信号 | 实际信号 | 结果 |
|---|---|---|---|---|
| CONF-01 | 完整星期覆盖显示当日闭馆 | `CLOSED_DAY` | `CLOSED_DAY` | 通过 |
| CONF-02 | 5 个长停留景点超过 20:00 时间上限 | `STATION_OVERTIME` | `STATION_OVERTIME` | 通过 |
| MISS-01 | 低可信营业时间缺失 | `indeterminate / skipped` | `indeterminate, skipped` | 通过 |
| MEAL-01 | 两顿正餐连续排列且中间无景点 | `MEAL_SEQUENCE_TOO_CLOSE` | `MEAL_SEQUENCE_TOO_CLOSE` | 通过 |
| CITY-01 | POI 与出发城市 adcode 不一致 | `POI_OUT_OF_CITY` | `POI_OUT_OF_CITY` | 通过 |

## 复现

```bash
.venv/bin/python scripts/benchmark_solver.py --iterations 30
```
