# 上线部署指南（公网可访问）

## 这个站点的运行特征（决定能选哪些平台）

| 特征 | 数值 | 影响 |
|---|---|---|
| 生成一次行程 | **100–150 秒** | 不能用 Serverless（Vercel/Netlify 会 10–60 秒超时） |
| 内存占用 | < 300 MB | 1 核 512 MB 起步就够 |
| 需要持久化 | `static/generated`（AI 配图缓存）、`runtime/cache`（行程缓存，故意不放在 static 下） | 用卷挂载，或接受重启后重建 |
| 出网依赖 | Dify Cloud、高德 Web 服务、和风天气 | 服务器需能访问这些公网接口 |
| 无需数据库 | — | 状态都在内存 + 磁盘缓存 |

**结论：必须用常驻容器 / 虚拟机，不能用 Serverless。**

---

## 方案对比

| 方案 | 费用 | 适合 | 注意 |
|---|---|---|---|
| **Railway**（推荐起步） | ~$5/月 | 最快上线，自动 HTTPS、卷、环境变量 | 服务器在新加坡/美国，国内访问略慢 |
| **Fly.io** | ~$3–5/月 | 可选香港/新加坡机房，冷启动快 | 需要装 `flyctl` |
| **Render** | $7/月起 | 稳定，自带卷 | 免费档会休眠，不适合 |
| **阿里云 ECS / 腾讯云轻量** | ¥60–100/月起 | 国内访问最快 | **域名必须 ICP 备案**，否则 80/443 被封 |
| **Cloudflare Tunnel + 自有机器** | 免费 | 临时演示 | 不适合长期生产 |

> 如果访问者主要在国内，且你已经有备案域名 → 选阿里云/腾讯云。
> 如果只是先让朋友用、没有备案 → 选 Railway 或 Fly.io（香港/新加坡）。

---

## 通用准备（三件事，做一次）

### 1. 高德 Key 加白名单

登录 https://console.amap.com/dev/key/app

- **Web 端（JS API）Key** → 设置 → 域名白名单，加入你的域名：
  `your-domain.com`、`www.your-domain.com`
- **Web 服务 Key** → 若有 IP 白名单，加入服务器出口 IP（或改成「不限制」）

不加白名单，地图会报 `INVALID_USER_DOMAIN`，页面地图空白。

### 2. Dify 工作流要「已发布」

公网用的是**已发布版本**，不是草稿。当前线上发布版是「和风30天天气」。

注意：草稿里还有未发布的改动（美团并发、美团短链、精简提示词）。要上线这些，先在 Dify 点「发布」。

### 3. 环境变量

不要提交 `.env`。在平台的环境变量面板里逐项填：

```bash
DIFY_BASE_URL=https://api.dify.ai/v1
DIFY_API_KEY=app-...              # 美食那个应用
TRAVEL_DIFY_API_KEY=app-...       # 行程工作流应用
AMAP_WEB_KEY=...                  # 服务端调用（地理编码/路线）
AMAP_JS_KEY=...                   # 前端地图
AMAP_JS_SECURITY_CODE=...         # 前端安全密钥
# 天气（和风）
QW_BASE=https://mw564xtx9h.re.qweatherapi.com
QW_KEY=...
# 可选
AI_IMAGE_PROVIDER=pollinations    # pollinations | doubao | off
PUBLIC_MODE=1
TRAVEL_MAX_CONCURRENT=2
RATE_LIMIT_PER_HOUR=8
TRAVEL_CACHE_TTL=21600
```

---

## 方案 A：Railway（最快，10 分钟）

```bash
# 1. 安装 CLI
brew install railway
railway login

# 2. 在项目目录初始化
cd food_web
railway init

# 3. 部署（会读 Dockerfile）
railway up

# 4. 加一个卷，挂到 /app/static
railway volume add --mount-path /app/static

# 5. 打开环境变量面板填上面那串，然后
railway domain        # 生成 https://xxx.up.railway.app
```

拿到域名后，**回到第 1 步把域名加进高德白名单**，再刷新页面。

## 方案 B：Fly.io（可选香港/新加坡）

```bash
brew install flyctl
cd food_web
fly launch --no-deploy          # 选 Hong Kong 或 Singapore
fly volumes create data --size 1
# 在 fly.toml 里挂载：
#   [mounts]
#     source = "data"
#     destination = "/app/static"
fly secrets set TRAVEL_DIFY_API_KEY=... AMAP_JS_KEY=... （逐条设置）
fly deploy
```

## 方案 C：国内云（需要备案域名）

```bash
# 服务器上（Ubuntu 22.04）
sudo apt update && sudo apt install -y docker.io docker-compose-plugin git
git clone <你的仓库> food_web && cd food_web
cp .env.example .env && vim .env      # 填真实密钥
sudo docker compose up -d --build
sudo docker compose logs -f web       # 看启动日志
```

前面套 Nginx + Let's Encrypt（或云厂商免费证书）：

```nginx
server {
    listen 443 ssl http2;
    server_name your-domain.com;
    client_max_body_size 2m;

    location / {
        proxy_pass http://127.0.0.1:8080;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;

        # 生成一次要 2 分钟以上，必须放大超时
        proxy_read_timeout 300s;
        proxy_send_timeout 300s;
    }
}
```

---

## 上线后必查清单

```bash
# 1. 健康检查
curl https://your-domain.com/healthz
# 期望：{"ok":true,"dify_configured":true,"amap_configured":true,...}

# 2. 页面能开
curl -o /dev/null -w "%{http_code}\n" https://your-domain.com/travel

# 3. 地图配置下发
curl https://your-domain.com/api/travel-map-config

# 4. 生成一次（第一次约 2 分钟）
curl -X POST https://your-domain.com/api/travel-plan \
  -H 'Content-Type: application/json' \
  -d '{"origin_city":"成都","destination_city":"西双版纳","start_date":"2026-12-20","travel_days":3,"companions":2,"budget":6000}'
# 第二次同样的请求应该秒回，响应头带 X-Travel-Cache: hit
```

---

## 已经内置的公网保护

| 机制 | 行为 | 调参 |
|---|---|---|
| 结果缓存 | 相同参数 6 小时内直接返回，**不消耗 Dify token** | `TRAVEL_CACHE_TTL` |
| 并发闸门 | 同时最多 2 个行程在跑，超出的排队 8 秒，仍排不上返回 429 | `TRAVEL_MAX_CONCURRENT`、`TRAVEL_QUEUE_WAIT` |
| 按 IP 限流 | 每 IP 每小时 8 次 | `RATE_LIMIT_PER_HOUR` |
| 健康检查 | `GET /healthz` | — |
| 代理适配 | ProxyFix 处理 `X-Forwarded-*`，生成的链接是 https | — |
| 进程模型 | gunicorn 1 worker + 16 线程（保证缓存与信号量全局唯一） | Dockerfile |

---

## 已知限制（上线前要有心理准备）

1. **首次生成慢**：100–150 秒。原因是 Dify 那个推理模型输出 5000 token 就要几十秒。
   缓解：缓存 + 页面提示「首次约 2 分钟，同参数再查秒开」。
2. **Dify 云端偶发失败**：会返回 502 并带 `failed_node`，前端会显示失败节点。
3. **美团数据无图**：只能给「同类参考图」，已在页面标注。
4. **AI 配图限速**：Pollinations 免费额度 45 秒/张，只补可视区卡片。
5. **`static/generated` 会增长**：定期清理，或在对象存储做持久化。
