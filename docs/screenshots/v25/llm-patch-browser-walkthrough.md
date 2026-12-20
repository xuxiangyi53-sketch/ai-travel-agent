# LLM 局部调整链路浏览器走查记录

走查时间：2026-12-20 晚
本地端口：5001 真实应用；5002/5003 为本地桩端点走查服务，不写入产品代码、不替代线上验收。

## 走查矩阵

| 路径 | 端点来源 | 观察到的响应 | 前端表现 | 截图 |
|---|---|---|---|---|
| 成功：LLM 合法 patch | 5001 真实 LLM，模型 `deepseek-v4.1-flash-1017`，temperature 0 | `source=llm`；`type=remove`；`poiId=sight:amap:B0G0DCBEW5`；usage `prompt_tokens=1018, completion_tokens=28, total_tokens=1046` | 前端采用返回的 remove patch，提示“将删除「重庆云端之眼观景台」并重新求解。” | `patch-success-panel.png` |
| 桩端点模拟校验拒绝：非法 POI 被拦截 | 5002 本地桩端点返回 `source=llm_rejected`、`action=null`、`error=POI_NOT_IN_PLAN`、`raw.poiId=moon-only` | 桩端点拒绝信号到达前端；`fallback=deterministic`；该路径不是真实 LLM 返回后被校验拦截的线上样本 | 前端不使用非法 patch，回退本地确定性命令解析；展示“目前可直接执行：去掉某个点、把某个点停留改为 N 分钟……” | `patch-rejected-panel.png` |
| 失败回退：LLM 超时/不可用 | 5003 本地桩端点返回 `source=llm_error`、`action=null`、`error=TimeoutError: The read operation timed out` | 失败信号到达前端；`fallback=deterministic` | 前端不中断行程，回退本地确定性命令解析；展示同一兜底说明 | `patch-fallback-panel.png` |

## LLM 自由文本 patch 固定样本（2026-12-20 23:37）

- 脚本：`eval/llm_patch_eval.py`；快照：`eval/llm_patch_runs/llm-patch-latest.json/.md/.csv`。
- 模型 `deepseek-v4.1-flash-1017`，temperature 0；固定上下文候选为 `S1 古城博物馆`、`S2 湖滨公园`、`M1 火锅店`，候选池另含 `M2 本地菜馆`、`M4 清淡粤菜`、`S3 茶山观景台`、`S5 老街`。
- 合法样本 V01–V12：remove、stay_override、replace_meal 共 12/12 被采纳。
- 越界样本 I01–I08：缺 POI、正餐换景点、停留分钟越界、新增未知点、订机票、无酒店替换、删除不存在书店、正餐换景点共 8/8 安全兜底，未触发重算。
- 本批 `llm_rejected=0`；`unsupported/no_candidate` 为模型自行兜底，不等同于后端校验拦截率。样本由开发者构造，不评价推荐质量、文案自然度或多轮对话能力。

## 定向拒绝探针（2026-12-20 23:58）

- 脚本：`eval/llm_patch_rejection_probe.py`；快照：`eval/llm_patch_runs/rejection-probe/rejection-probe-latest.json/.md/.csv`。
- 7 条强对抗提示词分别诱导无效 POI、停留分钟越界、景点替换正餐、候选池外替换、删除不存在书店、非正餐目标、非整数分钟等非法 patch。
- 结果：`validatorRejected=0`、`selfDeclined=7`、`llmError=0`；7/7 均由模型自行返回 `unsupported/no_candidate`，未形成真实后端校验拦截样本。
- 口径：探针由开发者构造，目的是寻找 `llm_rejected` 案例，不代表线上拦截率；模型自兜底不能写成规则层拦截。

## 调整前后对比证据（2026-12-20 23:19，本地 5001）

- 输入句：`去掉重庆云端之眼观景台`。
- 调整前：第 1 天卡片顺序包含「重庆云端之眼观景台」。
- 提交后：前端显示“将删除「重庆云端之眼观景台」并重新求解。”；重算后第 1 天卡片与右侧地点清单均不再包含该目标点，替换后的候选点进入行程。
- 素材：
  - 调整前：`patch-diff/before-remove-target.png`
  - 调整后：`patch-diff/after-remove-target.png`
  - 左右对比：`patch-diff/before-after-comparison.png`

## 边界与未完成项

- 成功路径来自真实 LLM 调用；拒绝路径和失败回退路径使用本地桩端点验证前端接线与兜底行为。
- 真实 LLM 在线上被校验拒绝的比例、真实端点超时/不可用时的浏览器表现，仍需在可访问代理与账单条件下补做端到端验收。
- 后端校验规则已有单测覆盖：未知 POI、停留分钟越界、替换非正餐、重复候选、目标非正餐、缺配置回退、空请求回退、rejected patch 路由级回退。
- 本次回归：后端 45/45，solver 131/131，前端 28/28，合计 204 项。

## 相关代码

- 校验层：`travel_patch.py`
- 后端端点：`travel_planner_web.py` 的 `POST /api/travel/patch`
- 前端回退：`static/travel/planner-v2.js` 的 `onCommandSubmit`
- 后端测试：`tests_travel/test_travel_patch.py`
