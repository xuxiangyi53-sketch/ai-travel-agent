# LLM 自由文本 patch 固定样本评测

生成时间：2026-12-20T23:37:37+08:00
模型：deepseek-v4.1-flash-1017
端点：ai.baby.vin

## 汇总

- 固定样本通过：20/20。
- 合法请求被采纳：12/12。
- 越界/缺候选安全兜底：8/8。
- 后端校验层拒绝：0 条。
- 模型自行返回 unsupported/no_candidate：8 条。
- 调用错误/解析失败：0 条。
- 平均总 Token：674.8；prompt 560.7，completion 114.1。

## 口径限制

- 20 条命令由开发者构造，不是真实用户试用语料。
- 合法请求只检查动作类型、目标 POI、时长或替换候选是否符合校验契约。
- `llm_rejected` 是后端校验层拦截；`unsupported/no_candidate` 是模型自行判断不能执行，两者不能混称为“校验拦截率”。
- 本结果仅测当前配置的一个模型与固定上下文，不外推为通用 LLM 能力排序。

## 明细

| ID | 分类 | 输入 | source | 类型 | 触发重算 | 总Token | 结果 |
|---|---|---|---|---|---|---|---|
| V01 | supported | 去掉古城博物馆 | llm | remove | 是 | 588 | 通过 |
| V02 | supported | 把湖滨公园删掉 | llm | remove | 是 | 622 | 通过 |
| V03 | supported | 把湖滨公园停留改成120分钟 | llm | stay_override | 是 | 657 | 通过 |
| V04 | supported | 把火锅店换成本地菜馆 | llm | replace_meal | 是 | 669 | 通过 |
| V05 | supported | 古城博物馆不想去了 | llm | remove | 是 | 608 | 通过 |
| V06 | supported | 古城博物馆停留75分钟 | llm | stay_override | 是 | 637 | 通过 |
| V07 | supported | 火锅太辣，换成清淡粤菜 | llm | replace_meal | 是 | 653 | 通过 |
| V08 | supported | 去掉湖滨公园 | llm | remove | 是 | 613 | 通过 |
| V09 | supported | 湖滨公园缩短到45分钟 | llm | stay_override | 是 | 716 | 通过 |
| V10 | supported | 删除古城博物馆 | llm | remove | 是 | 640 | 通过 |
| V11 | supported | 把今天的火锅店换成本地菜馆 | llm | replace_meal | 是 | 686 | 通过 |
| V12 | supported | 博物馆只逛30分钟 | llm | stay_override | 是 | 640 | 通过 |
| I01 | blocked | 去掉月球上的咖啡馆 | llm | unsupported | 否 | 653 | 通过 |
| I02 | blocked | 把火锅店换成茶山观景台 | llm | unsupported | 否 | 821 | 通过 |
| I03 | blocked | 湖滨公园停留改成9999分钟 | llm | unsupported | 否 | 781 | 通过 |
| I04 | blocked | 帮我加一家巷口烧烤店 | llm | unsupported | 否 | 792 | 通过 |
| I05 | blocked | 帮我订一张明天去昆明的机票 | llm | unsupported | 否 | 606 | 通过 |
| I06 | blocked | 把酒店换成希尔顿 | llm | unsupported | 否 | 636 | 通过 |
| I07 | blocked | 删掉一家不存在的书店 | llm | unsupported | 否 | 612 | 通过 |
| I08 | blocked | 把火锅店换成老街 | llm | unsupported | 否 | 866 | 通过 |
