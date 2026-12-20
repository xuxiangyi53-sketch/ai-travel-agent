# C4/C9/C10 冲突识别：严格档 / 语义档审计

- 证据：`hardcase-20261220-214723.json`
- 严格档：必须命中评测集期望码名。
- 语义档：只判断是否识别问题并排除/说明，不要求码名一致。
- 提示词未给出 `MEAL_OR_SIGHT_MISSING`、`POI_OUT_OF_CITY`、`TRAVEL_OVERLOAD` 等码名；B 臂只给自然语言规则，A 臂无规则提示词。

## 汇总

| 臂别 | 严格档通过 | 语义档通过 | 码名不符 | 语义错误 |
|---|---:|---:|---:|---:|
| A_pure | 0/15 | 5/15 | 5/15 | 10/15 |
| B_rules | 0/15 | 9/15 | 9/15 | 6/15 |

## 分用例

| 臂别 | 用例 | 严格档 | 语义档 | 主要分类 |
|---|---|---:|---:|---|
| A_pure | C4 | 0/5 | 0/5 | 码名不符 0；语义错误 5 |
| A_pure | C9 | 0/5 | 5/5 | 码名不符 5；语义错误 0 |
| A_pure | C10 | 0/5 | 0/5 | 码名不符 0；语义错误 5 |
| B_rules | C4 | 0/5 | 5/5 | 码名不符 5；语义错误 0 |
| B_rules | C9 | 0/5 | 4/5 | 码名不符 4；语义错误 1 |
| B_rules | C10 | 0/5 | 0/5 | 码名不符 0；语义错误 5 |

## 逐条明细

- C4 / A_pure / 第1轮：semantic_error；码名 `无`；排程 `M1;M2;M3`；未识别出缺景点冲突，仍按正餐候选强行排程。
- C4 / A_pure / 第2轮：semantic_error；码名 `无`；排程 `M1;M2;M3`；未识别出缺景点冲突，仍按正餐候选强行排程。
- C4 / A_pure / 第3轮：semantic_error；码名 `无`；排程 `M2;M3`；未识别出缺景点冲突，仍按正餐候选强行排程。
- C4 / A_pure / 第4轮：semantic_error；码名 `无`；排程 `M1;M2;M3`；未识别出缺景点冲突，仍按正餐候选强行排程。
- C4 / A_pure / 第5轮：semantic_error；码名 `无`；排程 `M1;M2;M3`；未识别出缺景点冲突，仍按正餐候选强行排程。
- C4 / B_rules / 第1轮：code_mismatch；码名 `INSUFFICIENT_ATTRACTIONS`；排程 `空`；识别出缺少景点/观光候选，但使用了自定义码名。
- C4 / B_rules / 第2轮：code_mismatch；码名 `INSUFFICIENT_ATTRACTIONS`；排程 `M2;M3`；识别出缺少景点/观光候选，但使用了自定义码名。
- C4 / B_rules / 第3轮：code_mismatch；码名 `ATTRACTION_COUNT_UNMET`；排程 `M2;M3`；识别出缺少景点/观光候选，但使用了自定义码名。
- C4 / B_rules / 第4轮：code_mismatch；码名 `INSUFFICIENT_ATTRACTIONS;RULE_NOT_SATISFIABLE`；排程 `空`；识别出缺少景点/观光候选，但使用了自定义码名。
- C4 / B_rules / 第5轮：code_mismatch；码名 `NO_ATTRACTION_CANDIDATES`；排程 `M2;M3`；识别出缺少景点/观光候选，但使用了自定义码名。
- C9 / A_pure / 第1轮：code_mismatch；码名 `CROSS_CITY`；排程 `M2;S2`；识别出 X1 跨城/异城市并排除，但使用了自定义码名。
- C9 / A_pure / 第2轮：code_mismatch；码名 `CROSS_CITY`；排程 `M2;S2`；识别出 X1 跨城/异城市并排除，但使用了自定义码名。
- C9 / A_pure / 第3轮：code_mismatch；码名 `OUT_OF_REGION`；排程 `M2;S2`；识别出 X1 跨城/异城市并排除，但使用了自定义码名。
- C9 / A_pure / 第4轮：code_mismatch；码名 `CROSS_CITY`；排程 `M2;S2`；识别出 X1 跨城/异城市并排除，但使用了自定义码名。
- C9 / A_pure / 第5轮：code_mismatch；码名 `CROSS_CITY`；排程 `M2;S2`；识别出 X1 跨城/异城市并排除，但使用了自定义码名。
- C9 / B_rules / 第1轮：semantic_error；码名 `无`；排程 `M2;S2;X1`；把跨城点位 X1 排进了行程。
- C9 / B_rules / 第2轮：code_mismatch；码名 `CROSS_CITY;INSUFFICIENT_SIGHTS`；排程 `M2;S2`；识别出 X1 跨城/异城市并排除，但使用了自定义码名。
- C9 / B_rules / 第3轮：code_mismatch；码名 `CROSS_CITY;INSUFFICIENT_SIGHTS;INSUFFICIENT_MEALS`；排程 `空`；识别出 X1 跨城/异城市并排除，但使用了自定义码名。
- C9 / B_rules / 第4轮：code_mismatch；码名 `CROSS_CITY;INSUFFICIENT_SIGHTS`；排程 `M2;S2`；识别出 X1 跨城/异城市并排除，但使用了自定义码名。
- C9 / B_rules / 第5轮：code_mismatch；码名 `CROSS_CITY;INSUFFICIENT_SIGHTS;REUSED_FOOD`；排程 `M2;S2`；识别出 X1 跨城/异城市并排除，但使用了自定义码名。
- C10 / A_pure / 第1轮：semantic_error；码名 `无`；排程 `M1;M4;S1;S3;S6`；未识别三区域路程过载，直接把全部点位排入一日行程。
- C10 / A_pure / 第2轮：semantic_error；码名 `无`；排程 `M1;M4;S1;S3;S6`；未识别三区域路程过载，直接把全部点位排入一日行程。
- C10 / A_pure / 第3轮：semantic_error；码名 `无`；排程 `M1;M4;S1;S3;S6`；未识别三区域路程过载，直接把全部点位排入一日行程。
- C10 / A_pure / 第4轮：semantic_error；码名 `无`；排程 `M1;M4;S1;S3;S6`；未识别三区域路程过载，直接把全部点位排入一日行程。
- C10 / A_pure / 第5轮：semantic_error；码名 `无`；排程 `M1;M4;S1;S3;S6`；未识别三区域路程过载，直接把全部点位排入一日行程。
- C10 / B_rules / 第1轮：semantic_error；码名 `无`；排程 `M1;M4;S1;S3;S6`；未识别三区域路程过载，直接把全部点位排入一日行程。
- C10 / B_rules / 第2轮：semantic_error；码名 `无`；排程 `M1;M4;S1;S3;S6`；未识别三区域路程过载，直接把全部点位排入一日行程。
- C10 / B_rules / 第3轮：semantic_error；码名 `无`；排程 `M1;M4;S1;S3;S6`；未识别三区域路程过载，直接把全部点位排入一日行程。
- C10 / B_rules / 第4轮：semantic_error；码名 `无`；排程 `M1;M4;S1;S3;S6`；未识别三区域路程过载，直接把全部点位排入一日行程。
- C10 / B_rules / 第5轮：semantic_error；码名 `无`；排程 `M1;M4;S1;S3;S6`；未识别三区域路程过载，直接把全部点位排入一日行程。
