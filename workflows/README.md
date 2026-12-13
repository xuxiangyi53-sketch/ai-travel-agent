# 工作流 DSL

| 目录/文件 | 是什么 | 用在哪 |
|---|---|---|
| `travel/` | **本站的主工作流**：旅行行程规划，Dify 应用 #29 导出 | 本站 |
| `city-food/` | 内容流水线：创作者/旅行者调研 → LLM 撰稿 → LLM 视觉 → LLM 校验 → 条件重写 → 高德补数据 → 筛选 | **另一个项目**（城市美食内容生成），与本站无关，留作存档 |
| `manifest.json` | 上面那条流水线的应用清单，`app-0482b646-…` 是 Dify 应用 ID，不是密钥 | 同上 |

## travel/：旅行行程规划

| 文件 | 说明 |
|---|---|
| `travel-planner.workflow.yaml` | 工作流 DSL（Dify 导出的 `app.yaml`），可在 Dify「导入 DSL」还原 |
| `travel-planner.ifpkg` | 同一份内容的应用包（zip，内含 `manifest.yaml` + `app.yaml`），用于「导入应用」 |
| `manifest.yaml` | 应用包清单 |

导出时**未勾选「包含密钥」**：所有 Secret 类环境变量（高德、和风天气、彩云、豆包模型）在文件里都是 `value: ''`，节点只以 `{{#env.XXX#}}` 引用。导入后需在 Dify 的「环境变量」里自行填写：

`AMAP_KEY1`、`AMAP_KEY2`、`AMAP_TEST`、`DOUBAO`、`TIANQI`、`QW_BASE`、`QW_KEY`、`CAIYUN_BASE`、`CAIYUN_TOKEN`、`QWEATHER_HOST`、`QWEATHER_API_HOST`

导入后需安装插件 `langgenius/openai_api_compatible`（模型节点依赖）。除此以外没有自定义插件，HTTP 节点直连各服务。

节点顺序与每个节点的作用见主 README 第 4 节；历次改动的原因与效果见 [`eval/README.md`](../eval/README.md)。