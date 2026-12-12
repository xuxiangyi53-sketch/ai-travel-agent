#!/usr/bin/env bash
# 生成可放到 Cloudflare Pages / Vercel / Netlify 的静态前端
# 用法：API_BASE=https://your-api.onrender.com bash build-static.sh
set -euo pipefail
cd "$(dirname "$0")"

API_BASE="${API_BASE:-}"
OUT="${OUT:-dist}"

rm -rf "$OUT"
mkdir -p "$OUT/static"

# 1) 页面本体（travel.html 无 Jinja 变量，可直接当静态页）
cp templates/travel.html "$OUT/index.html"

# 2) 后端地址配置
cat > "$OUT/config.js" <<CFG
window.__API_BASE__ = "${API_BASE}";
CFG

# 3) 首屏 WebGL 与字体
cp static/travel-bg.js "$OUT/static/"
cp -R static/hero "$OUT/static/"
cp -R static/fonts "$OUT/static/"

# 4) 在 </head> 前引入 config.js
python3 - "$OUT/index.html" <<'PY'
import sys
p = sys.argv[1]
s = open(p, encoding="utf-8").read()
if 'src="/config.js"' not in s:
    s = s.replace("</head>", '  <script src="/config.js"></script>\n</head>', 1)
open(p, "w", encoding="utf-8").write(s)
PY

echo "静态站点已生成：$OUT/"
echo "  页面：$OUT/index.html"
echo "  后端：${API_BASE:-（同源，未设置）}"
du -sh "$OUT"
echo
echo "部署："
echo "  Cloudflare Pages:  npx wrangler pages deploy $OUT --project-name travel"
echo "  Vercel:            npx vercel --prod $OUT"
echo "  Netlify:           npx netlify deploy --prod --dir=$OUT"
