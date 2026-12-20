# V25 真实求解状态截图

截图时间：2026-12-20。

| 文件 | 页面 | 真实状态 |
| --- | --- | --- |
| `01-daily-route-command.png` | `/travel` 旅行工作台 | 8 个缓存候选 POI 完成两日求解，页面同时保留“一句话调整”入口；截图不代表已完成某条自然语言修改。 |
| `02-hours-unknown.png` | `/solver` 求解工作台 | 构造样本中的营业时间为 `unknown/missing_hours`，返回 `HOURS_UNKNOWN`、`partially_checked`，并展示“补充当天营业时间”操作；未把未知时间误判为闭馆。 |
| `03-closed-day-conflict.png` | `/solver` 求解工作台 | 固定日期 2026-12-21 为周一，样本完整营业星期覆盖中不含周一，返回 `CLOSED_DAY`，并展示删除或确认开放后的重算操作。 |
| `04-feasible-offline-two-day.png` | 离线 mock `/solver` 预览 | 本地 `PlanService` 生成两日 feasible 样本，`complete`、`executed`；使用离线单位距离/时间矩阵，不是真实高德网络或商业授权样本。 |

说明：

- 前三张图来自本地 `127.0.0.1:5050` 当前代码和真实 solver 请求；第四张为离线单位矩阵样本，用于补完整可行两日安排的状态截图。
- 异常分支截图使用独立 `/solver` 页面，因为该页面直接展示冲突处理表单；`/travel` 集成页的异常交互仍可在后续视频中继续补录。
- 路线结果中的 POI 来自工作流缓存样本，坐标集中在西双版纳景洪；商户营业状态以来源页面为准，不代表商业授权数据。
- 复现脚本和 plan/owner 信息仅保存在本机临时运行结果中，截图文档不写入 owner token。
