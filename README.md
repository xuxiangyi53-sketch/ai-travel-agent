# 巷味旅行 · AI 旅行规划工作台

> 本仓库为智赋香江 AI 智能体应用大赛（OC-SS-1190，开放赛道学生组）参赛作品。
> This repository is the entry for the Hong Kong AI Agent Challenge (OC-SS-1190, Open Challenge, Student Stream).

一个运行在本机的 Flask + 原生 JavaScript 旅行规划项目：从城市候选地点、火车/机票查询、收藏选点，到每日路线求解、地图联动和横向行程卡片，形成可编辑的旅行工作台。

> 参赛提交版（见 Git tag `oc-ss-1190-submission`）。项目仍在快速迭代，不提供真实出票、酒店预订、支付或价格保证。

## 当前能力

### 1. 旅行工作台 `/travel`

- 深色旅行首屏与出发信息 Dock：出发城市、目的地、日期、天数、人数和交通查询。
- 火车票查询：接入 12306 公开余票与票价查询，展示车次、时间、历时、席别、余票和参考票价；查询失败时明确显示未获取，不编造价格。
- 机票查询：通过同程公开航班页面做轻量查询，不登录、不下单、不锁价。
- 候选地点：景点、美食、住宿分类卡片，支持搜索、筛选、推荐指数排序、收藏和加入本次规划。
- 地点详情：展示评分、图片、营业时间、门票/预约状态、高德/携程/美团等用户主动核验入口。
- 本次规划：维护已选地点、必去状态、餐饮备注、消费档次、步行偏好和高级求解参数。
- 本地路线求解：根据天数、营业时间、餐段、景点数量、路程矩阵和用户偏好生成每日安排。
- 横向流程结果：卡片展示图片、出发/到达时间、地点名称、相邻点距离与耗时，并提供地图查看链接。
- 地图联动：收藏地图、本次选择地图和规划结果复用同一地图区域，支持只看当前选中的地点。
- 客户画像：记录同行人、节奏、餐饮偏好、步行接受度等信息并传给求解适配层。
- 天气与出行参考：接入和风天气；观星、日出参考由确定性代码按云量、降水概率、能见度、月相和日出日落时间计算，仅供参考；无数据或天气不可用时提示出发前另查。
- 开放时间标注：展示来源营业时间与最晚入场；单段参考时间作为软时间窗参与排程，卡片标注“需官方确认”；缺失或无法解析的保持待确认，不推断开放或闭馆。
- 一句话局部调整：支持删除地点、调整停留时长、替换正餐；模型提出的调整必须经候选池与规则校验，失败回退确定性命令解析。

### 2. 每日行程规则

本地 solver 负责确定性的排程约束，而不是完全依赖大模型即兴生成：

- 旅行天数最多 3 天，每天最多 6 个 POI，总计最多 18 个。
- 每日必须安排午餐和晚餐。
- 景点每天 2–3 个；用户选择不足时可按候选和偏好补位。
- 区分正餐、小吃和饮品，避免刚吃完正餐又连续安排正餐。
- 烧烤、火锅等重餐型不会被不合理地安排在早晨。
- 根据日出、日落、夜景、室内/户外等标签安排更合适的游览时段。
- 非全天开放地点会在结果卡片中保留营业时间或预约提示。
- 只有用户明确勾选“必去”的地点才作为 `mustGo` 强约束；选点不足时允许自动推荐补位。
- `budgetLevel` 表示省钱、舒适、品质等消费档次偏好，不是已下线的精确费用预算模块。

### 3. 发现页与独立求解器

- `/explore`：地点发现、收藏、路线篮和本地草稿。
- `/solver/`：独立的路线求解调试页，可直接检查时间轴、距离矩阵、冲突原因和 patch 重算结果。
- `/planner` 会重定向到 `/solver/`。

## 演示视频

- 公开可播放主链接（B 站，本地屏幕录制，无旁白、无内嵌字幕）：<https://www.bilibili.com/video/BV17EUXzDEti/>
- 仓库内 MP4 备份：[`docs/demo/xiangwei-workbench-demo.mp4`](docs/demo/xiangwei-workbench-demo.mp4)

## 截图

以下截图来自当前版本的本地开发页面；火车票票价和余票来自公开查询接口，实际结果随日期、车次和接口状态变化。

| 出发信息与城际交通 | 火车票席别与参考票价 |
| --- | --- |
| ![出发信息 Dock](docs/screenshots/v2/01-trip-dock.png) | ![火车票卡片](docs/screenshots/v2/02-rail-cards.png) |
| 天气与观星 / 日出参考（和风天气；评分为确定性代码计算的参考值） | 地图联动与地点清单（选点、两点间路线比较） |
| ![天气与观星日出参考](docs/screenshots/v2/03-weather.png) | ![地图联动与地点清单](docs/screenshots/v2/05-map-console.png) |
| 每日活动点候选顺序（营业时间 / 交通数据不全时为 `indeterminate`，尚未排定可行日程；卡片上的营业时间为参考值，需官方确认） |  |
| ![每日活动点候选顺序](docs/screenshots/v2/04-result-flow.png) |  |

更早的 Dify 长结果页、M1 发现页演示和 44 节点工作流评测记录已归档到：

- [旧版 README 与 Dify 评测记录](docs/archive-v1-dify-eval-readme.md)
- [M1 演示视频（归档）](docs/demo/xiangwei-m1-demo-final.mp4)

> 注意：归档的 M1 视频录制于 Dify 长页阶段，不代表当前横向卡片和本地 solver 工作台；当前版本以上方演示视频为准。

## 系统架构

```text
浏览器 templates/travel.html
  ├─ static/travel/planner-v2.js     # 当前旅行工作台交互、收藏、选择、横向结果
  ├─ static/travel/planner-v2.css    # 工作台样式
  ├─ static/journey/                 # 首屏、天气、地图和旧版卡片渲染脚本
  └─ /api/...                        # 原 Flask 路由与新版薄 API

Flask app.py
  ├─ /travel                         # 旅行工作台页面
  ├─ /explore                        # 发现/收藏模块
  ├─ /solver                         # 独立求解器页面
  ├─ /api/travel/*                   # 分类、火车票、机票、POI 详情、规划任务
  ├─ /api/explore/*                  # 发现页搜索与收藏目录
  └─ /api/plan/*                     # solver 任务、轮询、patch 与取消

核心模块
  ├─ travel_planner_web.py           # 旅行工作台 API blueprint
  ├─ travel_planning_adapter.py      # 前端选择 → solver 请求适配
  ├─ travel_cards_normalize.py       # Dify cards 标准化、分类和排序
  ├─ travel_poi_detail.py            # 高德 POI 详情与图片代理
  ├─ rail_12306.py                   # 12306 余票、票价和缓存
  ├─ flight_ly.py                    # 同程公开航班页解析
  ├─ explore_web/                    # 发现页后端
  ├─ solver_web/                     # 独立 solver 页面与 API
  └─ solver/                         # 时间轴、餐段、营业时间、矩阵、枚举和诊断
```

### Dify 与本地 solver 的分工

当前 Dify 工作流主要负责候选内容生成：城市景点、餐厅、酒店、天气、图文卡片、门票/预约字段整理等。用户选定地点后，由仓库内的 `solver/` 完成每日时间安排和冲突处理。

- 当前推荐工作流包：[`dify-workflows/旅行行程规划-booking32.ifpkg`](dify-workflows/旅行行程规划-booking32.ifpkg)
- DSL 源文件：[`dify-workflows/旅行行程规划-booking32/app.yaml`](dify-workflows/旅行行程规划-booking32/app.yaml)
- 门票/预约三态补丁：[`dify-workflows/patch_booking32.py`](dify-workflows/patch_booking32.py)
- 字段与核验说明：[`docs/dify-spot-fields.md`](docs/dify-spot-fields.md)
- Dify 目录说明：[`dify-workflows/README.md`](dify-workflows/README.md)

门票和预约状态遵循 `free / paid / unknown` 三态：只有明确免费或收费来源时才给出确定状态；查不到时保留 `unknown`，不把缺失信息推断为免费。

## 本地运行

### 1. 环境要求

- Python 3.11+
- Node.js 18+（仅运行前端语法检查和 JS 测试）
- 可选：高德 Web/JS Key、Dify Workflow API Key、和风天气 Key；评测 / LLM 对照臂另需大模型 Key（见 `.env.example`，未配置时可直接查看 `eval/` 目录留存结果）。

### 2. 安装依赖

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

按需填写 `.env`：

```env
TRAVEL_DIFY_API_KEY=你的旅行工作流 Key
AMAP_WEB_KEY=高德 Web 服务 Key
AMAP_JS_KEY=高德 JS API Key
AMAP_JS_SECURITY_CODE=高德 JS 安全密钥
QW_KEY=和风天气 Key

# 评测 / LLM 对照臂（仅本地运行 eval 脚本需要；未配置时可直接查看 eval/ 目录留存结果）
JUDGE_API_KEY=大模型 Key
JUDGE_BASE_URL=大模型端点
JUDGE_MODEL=模型名
SECOND_MODEL=第二模型名（可选）
```

`.env`、`.venv/`、`runtime/` 和本地缓存均不应提交到 Git。

### 3. 启动

默认端口：

```bash
python app.py
```

打开：

```text
http://127.0.0.1:5000/travel
```

如果 macOS 的 5000 端口被 AirPlay 或其他服务占用，可使用 5050：

```bash
.venv/bin/python -c "import app; app.app.run(host='127.0.0.1', port=5050, debug=False)"
```

然后访问：

```text
http://127.0.0.1:5050/travel
```

## 测试

当前仓库包含 Python 后端/solver 测试和前端纯函数测试。

```bash
# 旅行 API、交通、标准化和适配层测试
.venv/bin/python -m unittest discover -s tests_travel -p 'test_*.py'

# solver 排程测试
.venv/bin/python -m unittest discover -s tests_solver -p 'test_*.py'

# 前端 JS 语法检查
node --check static/travel/planner-v2.js

# 前端纯函数测试
node --test tests_travel/planner_js.test.js

# 十道难题三臂骨架；默认只跑 solver，--llm 才调用 A/B 大模型臂
.venv/bin/python eval/v24_hardcase_compare.py --llm --runs 5
```

2026-12-26 本地实跑，提交 tag `oc-ss-1190-submission`，结果如下：

| 类别 | 数量 |
| --- | ---: |
| 旅行后端（`tests_travel/`） | 68 |
| solver（`tests_solver/`） | 134 |
| 前端 JS（`tests_travel/planner_js.test.js`） | 30 |
| 合计 | 232（2026-12-26，tag `oc-ss-1190-submission`） |

另有构造的非法 patch 拒绝用例（越权动作、候选池外替换、停留时长越界、类型与结构非法、正餐类型不符等），用于覆盖后端校验契约，不计入上表合计。

**评测口径与边界**

- 测试可在本机确定性复跑；solver 为离线内存矩阵计算，不含网络请求与大模型调用。
- policyVersion=9 起，单段参考营业时间作为软时间窗参与排轴，状态标“参考可行”，不产出确定开放/闭馆判定。
- 十道难题三臂对照为开发者构造样本，结果只反映本轮样本，不外推为通用模型能力排序或成本优劣；原始记录见 [V24 评测矩阵](docs/V24_PRODUCT_EVAL_MATRIX.md)、[`eval/v24_command_runs/`](eval/v24_command_runs/) 与 [`eval/v24_hardcase_runs/`](eval/v24_hardcase_runs/)。
- 三臂对照两套口径并列留存：主口径（10 题）solver 9/10、A pure 28/50、B rules 26/50；排除 C1 后 solver 9/9、A 28/45（62%）、B 26/45（58%）。LLM patch 提案需经规则校验，失败回退确定性命令解析。

## 数据来源与限制

- **火车票**：12306 公开余票和票价查询接口，仅用于学习演示；可能受网络、限频、接口变更和日期预售期影响。普速列车卧铺的全部席别键尚未用真实 K/Z/T 响应完整验证。
- **机票**：同程公开 SSR 页面的轻量解析，不包含登录、下单、支付或实时锁价。
- **地图与 POI**：高德开放平台；路线耗时受实时交通和配额影响。
- **天气**：和风天气；观星、日出评分由确定性代码基于云量、降水概率、能见度、月相和日出日落时间计算，天气不可用时标记不可用并提示另查。
- **门票**：途牛门票接口，仅取前 6 个景点的最低价作参考；免费/付费/预约状态只来自明确字段，查不到时保持 `unknown`，不把缺票写成免费或无需预约。
- **酒店**：rollinggo 酒店接口，仅作候选；酒店图片来自 RollingGo 实时房态，价格与房型缺失时不补造。
- **餐厅价格**：没有稳定授权的实时交易数据源；此前的费用估算面板因准确性不足已下线，当前只展示来源明确的单项信息和外部核验入口。
- **行程结果**：solver 给出的是基于输入、营业时间、路程矩阵和规则的规划建议，不代表承运方、景区或餐厅的实时承诺。

## 许可与使用说明

- 本仓库为 OC-SS-1190（Hong Kong AI Agent Challenge, Open Challenge, Student Stream）参赛作品；使用与授权以参赛报名表及原创性声明为准，未授予开源许可。
- 代码与内容著作权归申报人徐湘怡所有；可阅读并引用注明出处的短片段，复制、再分发或商用需取得书面授权（详见仓库 [`LICENSE`](LICENSE)）。
- 仓库不含任何真实密钥；`.env`、`.venv/`、`runtime/` 与本地缓存不进入 Git，`.env.example` 仅保留空配置项。
- 编码过程有 AI 辅助：在申报人给定的规则、接口契约和验收边界内，AI 辅助完成部分代码编写、调试、测试脚手架与文档润色，结果经申报人核对并进入本地测试与评测；AI 未直接产出业务规则、数据事实或对外承诺。分工明细见参赛材料包内的原创性与资源使用声明。
- 第三方组件保留各自许可：three.js 及其插件（MIT）、Flask 与其他 Python 依赖（见 `requirements.txt`）、地图与地理编码（高德开放平台服务条款）、天气数据（和风天气服务条款）。

## 主要文档

- [旅行分类、收藏与规划融合方案 v2.3 Final](docs/PRD-travel-category-favorites-planning-v2.3-final.md)
- [Explore 收藏与 solver 集成](docs/explore-favorites-solver-integration.md)
- [M1 发现页、收藏与路线篮 PRD](docs/PRD-m1-discovery-favorites-basket.md)
- [Dify 景点字段与门票核验](docs/dify-spot-fields.md)
- [V24 行程产品规则评测矩阵](docs/V24_PRODUCT_EVAL_MATRIX.md)
- [旧版 Dify 44 节点工作流评测归档](docs/archive-v1-dify-eval-readme.md)

## 目录摘要

```text
ai-travel-agent/
├── app.py
├── travel_planner_web.py
├── travel_planning_adapter.py
├── travel_cards_normalize.py
├── rail_12306.py
├── flight_ly.py
├── solver/
├── solver_web/
├── explore_web/
├── templates/
│   ├── travel.html
│   ├── explore.html
│   └── solver*.html
├── static/
│   ├── travel/
│   ├── explore/
│   └── journey/
├── tests_travel/
├── tests_solver/
├── dify-workflows/
└── docs/
```

## 后续待完善

- 部署可公网访问版本，密钥与 `.env` 不入库。
- 外部用户试用与访谈，回收真实多轮试用、拒绝率、超时与留存意愿数据。
- 补充更多真实城市、日期和 K/Z/T 卧铺票价样本测试。
- 支持多家酒店按入住日期分段，而不是单一住宿锚点。
- 继续完善移动端布局、结果地图弹层和跨天切换体验。
