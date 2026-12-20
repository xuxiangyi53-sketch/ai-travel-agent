# Dify 工作流归档

当前旅行页仍使用 Dify 生成候选地点、美食、住宿、天气和图文卡片；每日路线的时间约束、餐段、景点配额、步行/打车与冲突求解已迁移到仓库内的 `solver/` 本地求解器。

## 文件

- `旅行行程规划-booking32.ifpkg`：当前推荐导入的 booking32 打包文件。
- `旅行行程规划-booking32/app.yaml`：booking32 可审阅 DSL。
- `旅行行程规划-booking31/`：上一版 booking31 DSL，作为补丁前对照。
- `patch_booking32.py`：把门票/预约字段从“查不到就按 0 元”改为 `unknown/free/paid` 三态的生成脚本。

## 导入

1. 在 Dify 工作室选择导入 DSL/应用包。
2. 导入 `旅行行程规划-booking32.ifpkg`；如果你的 Dify 版本不接受 `.ifpkg`，改用 `旅行行程规划-booking32/app.yaml`。
3. 在 Dify 环境变量中填写自己的高德、天气、图片模型等 Key；仓库导出包不包含密钥。
4. 发布工作流，并把该应用的 API Key 写入本机 `.env` 的 `TRAVEL_DIFY_API_KEY`。
5. 回到 `/travel` 重新生成一次。浏览器和服务端缓存的旧结果不会自动变成新工作流输出。

## 与本地 solver 的边界

Dify 负责“有哪些候选、卡片图文和外部信息整理”；本地 solver 负责“这些点怎么排入几天、几点吃饭、景点数量是否合理、路程和营业时间是否冲突”。

因此，修改每日行程规则时优先检查：

- `solver/meals.py`：午餐、晚餐、正餐与小吃规则。
- `solver/visit_preferences.py`：日出、日落、夜景、室内/户外等时段偏好。
- `solver/timeline.py`、`enumerate.py`、`planning.py`：时间轴、枚举与排程。
- `travel_planning_adapter.py`：前端选择项到 solver 请求的转换。

门票实时价格没有稳定授权来源时，前端不会把缺失价格当作免费，也不再提供不准确的总预算面板；用户可通过详情中的官方/票务链接自行核验。
