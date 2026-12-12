# 巷味旅行 · AI 旅行行程规划站

输入出发地、日期和偏好，几分钟内拿到一份可直接照着走的行程：每天几点去哪、怎么走、吃什么、住哪、城际票怎么买。
后端只做编排和降级，真正的"规划"放在 Dify 工作流里，方便不改代码就迭代提示词。

> 在线演示：本地运行截图见 [docs/screenshots](docs/screenshots)。（演示视频占位，录制后替换此处链接）

---

## 1. 它解决什么问题

在小红书收藏了一堆"必去"，真要出门时还是不知道**第一天上午该站在哪个门口**。
现有工具要么只给清单（不带路线和时段），要么一次生成一大段没法执行的文字。

这个站点把三件事串起来：**可执行的日程表 + 真实车次/航班 + 真实酒店与餐厅价位**，最后用一个可以直接滑的视觉页面交付，而不是一坨 Markdown。

目标用户：3 天以内、2 人出行的自由行玩家（不做跟团、不做长线跨境）。

---

## 2. 功能

1. **AI 行程生成**：表单（出发地 / 目的地 / 日期 / 天数 / 同行人 / 必去点 / 走路接受度 / 预算 / 节奏 / 是否需要城际交通）→ Dify 工作流 → 结构化 `cards_json`。
2. **城际交通票卡**：车次 / 航班按**发车时间从早到晚**排序；车次号、车型、出发到达时刻与车站、历时、各席别票价、起价与余票来源全部写在卡面，不用点开详情；带 3D 倾斜与指针油膜高光。
3. **景点 / 住宿 / 餐厅海报卡**：**纵向 4 列网格**（≤1400px 三列、≤980px 两列），拖拽惯性 + 指针倾斜 + 全屏详情浮层（特色段、玩点清单、提示）。
4. **行程 Day 卡**：每个停靠点带 72px 缩略图与时段标签（上午 / 下午 / 晚餐），一眼看当天动线。
5. **3D 地球 → 街区连续缩放**：地球与高德双引擎自动接管，缩到城市级换街区、缩出去退回地球；侧栏收录全部地点（75 个）、按景点 / 美食 / 住宿多选过滤，选一个点自动放大到街区并给"从当前位置出发"，选两个点直接算路线。
6. **天气与观星卡**：逐日卡片和票卡共用同一套卡片皮肤与倾斜动效。
7. **异步任务与限流**：生成过程走 job 队列 + 前端轮询，服务端有并发上限、排队等待、每小时限流和 6 小时结果缓存，避免把模型额度烧穿。
8. **视觉层**：首屏紫藤点云树冠（WebGL 点云 + bloom/色散/颗粒后期，鼠标推开与点亮）、海岸卡 440vh sticky 舞台。

---

## 3. 架构

```mermaid
flowchart LR
  U[浏览器<br/>travel.html / index.html] -->|表单 POST| F[Flask app.py]
  U -->|轮询 /api/travel-plan/status/:id| F

  subgraph F2[Flask 服务端]
    F --> Q[任务队列<br/>并发上限 + 排队 + 取消]
    Q --> D[Dify 客户端<br/>SSE 流式读取]
    F --> M[高德代理<br/>/_AMapService/*<br/>安全密钥只在服务端]
    F --> C[结果缓存<br/>TTL 6h]
    F --> I[图片补全<br/>豆包 Seedream / Pollinations]
  end

  D -->|/workflows/run| W[Dify 工作流<br/>行程规划]
  W -->|HTTP 节点 ×5| MT[美团 mttravel<br/>酒店 / 餐厅 / 车次]
  W --> LLM[大模型<br/>行程编排 + 结构化输出]
  D --> AM[高德 Web 服务<br/>地理编码 / 驾车路线]
  M --> AMJS[高德 JS API<br/>浏览器地图]
  I --> IMG[图像模型]

  W -->|cards_json| F
  F -->|Jinja 注入| U
```

**一次生成的时序**

```mermaid
sequenceDiagram
  participant B as 浏览器
  participant F as Flask
  participant D as Dify 工作流
  participant M as 美团 / 高德

  B->>F: POST /api/travel-plan/start （表单）
  F-->>B: job_id
  F->>D: POST /workflows/run（streaming）
  D->>M: HTTP 节点：查酒店、餐厅、车次
  M-->>D: 原始 JSON
  D->>D: LLM 编排 + 结构化输出 cards_json
  D-->>F: SSE workflow_finished
  loop 每 1.5s
    B->>F: GET /api/travel-plan/status/:job_id
    F-->>B: running / done + 进度节点
  end
  F-->>B: cards_json → 渲染行程页
```

---

## 4. 工作流（Dify）

工作流不在代码里硬编码，DSL 见 [`workflows/`](workflows)：

- `city-food-workflow.yml` —— 内容流水线：`用户输入 → 创作者调研 / 旅行者调研 → LLM 撰稿 → LLM 视觉 → LLM 校验 → 条件分支（不过就重写）→ 高德补数据 → 筛选 → 输出`。
- 旅行行程规划工作流的 DSL 请从 Dify 导出后放进同一目录（导出时取消勾选"包含密钥"）。

导入方式：Dify → 工作室 → 导入 DSL 文件 → 在 `.env` 填该应用的 `TRAVEL_DIFY_API_KEY`。

<!-- 工作流画布截图 -->
![Dify 工作流画布](docs/screenshots/workflow-canvas.png)

从左到右：开始节点（12 个入参）→ 并行取数（美团景点/餐饮/住宿、途牛票务、高德周边、天气）→ 各源数据清洗与合并 → `CARDS_JSON` 结构化卡片 → 每日草案（LLM）→ 行程生成（LLM）。

---

## 5. 页面截图

全部截图取自当前版本（1600×1100 视口），对应代码即仓库里的 `templates/travel.html`。

**首屏**：紫藤点云树冠 + 海岸卡舞台

![首屏](docs/screenshots/01-hero.jpg)

**景点推荐**：纵向 4 列海报卡，序号 / 评分 / 类型与营业时间都在卡面

![景点卡](docs/screenshots/02-sights-cards.jpg)

**住宿候选**：每晚起价与星级、距中心距离

![住宿卡](docs/screenshots/03-stay-cards.jpg)

**城际交通**：按发车时间从早到晚排，席别与票价直接写在票卡上

![交通票卡](docs/screenshots/04-transport-tickets.jpg)

**3D 地球 + 地点清单**：左侧球面航线，右侧全部地点与分类筛选

![地球](docs/screenshots/05-globe-map.jpg)

**景点详情浮层**：特色介绍 + 玩点 + 开放时间与地址

![详情](docs/screenshots/06-detail-overlay.jpg)

**行程 Day 卡**：每个停靠点带缩略图与时段

![行程](docs/screenshots/07-day-plan.jpg)

**天气与观星**：与票卡同一套卡片皮肤

![天气](docs/screenshots/08-weather-cards.jpg)

**街区地图**：点清单里的地点，地球一路放大到街区并弹出信息窗

![街区](docs/screenshots/09-street-map.jpg)

---

## 6. 技术栈

| 层 | 选型 | 备注 |
|---|---|---|
| 后端 | Python 3 / Flask 3 / gunicorn | 单文件 `app.py`，路由 + 编排 |
| 工作流 | Dify（Workflow API，SSE） | 提示词与节点改动不发版 |
| 前端 | 原生 JS + Jinja2 模板 | 无构建步骤，`static/journey/` 放 WebGL 模块 |
| 3D | three.js 0.160（本地 vendor） | 点云树冠、地球、卡片倾斜 |
| 地图 | 高德 JS API + Web 服务 API | JS 安全密钥走服务端代理，不下发浏览器 |
| 数据 | 美团 `mttravel`（工作流内 HTTP 节点） | 酒店 / 餐厅 / 车次真实价 |
| 出图 | 豆包 Seedream / Pollinations | 卡片缺图时补实景图 |
| 部署 | Docker + nginx + cloudflared / 阿里云 | 见 `DEPLOY.md`、`RUNBOOK-*.md` |

---

## 7. 运行

```bash
git clone <your-repo-url> && cd food_web

python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env      # 按注释填 Key，别提交 .env
python app.py             # http://127.0.0.1:5000
```

**环境变量**（全部从 `.env` 读，代码里没有硬编码密钥）

| 变量 | 用途 | 必需 |
|---|---|---|
| `DIFY_BASE_URL` | Dify API 地址，如 `https://api.dify.ai/v1` | 是 |
| `TRAVEL_DIFY_API_KEY` | 旅行行程工作流的 API Key | 是 |
| `DIFY_API_KEY` | 美食内容工作流的 API Key | 否 |
| `AMAP_WEB_KEY` | 地理编码 / 驾车路线（服务端） | 是 |
| `AMAP_JS_KEY` | 浏览器地图 JS Key（需限制域名） | 是 |
| `AMAP_JS_SECURITY_CODE` | JS 安全密钥，仅服务端代理使用 | 是 |
| `DOUBAO_API_KEY` | 卡片补图（可留空，降级到 Pollinations） | 否 |
| `MEITUAN_CLI_PATH` | `mttravel` 不在 PATH 时指定路径 | 否 |
| `PUBLIC_MODE` / `TRAVEL_MAX_CONCURRENT` / `RATE_LIMIT_PER_HOUR` / `TRAVEL_CACHE_TTL` | 公网模式的并发、限流、缓存 | 否 |

缺 Key 时页面仍能打开，只是地图与生成接口会返回明确提示（前端展示为配置引导），不会白屏。

**Docker**

```bash
docker compose up -d --build   # 8080:8080
```

---

## 8. 已知限制（写清楚比藏起来好）

- **强依赖外部 Key**：没有 Dify / 高德 Key 只能看静态页面，生成功能不可用。这是刻意的——不在前端伪造数据。
- **WebGL 背景吃 GPU**：点云按桌面 19 万 / 移动 8 万点两档，低端机或软件渲染会掉帧；`prefers-reduced-motion` 下会跳过入场动画。
- **行程质量受工作流提示词影响**：JSON 结构由工作流保证，后端只做校验与兜底（字段缺失、日期越界、景点数超限会丢弃该卡）。
- **评测口径有限制**：这一轮跑批为绕开外部票务接口 503，统一按「不需要城际交通」跑，交通维度不计分；含交通的一轮待接口恢复后补。详见第 9 节。

---

## 9. 评测：30 条用例，通过率 70%

评测集在 [`eval/`](eval/)，四类用例共 30 条：常规 10（T01–T10 中的常规类）、多约束 8、模糊 5、刁钻 7（T21–T30 为验证集）。每条用例把 12 个工作流入参逐一拆好，`start_date` 统一为 2027-01-10，便于横向比较。

**跑批**：`run_batch.py` 直连 Dify 工作流 API（`response_mode=streaming`，阻塞模式会被云版网关 100 秒上限拦成 504），逐条落盘并支持断点续跑。

| 指标 | 结果 |
|---|---|
| 成功 | 30 / 30 |
| 单条耗时 | 平均 145s，中位 134s，最快 56s，最慢 331s，合计 72 分钟 |
| 输出长度 | 平均 1798 字（取 `outputs.itinerary_text`，不是卡片 JSON） |
| 自动检查 | 有正文 30/30、含住宿 30/30、含价格 30/30 |

**打分**：5 维 ×1–3 分（事实准确 / 约束遵守 / 可执行性 / 信息完整 / 表达与格式），满分 15，通过线为 ≥11 且无硬约束违反。

- 人工评分：**21/30 通过，通过率 70%**
- 外部模型独立复评：19/30 通过；与人工 **±1 一致 142/150（94.7%）**、通过判定一致 24/30（80%）、完全一致 66/150（44.0%）

**从被扣分的用例里定位到的两类系统性问题**：

1. **硬约束不做核算**：T08 要求「住带电梯的酒店」全文 0 次提及；T17（50 元预算）、T18（1000 元跨省+滑雪）没有核算可行性也没给替代；T24 要求「一天只一个主要景点」却排了 3 个。
2. **缺参不声明假设**：T13 出发地与天数全空，直接按北京 2 天出方案且不说明；对照 T28 有写明「出发地/目的地为空，以下按北京编排」——同一能力不稳定。

**口径边界（写报告必须带上）**：本轮工作流内途牛票务 MCP 返回 503，需查票时整条 20 秒即失败，因此统一按 `need_transport=不需要` 跑，交通维度不计分；「事实准确」维度两版评分存在口径差异（外部评审把「数据未标来源」统一扣分），已记录在模板的「一致率」页。数字只对应该批次与该口径，不外推到含交通的版本。

### 另一套评测：8 条真实故障回归（0% → 62.5%）

上面 30 条问的是「输出质量够不够用」；另有一套问的是「坏掉的东西修好了没」——8 条用例全部来自实际踩过的故障（高德路线 952 KB 撑爆 LLM、美团并发 429、超时只报 502、图片代理 400、DSL 导入后 Key 失效等），判据是故障是否消除，改后 5 通过 / 1 部分 / 1 待补测 / 1 未通过。

三页说明（测试集设计与评分标准、通过率对比与归因分布、三条代表性 badcase 展开）见 [`docs/badcase.md`](docs/badcase.md)。

两套的分母、判据、结论互不通用，报告里必须分开讲。

---

## 10. 工程记录

做这个站踩过的坑，按"现象 → 原因 → 处理"记在 [`docs/engineering-notes.md`](docs/engineering-notes.md)：
WebGL 自定义着色器地球三版全黑（色彩空间/线性输出没做 sRGB 转换）、Dify SSE 超过 10 分钟的超时兜底、高德安全密钥不能下发浏览器必须代理、图片白名单导致的 404 降级。

---

## 11. 我的角色

需求、信息架构、交互方案、视觉方向由我定义并逐版验收；代码实现借助 AI 编程工具完成，我负责拆需求、定位问题（包括上面那些坑的排查）和最终验收。

---

## 目录

```
.
├── app.py                 # Flask 主程序（路由 / Dify 编排 / 高德代理 / 任务队列）
├── wsgi.py                # gunicorn 入口
├── templates/             # travel.html / index.html / hotel.html
├── static/
│   ├── journey/           # WebGL 模块：树冠、地球、卡片动效 + three.js vendor
│   ├── hero/              # 点云图集、地形图等素材
│   └── ...
├── workflows/             # Dify 导出的 DSL（已脱敏）
├── docs/                  # 截图、架构、工程记录与 badcase 评测
├── eval/                  # 评测：30 条用例、跑批脚本、结果与打分表
├── requirements.txt
├── Dockerfile / docker-compose.yml
└── DEPLOY.md / RUNBOOK-aliyun.md / RUNBOOK-free.md
```