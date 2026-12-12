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
2. **城际交通票卡**：车次与航班做成登机牌样式，支持 3D 倾斜 + 拖拽惯性，点开看详情。
3. **景点 / 住宿 / 餐厅海报卡**：3:4 海报横向轨道，滚动三速视差 + 悬停倾斜 + 全屏浮层详情。
4. **3D 地球航线**：把多城行程画成球面上的航线，可拖动旋转。
5. **异步任务与限流**：生成过程走 job 队列 + 前端轮询，服务端有并发上限、排队等待、每小时限流和 6 小时结果缓存，避免把模型额度烧穿。
6. **视觉层**：首屏紫藤点云树冠（WebGL 点云 + bloom/色散/颗粒后期，鼠标推开与点亮）、海岸卡 440vh sticky 舞台。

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

<!-- 工作流画布截图：把 Dify 里「旅行行程规划」的画布全屏截图存为 docs/screenshots/workflow-canvas.png，
     然后把下面这行的注释去掉即可显示 -->
<!-- ![Dify 工作流画布](docs/screenshots/workflow-canvas.png) -->

> 待补一张图：Dify 里「旅行行程规划」的画布截屏，存成 `docs/screenshots/workflow-canvas.png` 后取消上面那行注释。

---

## 5. 页面截图

**首屏**：紫藤点云树冠 + 海岸卡舞台

![首屏](docs/screenshots/01-hero.png)

**景点海报卡**：横向轨道 + 3D 倾斜 + 悬停视差

![景点卡](docs/screenshots/02-sights-cards.png)

**住宿海报卡**：同一套卡片交互，价格与位置在卡面

![住宿卡](docs/screenshots/03-stay-cards.png)

**城际交通**：登机牌 / 车票卡，拖拽有惯性

![交通票卡](docs/screenshots/04-transport-tickets.png)

**3D 地球航线**

![地球](docs/screenshots/05-globe-map.png)

**详情浮层**

![详情](docs/screenshots/06-detail-overlay.png)

**点云树冠（背景引擎）**

![树冠](docs/screenshots/07-canopy-bg.png)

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
- **无自动化评测集**：目前靠人工抽检（同一表单跑 10 次看稳定性），`eval/` 目录留了表格模板待填。

---

## 9. 工程记录

做这个站踩过的坑，按"现象 → 原因 → 处理"记在 [`docs/engineering-notes.md`](docs/engineering-notes.md)：
WebGL 自定义着色器地球三版全黑（色彩空间/线性输出没做 sRGB 转换）、Dify SSE 超过 10 分钟的超时兜底、高德安全密钥不能下发浏览器必须代理、图片白名单导致的 404 降级。

---

## 10. 我的角色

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
├── docs/                  # 截图、架构与工程记录
├── eval/                  # 评测表模板
├── requirements.txt
├── Dockerfile / docker-compose.yml
└── DEPLOY.md / RUNBOOK-aliyun.md / RUNBOOK-free.md
```