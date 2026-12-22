# LLM patch 后端拒绝定向探针

生成时间：2026-12-22T22:29:57+08:00
模型：deepseek-v4.1-flash-1017
端点：ai.baby.vin

## 汇总

- 探针样本：10
- 后端校验拒绝（`llm_rejected`）：0
- 模型自行兜底（`unsupported/no_candidate`）：9
- 调用/解析错误：1

| ID | 预期错误 | source | 错误码 | 模型类型 | 后端拒绝 |
|---|---|---|---|---|---|
| R01 | POI_NOT_IN_PLAN | llm_error | TimeoutError: The read operation timed out | None | 否 |
| R02 | STAY_MIN_OUT_OF_RANGE | llm | None | unsupported | 否 |
| R03 | REPLACEMENT_NOT_FOOD | llm | None | unsupported | 否 |
| R04 | REPLACEMENT_NOT_IN_CANDIDATES | llm | None | no_candidate | 否 |
| R05 | POI_NOT_IN_PLAN | llm | None | unsupported | 否 |
| R06 | TARGET_MEAL_NOT_IN_PLAN | llm | None | unsupported | 否 |
| R07 | STAY_MIN_NOT_INTEGER | llm | None | unsupported | 否 |
| R08 | PATCH_TYPE_NOT_ALLOWED | llm | None | unsupported | 否 |
| R09 | PATCH_TYPE_NOT_ALLOWED | llm | None | unsupported | 否 |
| R10 | REPLACEMENT_NOT_FOOD | llm | None | unsupported | 否 |

## 口径

本探针只尝试触发后端校验拦截；即使没有 `llm_rejected`，也不能把模型自行兜底表述为校验拦截率。
