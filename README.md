# 巷味旅行 · AI 旅行规划工作台

一个运行在本机的 Flask + 原生 JavaScript 旅行规划项目：从城市候选地点、火车/机票查询、收藏选点，到每日路线求解、地图联动和横向行程卡片，形成可编辑的旅行工作台。

> 当前版本：`20261220-plan49-map-restore`。项目仍在快速迭代，不提供真实出票、酒店预订、支付或价格保证。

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

## 截图

以下截图来自当前版本的本地开发页面；火车票票价和余票来自公开查询接口，实际结果随日期、车次和接口状态变化。

| 出发信息与城际交通 | 火车票席别与参考票价 |
| --- | --- |
| ![出发信息 Dock](docs/screenshots/v2/01-trip-dock.png) | ![火车票卡片](docs/screenshots/v2/02-rail-cards.png) |

当前版本工作台演示视频（本地屏幕录制，无旁白、无内嵌字幕）：

- [当前版本演示视频](docs/demo/xiangwei-workbench-demo.mp4)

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
- 可选：高德 Web/JS Key、Dify Workflow API Key、和风天气 Key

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

2026-12-23 本地实跑：旅行后端 68 项、solver 134 项、前端 JS 30 项通过，合计 232 项。policyVersion=9 起，单段参考营业时间作为软时间窗参与排轴，状态标“参考可行”，不产出确定开放/闭馆判定；旧 V24 三臂对照按旧口径留存，未重跑。V24 产品规则场景见 [V24 评测矩阵](docs/V24_PRODUCT_EVAL_MATRIX.md)；20 条局部调整命令样本见 [`eval/v24_command_runs/`](eval/v24_command_runs/)；十道难题三臂对照汇总见 [`eval/v24_hardcase_runs/`](eval/v24_hardcase_runs/)。LLM patch 提案需经规则校验，失败回退确定性解析；五重复结果仅来自开发者构造样本，不外推模型能力或成本优劣。

## 数据来源与限制

- **火车票**：12306 公开余票和票价查询接口，仅用于学习演示；可能受网络、限频、接口变更和日期预售期影响。普速列车卧铺的全部席别键尚未用真实 K/Z/T 响应完整验证。
- **机票**：同程公开 SSR 页面的轻量解析，不包含登录、下单、支付或实时锁价。
- **地图与 POI**：高德开放平台；路线耗时受实时交通和配额影响。
- **天气**：和风天气等服务，以实际配置和返回为准。
- **门票/酒店/餐厅价格**：没有稳定授权的实时交易数据源。此前的费用估算面板因准确性不足已下线；当前只展示来源明确的单项信息和外部核验入口。
- **行程结果**：solver 给出的是基于输入、营业时间、路程矩阵和规则的规划建议，不代表承运方、景区或餐厅的实时承诺。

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

- 补充更多真实城市、日期和 K/Z/T 卧铺票价样本测试。
- 支持多家酒店按入住日期分段，而不是单一住宿锚点。
- 继续完善移动端布局、结果地图弹层和跨天切换体验。
