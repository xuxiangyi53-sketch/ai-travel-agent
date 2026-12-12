#!/bin/zsh
cd "/Users/xiang/Documents/ChatGPT/food_web" || exit 1
if [[ ! -d ".venv" ]]; then
  echo "找不到项目的 Python 环境文件夹 .venv。请联系我帮你修复。"
  read -k 1 "?按任意键关闭窗口…"
  exit 1
fi
source ".venv/bin/activate"
echo "正在启动巷味旅行。看到 Running on http://127.0.0.1:5000 后，请在浏览器打开 http://127.0.0.1:5000"
echo "使用结束时，回到本窗口按 Control + C 停止网站。"
python app.py
