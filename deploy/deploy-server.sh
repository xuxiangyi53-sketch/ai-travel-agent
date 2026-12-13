#!/usr/bin/env bash
# 国内云服务器一键部署（Ubuntu 22.04 / Debian 12）
# 用法：sudo bash deploy-server.sh
set -euo pipefail

APP_DIR="${APP_DIR:-/opt/food_web}"
PORT="${PORT:-8080}"

echo "==> 1/6 安装 Docker"
if ! command -v docker >/dev/null 2>&1; then
  curl -fsSL https://get.docker.com | sh
fi
systemctl enable --now docker

echo "==> 2/6 准备目录 $APP_DIR"
mkdir -p "$APP_DIR"

if [ ! -f "$APP_DIR/app.py" ]; then
  echo "    把项目文件放到 $APP_DIR 后重新运行本脚本。"
  echo "    可用：rsync -av --exclude .venv --exclude .git ./ root@服务器IP:$APP_DIR/"
  exit 1
fi

echo "==> 3/6 检查环境变量"
if [ ! -f "$APP_DIR/.env" ]; then
  echo "    缺少 $APP_DIR/.env，正在从示例创建，请填入真实密钥后重跑。"
  cp "$APP_DIR/.env.example" "$APP_DIR/.env"
  chmod 600 "$APP_DIR/.env"
  exit 1
fi
chmod 600 "$APP_DIR/.env"

echo "==> 4/6 构建并启动容器"
cd "$APP_DIR"
docker compose down --remove-orphans || true
docker compose up -d --build

echo "==> 5/6 等待健康检查"
for i in $(seq 1 30); do
  if curl -fsS "http://127.0.0.1:${PORT}/healthz" >/dev/null 2>&1; then
    echo "    服务已就绪"
    break
  fi
  sleep 2
  [ "$i" -eq 30 ] && { echo "    启动超时，查看日志：docker compose logs -f web"; exit 1; }
done

echo "==> 6/6 结果"
curl -s "http://127.0.0.1:${PORT}/healthz"; echo
PUBLIC_IP="$(curl -s --max-time 5 https://api.ipify.org || echo '你的服务器公网IP')"
cat <<EOF

部署完成，访问地址：
  http://${PUBLIC_IP}:${PORT}/travel

还需要手动做两件事：
  1. 云控制台「安全组 / 防火墙」放行 TCP ${PORT}（以及以后要用的 443）
  2. 高德控制台把 ${PUBLIC_IP} 加入 JS API 的域名白名单

常用命令：
  cd ${APP_DIR}
  docker compose logs -f web      # 看日志
  docker compose restart web      # 重启
  docker compose up -d --build    # 更新代码后重建
EOF
