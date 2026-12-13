#!/usr/bin/env bash
# 本机 + 免费公网通道：让几个人通过一个 https 链接访问，不花钱。
# 用法：bash start-public.sh
set -uo pipefail
cd "$(dirname "$0")"

PORT="${PORT:-5000}"
VENV=".venv/bin/python"

echo "==> 1/4 检查依赖"
[ -x "$VENV" ] || { echo "缺少 .venv，先运行：python3 -m venv .venv && .venv/bin/pip install -r requirements.txt"; exit 1; }
if ! command -v cloudflared >/dev/null 2>&1; then
  echo "未安装 cloudflared，正在安装（brew）…"
  brew install cloudflared || { echo "安装失败，请手动：brew install cloudflared"; exit 1; }
fi

echo "==> 2/4 启动应用（gunicorn，生产模式）"
if lsof -nP -iTCP:"$PORT" -sTCP:LISTEN >/dev/null 2>&1; then
  echo "    端口 $PORT 已被占用，先停止旧进程"
  kill "$(lsof -nP -iTCP:"$PORT" -sTCP:LISTEN -t | head -1)" 2>/dev/null || true
  sleep 2
fi

PUBLIC_MODE=1 RATE_LIMIT_PER_HOUR=30 TRAVEL_MAX_CONCURRENT=2 \
  nohup "$VENV" -m gunicorn -w 1 -k gthread --threads 16 -t 300 \
  -b 127.0.0.1:"$PORT" wsgi:app > /tmp/food_web_public.log 2>&1 &
sleep 4

if ! curl -fsS "http://127.0.0.1:${PORT}/healthz" >/dev/null; then
  echo "    启动失败，看日志：tail -50 /tmp/food_web_public.log"
  exit 1
fi
echo "    本地就绪：http://127.0.0.1:${PORT}/travel"

echo "==> 3/4 打开公网通道"
echo "    首次运行会打印一个 https://xxxx.trycloudflare.com 地址"
echo "    把这个地址发给朋友即可（每次重启会变）"
echo
exec cloudflared tunnel --url "http://127.0.0.1:${PORT}" --no-autoupdate
