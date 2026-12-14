# 国内云部署 Runbook（无域名，先用 IP:端口 访问）

> **为什么不用 80/443**：国内云对未备案域名的 80/443 会拦截。
> 用 **公网 IP + 8080 端口** 可以直接访问，不需要备案。
> 等以后有域名并完成备案，再切到 443 + HTTPS（见文末）。

---

## 0. 买机器（5 分钟）

| 项目 | 建议 |
|---|---|
| 厂商 | 阿里云 轻量应用服务器 / 腾讯云 轻量 |
| 配置 | **2 核 2G**、系统盘 40G 起 |
| 镜像 | **Ubuntu 22.04 LTS** |
| 地域 | 靠近你的用户（杭州 / 上海 / 广州 / 成都） |
| 带宽 | 3M 起步（行程页单次约 2MB） |
| 价格 | 约 ¥60–90 / 月 |

买完在控制台记下 **公网 IP**。

---

## 1. 开放端口（关键，不做会打不开）

进入服务器 → **防火墙 / 安全组** → 添加入方向规则：

| 协议 | 端口 | 来源 |
|---|---|---|
| TCP | **8080** | 0.0.0.0/0 |
| TCP | 22 | 你的 IP（SSH 用） |

> 轻量服务器在「防火墙」页；ECS 在「安全组」页。

---

## 2. 上传代码

在你本机执行（把 IP 换成你的）：

```bash
cd /path/to/food_web
rsync -av --exclude .venv --exclude .git --exclude '*.bak-*' \
  ./ root@你的服务器IP:/opt/food_web/
```

没有 rsync 就用 scp 打包：

```bash
tar czf /tmp/food_web.tgz --exclude .venv --exclude .git --exclude '*.bak-*' .
scp /tmp/food_web.tgz root@你的服务器IP:/tmp/
# 服务器上：
mkdir -p /opt/food_web && tar xzf /tmp/food_web.tgz -C /opt/food_web
```

---

## 3. 填环境变量

```bash
ssh root@你的服务器IP
cd /opt/food_web
cp .env.example .env
chmod 600 .env
vim .env
```

必须填的：

```bash
DIFY_BASE_URL=https://api.dify.ai/v1
DIFY_API_KEY=app-xxx
TRAVEL_DIFY_API_KEY=app-xxx
AMAP_WEB_KEY=xxx
AMAP_JS_KEY=xxx
AMAP_JS_SECURITY_CODE=xxx
QW_BASE=https://mw564xtx9h.re.qweatherapi.com
QW_KEY=xxx
```

可选（默认值已可用）：

```bash
PUBLIC_MODE=1
TRAVEL_MAX_CONCURRENT=2
RATE_LIMIT_PER_HOUR=8
TRAVEL_CACHE_TTL=21600
AI_IMAGE_PROVIDER=pollinations
```

---

## 4. 一键部署

```bash
cd /opt/food_web
sudo bash deploy-server.sh
```

脚本会：装 Docker → 构建镜像 → 启动容器 → 等健康检查 → 打印访问地址。

成功后访问：`http://你的IP:8080/travel`

---

## 5. 高德白名单（地图能不能显示就靠这步）

1. 打开 https://console.amap.com/dev/key/app
2. 找到你的 **Web 端（JS API）Key** → 设置
3. 「域名白名单」里加入：**服务器公网 IP**（例如 `47.98.12.34`）
4. 如果控制台提示只能填域名，把该 Key 的域名限制改为「不限制」

改完刷新页面，地图应该出来。控制台里若报 `INVALID_USER_DOMAIN` 就是没加白名单。

---

## 6. 上线自查

```bash
curl http://你的IP:8080/healthz
# {"ok":true,"dify_configured":true,"amap_configured":true,...}

curl -o /dev/null -w "%{http_code}\n" http://你的IP:8080/travel
# 200

curl -X POST http://你的IP:8080/api/travel-plan \
  -H 'Content-Type: application/json' \
  -d '{"origin_city":"成都","destination_city":"西双版纳","start_date":"2026-12-20","travel_days":3,"companions":2,"budget":6000}'
# 第一次 2–3 分钟；再发一次应秒回，响应头 X-Travel-Cache: hit
```

---

## 7. 日常运维

```bash
cd /opt/food_web
docker compose logs -f web        # 实时日志
docker compose restart web        # 重启
docker compose up -d --build      # 改了代码后重建
docker compose ps                 # 看状态

# 磁盘（AI 配图缓存会增长）
du -sh static/generated runtime/cache
find static/generated -type f -mtime +30 -delete   # 清理 30 天前的图
```

容器设了 `restart: unless-stopped`，服务器重启会自动拉起。

---

## 8. 以后有域名了（备案 → HTTPS）

1. 买域名 → 阿里云/腾讯云提交 **ICP 备案**（免费，7–20 个工作日）
2. 备案通过后加 A 记录指向服务器 IP
3. 安全组放行 443
4. 装 Nginx + 证书：

```bash
apt install -y nginx certbot python3-certbot-nginx
```

```nginx
server {
    listen 443 ssl http2;
    server_name your-domain.com;
    ssl_certificate     /etc/letsencrypt/live/your-domain.com/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/your-domain.com/privkey.pem;

    location / {
        proxy_pass http://127.0.0.1:8080;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_read_timeout 300s;   # 生成一次要 2–3 分钟，必须放大
        proxy_send_timeout 300s;
    }
}
```

```bash
certbot --nginx -d your-domain.com
```

5. 把域名也加进高德白名单，并可在 `docker-compose.yml` 里把 8080 改成只监听 127.0.0.1。

---

## 常见问题

| 现象 | 原因 | 处理 |
|---|---|---|
| 浏览器打不开 | 安全组没放行 8080 | 控制台加规则 |
| 地图空白 | 高德白名单没加 IP | 见第 5 步 |
| `/healthz` 显示 `dify_configured:false` | .env 没填或没生效 | 改完 `.env` 后 `docker compose up -d` |
| 生成一直失败 | Dify 云端问题 | 看 `docker compose logs -f web` 里的 `failed_node` |
| 429 请求过于频繁 | 触发限流（8 次/小时/IP） | 调 `RATE_LIMIT_PER_HOUR` |
| 页面很慢 | 首次生成 2–3 分钟 | 同参数第二次会命中缓存 |
