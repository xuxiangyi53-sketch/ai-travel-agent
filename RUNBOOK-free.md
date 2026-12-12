# 零成本公网方案（几个人用，功能完整）

## 结论先说

| 方案 | 花钱 | 稳定性 | 适合 |
|---|---|---|---|
| **A. 自己电脑 + Cloudflare 隧道** | 0 | 电脑开着就能用 | **推荐先用这个** |
| B. Oracle 云永久免费 ARM 服务器 | 0（需信用卡验证） | 24/7 | 想长期挂着 |
| C. 免费 PaaS（Render/Koyeb/HF Spaces） | 0 | 会休眠 / 国内访问差 | 不推荐 |

选 A 的话，今天就能让朋友用上。

---

## 方案 A：本机 + Cloudflare 隧道（推荐）

### 一次性准备

```bash
brew install cloudflared
cd /path/to/food_web
.venv/bin/pip install -r requirements.txt      # 装 gunicorn
```

### 每次对外

```bash
cd /path/to/food_web
bash start-public.sh
```

脚本会做三件事：
1. 用 gunicorn 以生产模式启动（`127.0.0.1:5000`）
2. 打开 Cloudflare 快速隧道
3. 打印一个 `https://xxxx.trycloudflare.com` 地址

把这个地址发给朋友，**手机电脑都能直接打开**，不用装任何东西。

### 必须知道的四点

1. **电脑不能睡**：系统设置 → 节能 → 关闭「自动休眠」；笔记本记得插电。
2. **地址每次重启都会变**：免费隧道没有固定域名。重启后重新发一次链接。
3. **Cloudflare 免费通道有 100 秒响应上限**：所以我已经把生成改成「提交 → 立即返回任务号 → 页面轮询进度」，单次请求都很短，不会再 524 超时。
4. **同一行程第二次是秒开**：结果缓存 6 小时，不消耗 Dify 额度。

### 想更稳一点（可选，仍然免费）

注册 Cloudflare 账号 + 有任意域名，可以做「命名隧道」，地址固定不变：

```bash
cloudflared tunnel login
cloudflared tunnel create food-web
cloudflared tunnel route dns food-web travel.你的域名.com
cloudflared tunnel run --url http://127.0.0.1:5000 food-web
```

---

## 方案 B：Oracle Cloud 永久免费服务器

适合「不想一直开着电脑」。

- 注册 https://www.oracle.com/cloud/free/ （需要信用卡验证，**不扣费**）
- 选 **Always Free** 的 ARM 实例：4 核 24G 内存，永久免费
- 系统选 Ubuntu 22.04，然后照 `RUNBOOK-aliyun.md` 走（把 IP:8080 换成公网 IP）
- 缺点：注册可能被拒；ARM 实例热门区域常缺货；国内访问速度一般

---

## 方案 C：免费 PaaS（不推荐，说明原因）

| 平台 | 问题 |
|---|---|
| Render 免费 | 15 分钟无访问就休眠，下次访问冷启动 1 分钟+ |
| Koyeb 免费 | 同上，且请求有超时 |
| Vercel / Netlify | 请求 10–60 秒上限，行程生成 2 分钟必然失败 |
| Hugging Face Spaces | `huggingface.co` 国内访问受限，朋友打不开 |
| PythonAnywhere 免费 | 禁止访问任意外部 API，Dify/高德全挂 |

---

## 已经为你做的适配

| 改动 | 原因 |
|---|---|
| `POST /api/travel-plan/start` → 返回 `job_id` | 长任务不再占着连接 |
| `GET /api/travel-plan/status/<job_id>` → 进度 | 页面能显示「已用 42 秒 · 当前：美团：景点」 |
| 前端轮询 + 进度文案 | 穿透超时也不影响，中途断了会自动重试 |
| 缓存 6 小时 | 朋友看同一个行程秒开，不烧额度 |
| 限流放宽到 30 次/小时 | 几个人用足够，不会被误伤 |

---

## 朋友怎么用

1. 打开你发的 `https://xxxx.trycloudflare.com/travel`
2. 填出发地、目的地、日期、天数
3. 点「查询并生成行程」
4. 页面显示进度（约 2 分钟），完成后自动出现行程、天气、地图
5. 可以切 Day 1/2/3、点两个地点看路线、点「美团实拍」跳转

---

## 出问题时

```bash
# 看应用日志
tail -50 /tmp/food_web_public.log

# 健康检查
curl -s http://127.0.0.1:5000/healthz

# 隧道断了就重跑
bash start-public.sh
```
