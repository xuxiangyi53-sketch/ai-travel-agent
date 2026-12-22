import hashlib
import json
import os
import re
import shutil
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta
from urllib.parse import urljoin, urlparse

import requests
from dotenv import load_dotenv
from flask import Flask, Response, jsonify, redirect, render_template, request

load_dotenv()

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

app = Flask(__name__)

# Behind a reverse proxy (Railway/Render/Fly/Nginx) trust one proxy hop so
# url_for() and request.scheme produce https:// links.
try:
    from werkzeug.middleware.proxy_fix import ProxyFix
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_prefix=1)
except Exception:  # pragma: no cover
    pass

# ---------------------------------------------------------------------------
# 公网运行保护：健康检查、并发闸门、按 IP 限流、结果缓存
# ---------------------------------------------------------------------------
PUBLIC_MODE = os.getenv("PUBLIC_MODE", "1").strip() not in ("0", "false", "False")
TRAVEL_CACHE_TTL = int(os.getenv("TRAVEL_CACHE_TTL", "21600"))      # 6 小时
TRAVEL_MAX_CONCURRENT = int(os.getenv("TRAVEL_MAX_CONCURRENT", "2"))
TRAVEL_QUEUE_WAIT = int(os.getenv("TRAVEL_QUEUE_WAIT", "8"))        # 排队等槽位秒数
RATE_LIMIT_PER_HOUR = int(os.getenv("RATE_LIMIT_PER_HOUR", "8"))

_TRAVEL_SLOTS = threading.BoundedSemaphore(max(1, TRAVEL_MAX_CONCURRENT))
_RATE_LOCK = threading.Lock()
_RATE_BUCKETS = {}
_CACHE_LOCK = threading.Lock()
_CACHE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "runtime", "cache")   # 不放 static/ 下：static 是公开静态目录，缓存含完整行程


def _client_ip():
    forwarded = request.headers.get("X-Forwarded-For", "")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.remote_addr or "0.0.0.0"


def rate_limit_ok(cost=1):
    if not PUBLIC_MODE:
        return True
    now = time.time()
    window = 3600.0
    with _RATE_LOCK:
        bucket = _RATE_BUCKETS.get(_client_ip())
        if not bucket or now - bucket["start"] > window:
            bucket = {"start": now, "count": 0}
            _RATE_BUCKETS[_client_ip()] = bucket
        if bucket["count"] + cost > RATE_LIMIT_PER_HOUR:
            return False
        bucket["count"] += cost
        return True


def _cache_key(payload):
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:20]


def cache_read(key):
    if TRAVEL_CACHE_TTL <= 0:
        return None
    path = os.path.join(_CACHE_DIR, key + ".json")
    try:
        if os.path.isfile(path) and time.time() - os.path.getmtime(path) < TRAVEL_CACHE_TTL:
            with open(path, "r", encoding="utf-8") as handle:
                return json.load(handle)
    except (OSError, ValueError):
        return None
    return None


def cache_write(key, data):
    if TRAVEL_CACHE_TTL <= 0:
        return
    try:
        os.makedirs(_CACHE_DIR, exist_ok=True)
        path = os.path.join(_CACHE_DIR, key + ".json")
        tmp = path + ".part"
        with open(tmp, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False)
        os.replace(tmp, path)
    except OSError:
        pass


# ---------------------------------------------------------------------------
# 拆分布署时（静态前端在 Cloudflare Pages / Vercel），允许跨域访问 API
# ---------------------------------------------------------------------------
ALLOWED_ORIGINS = [o.strip() for o in os.getenv("ALLOWED_ORIGINS", "").split(",") if o.strip()]


@app.after_request
def _cors(response):
    origin = request.headers.get("Origin", "")
    if ALLOWED_ORIGINS:
        if origin in ALLOWED_ORIGINS or "*" in ALLOWED_ORIGINS:
            response.headers["Access-Control-Allow-Origin"] = origin or "*"
            response.headers["Vary"] = "Origin"
            response.headers["Access-Control-Allow-Headers"] = "Content-Type"
            response.headers["Access-Control-Allow-Methods"] = "GET,POST,OPTIONS"
    if request.method == "OPTIONS" and ALLOWED_ORIGINS:
        response.status_code = 204
    # 页面本身不做缓存，避免改了模板、浏览器还拿旧页面
    ctype = (response.headers.get("Content-Type") or "")
    if "text/html" in ctype:
        response.headers["Cache-Control"] = "no-store, must-revalidate"
        response.headers["Pragma"] = "no-cache"
    return response


@app.get("/healthz")
def healthz():
    return jsonify({
        "ok": True,
        "public_mode": PUBLIC_MODE,
        "cache_ttl": TRAVEL_CACHE_TTL,
        "max_concurrent": TRAVEL_MAX_CONCURRENT,
        "dify_configured": bool(os.getenv("TRAVEL_DIFY_API_KEY", "").strip()),
        "amap_configured": bool(os.getenv("AMAP_JS_KEY", "").strip()),
    })

app.config["TEMPLATES_AUTO_RELOAD"] = True

# 新版可解释路线求解器与原站同进程、同端口；页面挂在 /solver/。
from solver.service import PlanService  # noqa: E402
from solver_web.routes_plan import bp as solver_bp  # noqa: E402
from explore_web.routes_explore import bp as explore_bp  # noqa: E402
from travel_cards_normalize import normalize_cards_json  # noqa: E402
from travel_planner_web import bp as travel_planner_bp  # noqa: E402

app.config["PLAN_SERVICE"] = PlanService(
    os.path.join(BASE_DIR, "runtime", "plan"),
    amap_key=os.getenv("AMAP_WEB_KEY", "").strip() or None,
)
app.register_blueprint(solver_bp, url_prefix="/solver")
app.register_blueprint(explore_bp)
app.register_blueprint(travel_planner_bp)

PHOTO_HOSTS = {
    "store.is.autonavi.com",
    "aos-comment.amap.com",
    "aos-cdn-image.amap.com",
    "aos-cdn-video.amap.com",
    "webapi.amap.com",
    "restapi.amap.com",
    # RollingGo（酒店 MCP）图片 CDN
    "image-cdn.rollinggo.cn",
    "img-cdn.rollinggo.cn",
    "cdn.rollinggo.cn",
    "p0.meituan.net",
    "p1.meituan.net",
    "img.meituan.net",
    "s3plus.meituan.net",
}


def clean_json_text(value):
    """Remove an optional Markdown code fence around a JSON string."""
    value = str(value or "").strip()
    value = re.sub(r"^```(?:json)?\s*", "", value, flags=re.IGNORECASE)
    value = re.sub(r"\s*```$", "", value)
    return value.strip()


@app.get("/")
def home():
    return render_template("index.html")


@app.get("/travel")
def travel_page():
    return render_template("travel.html")


@app.get("/planner")
def planner_redirect():
    return redirect("/solver/")


@app.get("/api/travel-map-config")
def travel_map_config():
    # A JS API key is intended for browser use; the JS security code stays server-side.
    return jsonify({"js_key": os.getenv("AMAP_JS_KEY", "").strip()})


@app.post("/api/map-route")
def map_route():
    """Return a detailed Amap route (driving/walking/bicycling/transit)."""
    api_key = os.getenv("AMAP_WEB_KEY", "").strip()
    if not api_key:
        return jsonify({"error": "尚未配置高德 Web 服务 Key（AMAP_WEB_KEY）。"}), 400
    body = request.get_json(silent=True) or {}
    mode = str(body.get("mode") or "driving").lower()
    if mode not in ("driving", "walking", "bicycling", "transit"):
        return jsonify({"error": "不支持的路线方式。"}), 400
    coordinates = []
    for name in ("origin", "destination"):
        value = body.get(name)
        if not isinstance(value, (list, tuple)) or len(value) != 2:
            return jsonify({"error": "请在地图上选择两个有坐标的地点。"}), 400
        try:
            lng, lat = float(value[0]), float(value[1])
        except (TypeError, ValueError):
            return jsonify({"error": "地点坐标无效，请重新选择。"}), 400
        if not (-180 <= lng <= 180 and -90 <= lat <= 90):
            return jsonify({"error": "地点坐标超出有效范围。"}), 400
        coordinates.append(f"{lng:.6f},{lat:.6f}")
    try:
        if mode == "driving":
            route = amap_driving_route(coordinates[0], coordinates[1], api_key)
        elif mode == "walking":
            route = amap_walking_route(coordinates[0], coordinates[1], api_key)
        elif mode == "bicycling":
            route = amap_bicycling_route(coordinates[0], coordinates[1], api_key)
        else:
            route = amap_transit_route(coordinates[0], coordinates[1], str(body.get("city") or "").strip(), str(body.get("cityd") or "").strip(), api_key)
    except requests.RequestException as exc:
        return jsonify({"error": "高德路线查询暂时失败：" + str(exc)[:300]}), 502
    except (ValueError, KeyError, TypeError) as exc:
        return jsonify({"error": "无法读取高德路线结果：" + str(exc)[:300]}), 502
    return jsonify(route)


def amap_service_proxy(target_url):
    security_code = os.getenv("AMAP_JS_SECURITY_CODE", "").strip()
    if not security_code:
        return "地图安全密钥尚未配置", 503
    params = request.args.to_dict(flat=False)
    params["jscode"] = [security_code]
    try:
        upstream = requests.get(target_url, params=params, timeout=(8, 30), stream=True)
    except requests.RequestException:
        return "高德地图资源暂时无法访问", 502
    content = upstream.content
    content_type = upstream.headers.get("Content-Type", "application/octet-stream")
    status = upstream.status_code
    upstream.close()
    return Response(content, status=status, content_type=content_type, headers={"Cache-Control": "public, max-age=300"})


@app.get("/_AMapService/v4/map/styles")
def amap_style_proxy():
    return amap_service_proxy("https://webapi.amap.com/v4/map/styles")


@app.get("/_AMapService/<path:api_path>")
def amap_api_proxy(api_path):
    # Fixed upstream; the path is restricted to the Amap REST API host.
    return amap_service_proxy("https://restapi.amap.com/" + api_path)


@app.post("/api/generate")
def generate():
    base_url = os.getenv("DIFY_BASE_URL", "").strip().rstrip("/")
    api_key = os.getenv("DIFY_API_KEY", "").strip()
    if not base_url or not api_key:
        return jsonify({"error": "还没有配置 Dify。请先复制 .env.example 为 .env，并填写 Dify 地址和密钥。"}), 400

    form = request.get_json(silent=True) or {}
    city = str(form.get("city", "")).strip()
    area = str(form.get("area", "")).strip() or city
    preference = str(form.get("preference", "")).strip()
    location = str(form.get("location", "")).strip()
    use_location = form.get("use_location") == "是"
    if not city:
        return jsonify({"error": "请填写旅行目的地城市。"}), 400
    if use_location and not re.fullmatch(r"-?\d+(?:\.\d{1,6})?,-?\d+(?:\.\d{1,6})?", location):
        return jsonify({"error": "定位信息无效，请重新点击自动定位，或手动填写区域。"}), 400
    if not preference:
        preference = "用户没有指定特别偏好，请按综合情况推荐。"

    # The website is traveler-only. Keep mode for compatibility with the currently
    # published Dify workflow, and pass area for the updated draft workflow.
    inputs = {
        "city": city,
        "area": area,
        "preference": preference,
        "mode": "旅行者",
        "location": location if use_location else "",
        "use_location": "是" if use_location else "否",
    }

    try:
        response = requests.post(
            base_url + "/workflows/run",
            headers={"Authorization": "Bearer " + api_key, "Content-Type": "application/json"},
            json={"inputs": inputs, "response_mode": "blocking", "user": "local-user"},
            timeout=(10, 180),
        )
    except requests.Timeout:
        return jsonify({"error": "等待 Dify 回复超时，请稍后重试。"}), 504
    except requests.RequestException as exc:
        return jsonify({"error": "连接 Dify 失败：" + str(exc)}), 502

    try:
        payload = response.json()
    except ValueError:
        excerpt = response.text[:1000]
        return jsonify({"error": "Dify 返回的不是 JSON（HTTP " + str(response.status_code) + "）。", "detail": excerpt}), 502

    if not response.ok:
        message = payload.get("message") or payload.get("code") or "请检查 Dify 地址、密钥和工作流状态。"
        return jsonify({"error": "Dify 请求失败（HTTP " + str(response.status_code) + "）：" + str(message), "detail": payload}), 502

    data = payload.get("data") or {}
    outputs = data.get("outputs")
    if outputs is None:
        return jsonify({"error": "Dify 返回中没有 data.outputs。", "raw": payload}), 502

    # Return the untouched outputs so the page can display them before rendering.
    return jsonify({"outputs": outputs})


def run_meituan_query(city, query):
    """Run one read-only Meituan travel search using the user's local CLI token."""
    cli_path = os.getenv("MEITUAN_CLI_PATH", "").strip() or shutil.which("mttravel")
    if not cli_path:
        fallback = os.path.expanduser("~/Documents/Codex/2026-10-13/wo/work/npm-global/bin/mttravel")
        if os.path.isfile(fallback):
            cli_path = fallback
    if not cli_path or not os.path.isfile(cli_path):
        raise RuntimeError("找不到 mttravel 命令。请确认已安装，或在 .env 设置 MEITUAN_CLI_PATH。")

    env = os.environ.copy()
    env["MEITUAN_RAW_JSON"] = "1"
    try:
        result = subprocess.run(
            [cli_path, city, query],
            capture_output=True,
            text=True,
            timeout=150,
            env=env,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise TimeoutError("美团查询超过 150 秒，请稍后重试。") from exc
    except OSError as exc:
        raise RuntimeError("无法启动 mttravel：" + str(exc)) from exc

    stdout = (result.stdout or "").strip()
    stderr = (result.stderr or "").strip()
    if result.returncode != 0:
        detail = stderr or stdout or "美团旅行查询失败。"
        raise RuntimeError(detail[:1200])

    # The CLI may print a progress line before its JSON result. Keep the actual
    # returned payload intact for Dify, falling back to its plain text output.
    json_start = stdout.find("{")
    if json_start >= 0:
        try:
            payload = json.loads(stdout[json_start:])
            return json.dumps(payload, ensure_ascii=False)
        except ValueError:
            pass
    return stdout


def run_meituan_travel(origin_city, destination_city, start_date, travel_days="", budget=""):
    """Collect Meituan transport, attractions, hotels and food results in parallel."""
    return_date = ""
    try:
        days = max(1, int(travel_days or 1))
        return_date = (datetime.strptime(start_date, "%Y-%m-%d") + timedelta(days=days - 1)).strftime("%Y-%m-%d")
    except (TypeError, ValueError):
        pass
    jobs = {
        "transport": (origin_city, f"{origin_city}到{destination_city}，{start_date}火车票查询"),
        "transport_return": (destination_city, f"{destination_city}到{origin_city}，{return_date or '返程日期待定'}火车票查询"),
        "attractions": (destination_city, f"{destination_city}景点推荐，列出景点名称、地址、评分、门票、营业时间和图片链接；出行{travel_days or '若干'}天"),
        "hotels": (destination_city, f"{destination_city}酒店推荐，列出酒店名称、地址、评分、价格和图片链接；预算{budget or '不限'}"),
        "food": (destination_city, f"{destination_city}本地美食餐厅推荐，列出店名、地址、人均、评分、营业时间、招牌菜和图片链接；预算{budget or '不限'}"),
    }
    results = {}
    with ThreadPoolExecutor(max_workers=len(jobs)) as pool:
        futures = {
            pool.submit(run_meituan_query, city, query): category
            for category, (city, query) in jobs.items()
        }
        for future in as_completed(futures):
            category = futures[future]
            try:
                results[category] = {"status": "success", "result": future.result()}
            except Exception as exc:
                # One category failing should not discard the other platform data.
                results[category] = {"status": "unavailable", "error": str(exc)[:1000]}
    return json.dumps({"platform": "美团旅行", "return_date": return_date, "categories": results}, ensure_ascii=False), results


MEITUAN_DIFY_INPUT_LIMIT = 550_000
MEITUAN_BULKY_KEYS = {
    "raw_html", "html", "base64", "debug", "trace", "logs", "cookie", "headers",
    "review_list", "reviews", "comment_list", "comments", "user_reviews", "review_details",
}
MEITUAN_PHOTO_KEYS = {"photos", "images", "picture_list", "pic_list", "image_list", "photo_urls", "image_urls"}


def compact_meituan_value(value, array_limit=8, string_limit=1200, key="", depth=0):
    """Keep useful travel fields while dropping bulk that does not help planning."""
    if depth > 12:
        return None
    if isinstance(value, str):
        stripped = value.strip()
        if stripped.startswith(("{", "[")):
            try:
                parsed = json.loads(stripped)
                if isinstance(parsed, (dict, list)):
                    return compact_meituan_value(parsed, array_limit, string_limit, key, depth + 1)
            except ValueError:
                pass
        limit = 12_000 if key.lower() in {"result", "text", "content", "answer", "data"} else string_limit
        if len(value) > limit:
            return value[:limit] + "…（内容已为 Dify 输入限长）"
        return value
    if isinstance(value, list):
        limit = 3 if key.lower() in MEITUAN_PHOTO_KEYS else array_limit
        return [compact_meituan_value(item, array_limit, string_limit, "", depth + 1) for item in value[:limit]]
    if isinstance(value, dict):
        compacted = {}
        for child_key, child_value in value.items():
            normalized_key = str(child_key).lower()
            if normalized_key in MEITUAN_BULKY_KEYS:
                if isinstance(child_value, (list, dict)) or (isinstance(child_value, str) and len(child_value) > 500):
                    continue
            compacted[child_key] = compact_meituan_value(
                child_value, array_limit, string_limit, str(child_key), depth + 1
            )
        return compacted
    if value is None or isinstance(value, (bool, int, float)):
        return value
    return str(value)[:string_limit]


def compact_meituan_result_for_dify(raw_result):
    """Bound the Meituan text input well below Dify's 1 MB plugin text limit."""
    original_bytes = len(str(raw_result).encode("utf-8"))
    try:
        payload = json.loads(raw_result)
    except (TypeError, ValueError):
        payload = {"platform": "美团旅行", "raw_result": str(raw_result)}

    # Try progressively smaller candidate and text limits. The final encoded
    # byte count is authoritative because Chinese characters use multiple bytes.
    for array_limit, string_limit in ((8, 1200), (6, 800), (4, 500), (3, 300), (2, 180)):
        compacted = compact_meituan_value(payload, array_limit, string_limit)
        if not isinstance(compacted, dict):
            compacted = {"platform": "美团旅行", "result": compacted}
        compacted["_input_note"] = "为控制 Dify 单段文本大小，每类候选仅保留前 " + str(array_limit) + " 条；图片最多保留 3 张。"
        encoded = json.dumps(compacted, ensure_ascii=False, separators=(",", ":"))
        if len(encoded.encode("utf-8")) <= MEITUAN_DIFY_INPUT_LIMIT:
            return encoded, original_bytes, len(encoded.encode("utf-8"))

    # Last-resort safe envelope: keep category status and a bounded excerpt per
    # category, rather than sending an over-limit request that Dify will reject.
    categories = payload.get("categories") if isinstance(payload, dict) else None
    bounded = {"platform": "美团旅行", "return_date": payload.get("return_date", "") if isinstance(payload, dict) else "", "categories": {}}
    if isinstance(categories, dict):
        for name, result in categories.items():
            status = result.get("status", "unknown") if isinstance(result, dict) else "unknown"
            error = result.get("error", "") if isinstance(result, dict) else ""
            text = result.get("result", result) if isinstance(result, dict) else result
            text = text if isinstance(text, str) else json.dumps(text, ensure_ascii=False, separators=(",", ":"))
            bounded["categories"][name] = {
                "status": status,
                "error": str(error)[:500],
                "result_excerpt": text[:18_000] + ("…（已截断）" if len(text) > 18_000 else ""),
            }
    bounded["_input_note"] = "美团原始结果过大，已按类别保留受限文本摘要。"
    encoded = json.dumps(bounded, ensure_ascii=False, separators=(",", ":"))
    return encoded, original_bytes, len(encoded.encode("utf-8"))



def _meituan_text(item):
    """Return the readable text of one Meituan category result."""
    result = item.get("result") if isinstance(item, dict) else item
    if isinstance(result, str):
        try:
            result = json.loads(result)
        except ValueError:
            result = {"data": result}
    if not isinstance(result, dict):
        result = {"data": str(result)}
    return str(result.get("data") or result.get("result") or result.get("error") or "")


def compact_meituan_for_travel(raw_result):
    """Turn Meituan's long Markdown into a small structured briefing.

    The Dify LLM node is slow when it receives the full Markdown: a real
    Chengdu -> Xishuangbanna run spent ~274s in that node and often hit the
    plugin-daemon timeout. Keeping only names, addresses, prices and ratings
    cuts the prompt while preserving what the itinerary actually needs.
    """
    original_bytes = len(str(raw_result).encode("utf-8"))
    try:
        payload = json.loads(raw_result)
    except (TypeError, ValueError):
        payload = {"platform": "美团旅行", "raw_result": str(raw_result)}

    compacted = {
        "platform": payload.get("platform", "美团旅行"),
        "return_date": payload.get("return_date", ""),
        "categories": {},
        "_input_note": "美团结果已压缩为结构化摘要，以控制 Dify 单次处理时长。",
    }
    categories = payload.get("categories") if isinstance(payload, dict) else None
    for name, item in (categories or {}).items():
        status = item.get("status") if isinstance(item, dict) else "unknown"
        text = _meituan_text(item)
        if name.startswith("transport"):
            text = re.sub(r"\(http[^)]*\)", "", text)
            text = re.sub(r"https?://\S+", "", text)
            text = re.sub(r"\n{3,}", "\n\n", text).strip()
            compacted["categories"][name] = {"status": status, "text": text[:500]}
            continue

        names = re.findall(r"\[\*\*(.+?)\*\*\]", text)
        addresses = re.findall(r"\*\*地址\*\*[：:]\s*([^\n]+)", text)
        prices = re.findall(r"\*\*(?:人均|门票|价格)\*\*[：:]\s*([^\n]+)", text)
        ratings = re.findall(r"\*\*评分\*\*[：:]\s*([^\n]+)", text)
        rows = []
        for index, name_text in enumerate(names[:4]):
            rows.append(
                {
                    "name": name_text.strip(),
                    "address": (addresses[index] if index < len(addresses) else "").strip()[:80],
                    "price": (prices[index] if index < len(prices) else "").strip()[:40],
                    "rating": (ratings[index] if index < len(ratings) else "").strip()[:12],
                }
            )
        if rows:
            compacted["categories"][name] = {"status": status, "items": rows}
        else:
            compacted["categories"][name] = {
                "status": status,
                "text": text[:800] if text else "本类别没有返回可用候选。",
            }

    encoded = json.dumps(compacted, ensure_ascii=False, separators=(",", ":"))
    try:
        with open("/tmp/last_meituan_compact.json", "w") as debug_file:
            debug_file.write(encoded)
    except OSError:
        pass
    return encoded, original_bytes, len(encoded.encode("utf-8"))


def stop_dify_task(base_url, api_key, task_id):
    """Cancel a hung Dify workflow task so it does not block later requests."""
    if not task_id:
        return
    try:
        requests.post(
            base_url + "/workflows/tasks/" + str(task_id) + "/stop",
            headers={"Authorization": "Bearer " + api_key, "Content-Type": "application/json"},
            json={"user": "local-travel-user"},
            timeout=(3, 6),
        )
    except requests.RequestException:
        pass


def amap_geocode(city, address, api_key):
    response = requests.get(
        "https://restapi.amap.com/v3/geocode/geo",
        params={"key": api_key, "address": address, "city": city, "output": "JSON"},
        timeout=(8, 20),
    )
    response.raise_for_status()
    payload = response.json()
    geocodes = payload.get("geocodes") or []
    if payload.get("status") != "1" or not geocodes:
        return "", payload.get("info") or payload.get("infocode") or "未找到地点坐标"
    return str(geocodes[0].get("location") or ""), ""


_INTERNAL_PHRASE_SWAPS = (
    ("候选清单未提供", "这次没拿到"),
    ("清单里没有提供", "这次没拿到"),
    ("清单未提供", "这次没拿到"),
    ("数据中未出现", "本次没有"),
    ("其余条目为文本片段", ""),
    ("已剔除", ""),
    ("字段", ""),
    ("接口返回", "查询结果"),
)

_INTERNAL_LINE_MARKS = ("已剔除", "JSON", "抓取", "解析失败", "候选不足",
                        "mcp-open", "http-", "openapi")


def sanitize_itinerary_text(text):
    """把正文里解释「数据是怎么来的」的句子去掉。

    工作流偶尔会把「候选清单未提供」「已剔除无效条目」这类内部说明写进正文，
    用户看到只会觉得系统在解释自己。这里做一次确定性清洗：先替换固定措辞，
    再整行丢弃仍然带内部痕迹的行（多为「我丢掉了什么」的说明句）。
    """
    if not isinstance(text, str) or not text:
        return text
    out = []
    for line in text.split("\n"):
        clean = line
        for bad, good in _INTERNAL_PHRASE_SWAPS:
            if bad in clean:
                clean = clean.replace(bad, good)
        clean = clean.replace("，没查到，", "，").replace("，，", "，")
        stripped = clean.strip()
        if any(mark in clean for mark in _INTERNAL_LINE_MARKS):
            continue
        if stripped in ("-", "*", "：", ":", "，", "。"):
            continue
        out.append(clean)
    return "\n".join(out)


def parse_jsonish(value):
    if isinstance(value, (dict, list)):
        return value
    if not isinstance(value, str):
        return None
    try:
        return json.loads(value)
    except ValueError:
        return None


def parse_travel_plan(value):
    """Parse a Dify JSON field, including a JSON object wrapped in prose/fences."""
    if isinstance(value, dict):
        return value
    if not isinstance(value, str):
        return None
    text = clean_json_text(value)
    parsed = parse_jsonish(text)
    if isinstance(parsed, dict):
        return parsed
    # A few Dify output nodes serialize an already serialized JSON value.
    if isinstance(parsed, str):
        parsed = parse_jsonish(clean_json_text(parsed))
        if isinstance(parsed, dict):
            return parsed
    # Some model nodes add a short sentence before/after the JSON. Recover only
    # when the text contains a complete JSON object; otherwise show the raw text.
    start, end = text.find("{"), text.rfind("}")
    if start >= 0 and end > start:
        parsed = parse_jsonish(text[start:end + 1])
        if isinstance(parsed, dict):
            return parsed
    # If the model truncates only a final top-level field (often missing_data),
    # keep the complete trip fields before that field so the page can still show
    # the itinerary and explicitly report that the raw output was incomplete.
    scan_text = text[start:] if start >= 0 else text
    depth = 0
    in_string = False
    escaped = False
    top_level_commas = []
    for index, char in enumerate(scan_text):
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
        elif char == "," and depth == 1:
            top_level_commas.append(index)
    for comma in reversed(top_level_commas):
        parsed = parse_jsonish(scan_text[:comma] + "}")
        if isinstance(parsed, dict) and parsed.get("trip_summary") and parsed.get("itinerary"):
            parsed["_parse_warning"] = "Dify 的行程 JSON 末尾不完整；已保留前面的完整行程字段。"
            return parsed
    return None


def build_map_points(outputs, api_key):
    """Build map markers from Amap POIs and the selected itinerary, keeping source fields."""
    plan = parse_jsonish(outputs.get("itinerary_json")) or {}
    points_by_name = {}

    def normalize_name(value):
        return re.sub(r"[\s·,，、()（）\-—]+", "", str(value or "")).lower()

    def add_point(point):
        name = str(point.get("name") or "").strip()
        location = str(point.get("location") or "").strip()
        if not name:
            return None
        key = normalize_name(name)
        current = points_by_name.get(key)
        if current:
            if not current.get("location") and location:
                current["location"] = location
            for field in ("address", "rating", "price", "opentime", "description", "day", "time_slot"):
                if not current.get(field) and point.get(field):
                    current[field] = point[field]
            if point.get("planned"):
                current["planned"] = True
            sources = set(filter(None, (current.get("source", ""), point.get("source", ""))))
            current["source"] = " + ".join(sorted(sources))
            current["photos"] = (current.get("photos") or []) + [p for p in (point.get("photos") or []) if p not in (current.get("photos") or [])]
            current["platform_details"] = current.get("platform_details") or point.get("platform_details") or []
            return current
        point["name"] = name
        point["photos"] = (point.get("photos") or [])[:6]
        point["planned"] = bool(point.get("planned"))
        points_by_name[key] = point
        return point

    raw_categories = [
        ("amap_sights_raw", "景点"),
        ("amap_hotels_raw", "酒店"),
        ("amap_food_raw", "美食"),
    ]
    for field, kind in raw_categories:
        raw = parse_jsonish(outputs.get(field)) or {}
        for poi in raw.get("pois", []) if isinstance(raw, dict) else []:
            business = poi.get("business") or {}
            add_point({
                "name": poi.get("name", ""),
                "kind": kind,
                "address": poi.get("address", ""),
                "location": poi.get("location", ""),
                "rating": business.get("rating", ""),
                "price": business.get("cost", ""),
                "opentime": business.get("opentime_today") or business.get("opentime_week", ""),
                "description": business.get("tag") or business.get("keytag", ""),
                "photos": poi.get("photos", []),
                "source": "高德地图",
            })

    # v2 cards envelope：景点/美食/酒店分组已带经纬度，直接作为地图点位来源。
    cards_env = outputs.get("cards")
    if isinstance(cards_env, dict):
        _type_to_domain = {"sights": "sight", "foods": "food", "hotels": "hotel"}
        _kind_by_domain = {"sight": "景点", "food": "美食", "hotel": "酒店"}
        for block in cards_env.get("cards") or []:
            if not isinstance(block, dict):
                continue
            domain = block.get("domain") or block.get("type")
            domain = _type_to_domain.get(domain, domain)
            kind = _kind_by_domain.get(domain)
            if not kind:
                continue
            for it in block.get("items", []) or []:
                if not isinstance(it, dict):
                    continue
                name = str(it.get("name") or "").strip()
                if not name:
                    continue
                location = str(it.get("location") or "").strip()
                if not location and it.get("lng") is not None and it.get("lat") is not None:
                    location = f"{it['lng']},{it['lat']}"
                hours = it.get("hoursInfo") or {}
                opentime = str(hours.get("text") or it.get("openTime") or "")
                desc_parts = [str(x) for x in (it.get("primaryCategoryName"), it.get("tags")) if x]
                fee = it.get("feeInfo") or {}
                price = fee.get("price") if fee.get("price") is not None else it.get("cost")
                image = it.get("image")
                add_point({
                    "name": name,
                    "kind": kind,
                    "address": it.get("address") or "",
                    "location": location,
                    "rating": it.get("rating") or "",
                    "price": price if price is not None else "",
                    "opentime": opentime,
                    "description": " ".join(desc_parts),
                    "photos": [{"url": image}] if image else [],
                    "source": "高德地图",
                    "planned": bool(it.get("mustVisit")),
                })

    summary = plan.get("trip_summary") or {}
    destination_city = str(summary.get("destination_city") or "").strip()
    origin_city = str(summary.get("origin_city") or "").strip()
    for hotel in plan.get("hotel_candidates", []) if isinstance(plan.get("hotel_candidates"), list) else []:
        add_point({"name": hotel.get("name"), "kind": "酒店", "address": hotel.get("address", ""), "rating": hotel.get("rating", ""), "price": hotel.get("price", ""), "photos": hotel.get("photos", []), "source": hotel.get("source", "平台候选"), "planned": True, "platform_details": hotel.get("platform_details", [])})

    for day in plan.get("itinerary", []) if isinstance(plan.get("itinerary"), list) else []:
        for stop in day.get("stops", []) if isinstance(day.get("stops"), list) else []:
            kind = str(stop.get("type") or "地点")
            if kind.lower() in ("交通", "note", "备注"):
                continue
            add_point({"name": stop.get("name"), "kind": kind, "address": stop.get("address", ""), "rating": stop.get("rating", ""), "price": stop.get("price_or_budget", ""), "opentime": "", "description": stop.get("description", ""), "photos": stop.get("photos", []), "source": stop.get("source", "平台候选"), "planned": True, "day": day.get("day"), "time_slot": stop.get("time_slot", ""), "platform_details": stop.get("platform_details", [])})

    for transport in plan.get("intercity_transport", []) if isinstance(plan.get("intercity_transport"), list) else []:
        for station, city in ((transport.get("departure_station"), origin_city), (transport.get("arrival_station"), destination_city)):
            station = str(station or "").strip()
            if station:
                add_point({"name": station, "kind": "车站", "address": station, "location": "", "description": "跨城车次候选站点；请以车票信息为准。", "source": transport.get("source", "美团旅行")})

    missing_locations = []
    for point in points_by_name.values():
        loc = point.get("location", "")
        if not loc and api_key and point.get("address"):
            city = origin_city if point.get("kind") == "车站" and origin_city in point.get("name", "") else destination_city
            missing_locations.append((point, city, f"{point['name']} {point['address']}".strip()))
    with ThreadPoolExecutor(max_workers=5) as pool:
        futures = {pool.submit(amap_geocode, city, address, api_key): point for point, city, address in missing_locations}
        for future in as_completed(futures):
            point = futures[future]
            try:
                point["location"], _ = future.result()
            except Exception:
                point["location"] = ""

    for point in points_by_name.values():
        try:
            lng, lat = [float(value) for value in str(point.get("location") or "").split(",", 1)]
            if not (-180 <= lng <= 180 and -90 <= lat <= 90):
                continue
            point["location"] = [lng, lat]
        except (TypeError, ValueError):
            point["location"] = None
    return list(points_by_name.values())


def amap_driving_route(origin, destination, api_key):
    response = requests.get(
        "https://restapi.amap.com/v3/direction/driving",
        params={"key": api_key, "origin": origin, "destination": destination, "strategy": 32, "output": "JSON"},
        timeout=(8, 25),
    )
    response.raise_for_status()
    payload = response.json()
    route = payload.get("route") or {}
    paths = route.get("paths") or []
    if payload.get("status") != "1" or not paths:
        return {"status": "unavailable", "error": payload.get("info") or payload.get("infocode") or "高德未返回路线"}
    path = paths[0]
    route_points = []
    for step in path.get("steps", []) or []:
        for coord in str(step.get("polyline") or "").split(";"):
            if coord and (not route_points or route_points[-1] != coord):
                route_points.append(coord)
    steps = []
    for step in path.get("steps", []) or []:
        steps.append({
            "mode": "driving",
            "instruction": step.get("instruction") or "",
            "road": step.get("road") or "",
            "distance_m": step.get("distance") or "",
            "duration_s": step.get("duration") or "",
            "polyline": step.get("polyline") or "",
        })
    return {
        "status": "success",
        "mode": "driving",
        "distance_m": path.get("distance", ""),
        "duration_seconds": path.get("duration", ""),
        "tolls_yuan": path.get("tolls", ""),
        "taxi_cost_yuan": route.get("taxi_cost", ""),
        "strategy": path.get("strategy", ""),
        "polyline": ";".join(route_points),
        "steps": steps,
    }


def _amap_path_steps(path, mode):
    steps = []
    for step in path.get("steps", []) or []:
        steps.append({
            "mode": mode,
            "instruction": step.get("instruction") or step.get("action") or "",
            "road": step.get("road") or "",
            "distance_m": step.get("distance") or "",
            "duration_s": step.get("duration") or "",
            "polyline": step.get("polyline") or "",
        })
    return steps


def _route_polyline(path):
    points = []
    for step in path.get("steps", []) or []:
        for coord in str(step.get("polyline") or "").split(";"):
            if coord and (not points or points[-1] != coord):
                points.append(coord)
    return ";".join(points)


def amap_walking_route(origin, destination, api_key):
    response = requests.get(
        "https://restapi.amap.com/v3/direction/walking",
        params={"key": api_key, "origin": origin, "destination": destination, "output": "JSON"},
        timeout=(8, 25),
    )
    response.raise_for_status()
    payload = response.json()
    paths = ((payload.get("route") or {}).get("paths") or [])
    if payload.get("status") != "1" or not paths:
        return {"status": "unavailable", "mode": "walking", "error": payload.get("info") or payload.get("infocode") or "高德未返回步行路线"}
    path = paths[0]
    return {
        "status": "success",
        "mode": "walking",
        "distance_m": path.get("distance", ""),
        "duration_seconds": path.get("duration", ""),
        "polyline": _route_polyline(path),
        "steps": _amap_path_steps(path, "walking"),
    }


def amap_bicycling_route(origin, destination, api_key):
    response = requests.get(
        "https://restapi.amap.com/v4/direction/bicycling",
        params={"key": api_key, "origin": origin, "destination": destination, "output": "JSON"},
        timeout=(8, 25),
    )
    response.raise_for_status()
    payload = response.json()
    paths = (((payload.get("data") or {}).get("paths")) or [])
    if str(payload.get("errcode", "0")) != "0" or not paths:
        return {"status": "unavailable", "mode": "bicycling", "error": payload.get("errmsg") or "高德未返回骑行路线"}
    path = paths[0]
    return {
        "status": "success",
        "mode": "bicycling",
        "distance_m": path.get("distance", ""),
        "duration_seconds": path.get("duration", ""),
        "polyline": _route_polyline(path),
        "steps": _amap_path_steps(path, "bicycling"),
    }


def amap_transit_route(origin, destination, city, cityd, api_key):
    if not city:
        return {"status": "unavailable", "mode": "transit", "error": "缺少公交查询城市"}
    response = requests.get(
        "https://restapi.amap.com/v3/direction/transit/integrated",
        params={"key": api_key, "origin": origin, "destination": destination, "city": city, "cityd": cityd or city, "strategy": 0, "extensions": "all", "output": "JSON", "multipath": 1},
        timeout=(8, 30),
    )
    response.raise_for_status()
    payload = response.json()
    transits = ((payload.get("route") or {}).get("transits") or [])
    if payload.get("status") != "1" or not transits:
        return {"status": "unavailable", "mode": "transit", "error": payload.get("info") or payload.get("infocode") or "高德未返回公交路线"}
    transit = transits[0]
    steps = []
    polyline = []
    for segment in transit.get("segments") or []:
        walking = segment.get("walking") or {}
        if walking:
            wsteps = walking.get("steps") or []
            instruction = "步行约 " + str(round(float(walking.get("distance") or 0))) + " 米"
            if wsteps:
                instruction = wsteps[0].get("instruction") or instruction
            steps.append({
                "mode": "walking",
                "instruction": instruction,
                "distance_m": walking.get("distance") or "",
                "duration_s": walking.get("duration") or "",
                "polyline": _route_polyline(walking),
            })
            for s in wsteps:
                for coord in str(s.get("polyline") or "").split(";"):
                    if coord: polyline.append(coord)
        bus = segment.get("bus") or {}
        for line in bus.get("buslines") or []:
            line_name = str(line.get("name") or "公交")
            line_type = str(line.get("type") or "")
            # 高德把地铁、轻轨、轨道交通都放在 buslines 里；重庆常返回“轨道交通”。
            rail_words = ("地铁", "轨道交通", "轻轨", "单轨", "metro", "subway")
            is_subway = any(word in line_name.lower() for word in rail_words) or any(
                word in line_type.lower() for word in rail_words
            )
            steps.append({
                "mode": "subway" if is_subway else "bus",
                "line_kind": "轨道交通" if is_subway else "公交",
                "instruction": ("乘坐" if is_subway else "乘坐 ") + line_name + "，从 " + str((line.get("departure_stop") or {}).get("name") or "") + " 到 " + str((line.get("arrival_stop") or {}).get("name") or "") + (("（" + str(line.get("via_num") or "") + " 站）") if line.get("via_num") else ""),
                "line": line.get("name") or "",
                "from": (line.get("departure_stop") or {}).get("name") or "",
                "to": (line.get("arrival_stop") or {}).get("name") or "",
                "distance_m": line.get("distance") or "",
                "duration_s": line.get("duration") or "",
                "polyline": line.get("polyline") or "",
            })
            for coord in str(line.get("polyline") or "").split(";"):
                if coord: polyline.append(coord)
        railway = segment.get("railway") or {}
        if railway and (railway.get("name") or (railway.get("departure_stop") or {}).get("name") or (railway.get("arrival_stop") or {}).get("name")):
            steps.append({
                "mode": "railway",
                "instruction": "乘坐 " + str(railway.get("name") or "铁路") + "，从 " + str((railway.get("departure_stop") or {}).get("name") or "") + " 到 " + str((railway.get("arrival_stop") or {}).get("name") or ""),
                "line": railway.get("name") or "",
                "distance_m": railway.get("distance") or "",
                "duration_s": railway.get("time") or "",
                "polyline": railway.get("polyline") or "",
            })
    subway_n = sum(1 for s in steps if s.get("mode") == "subway")
    bus_n = sum(1 for s in steps if s.get("mode") == "bus")
    return {
        "status": "success",
        "mode": "transit",
        "subway_count": subway_n,
        "bus_count": bus_n,
        "distance_m": transit.get("distance", ""),
        "duration_seconds": transit.get("duration", ""),
        # 高德公交方案价格字段为 cost；旧版/部分接口可能返回 fare，两者兼容。
        "fare_yuan": transit.get("cost") or transit.get("fare") or "",
        "transfers": transit.get("transfer_count", ""),
        "polyline": ";".join(dict.fromkeys(polyline)),
        "steps": steps,
    }


def build_point_routes(plan, api_key):
    """Route adjacent itinerary stops and station/hotel/activity links through Amap."""
    if not api_key:
        return [], {"status": "not_configured", "message": "在项目 .env 添加 AMAP_WEB_KEY 后，才可查询每日逐段路线。"}

    summary = plan.get("trip_summary") or {}
    destination_city = str(summary.get("destination_city") or "").strip()
    origin_city = str(summary.get("origin_city") or "").strip()
    days = plan.get("itinerary") if isinstance(plan.get("itinerary"), list) else []
    hotels = plan.get("hotel_candidates") if isinstance(plan.get("hotel_candidates"), list) else []
    transport = plan.get("intercity_transport") if isinstance(plan.get("intercity_transport"), list) else []
    pairs = []

    def add_pair(day, phase, from_name, from_address, from_city, to_name, to_address, to_city):
        if not from_address or not to_address:
            return
        pairs.append({"day": day, "phase": phase, "from": from_name, "from_address": from_address, "from_city": from_city, "to": to_name, "to_address": to_address, "to_city": to_city})

    for day in days:
        stops = [s for s in (day.get("stops") or []) if isinstance(s, dict) and (s.get("name") or s.get("address"))]
        for previous, current in zip(stops, stops[1:]):
            add_pair(day.get("day"), "每日景点/餐饮之间", previous.get("name", ""), f"{previous.get('name', '')} {previous.get('address', '')}".strip(), destination_city, current.get("name", ""), f"{current.get('name', '')} {current.get('address', '')}".strip(), destination_city)

    outbound = next((t for t in transport if origin_city and origin_city in str(t.get("departure_station", "")) and destination_city in str(t.get("arrival_station", ""))), None)
    inbound = next((t for t in transport if destination_city and destination_city in str(t.get("departure_station", "")) and origin_city in str(t.get("arrival_station", ""))), None)
    first_day_stops = [s for s in (days[0].get("stops", []) if days else []) if isinstance(s, dict) and (s.get("name") or s.get("address"))]
    last_day_stops = [s for s in (days[-1].get("stops", []) if days else []) if isinstance(s, dict) and (s.get("name") or s.get("address"))]
    arrival_station = str((outbound or {}).get("arrival_station") or "").strip()
    departure_station = str((inbound or {}).get("departure_station") or "").strip()
    for hotel in hotels[:3]:
        hotel_name = str(hotel.get("name") or "").strip()
        hotel_address = f"{hotel_name} {hotel.get('address', '')}".strip()
        if arrival_station:
            add_pair(1, "抵达车站到酒店候选", arrival_station, arrival_station, destination_city, hotel_name, hotel_address, destination_city)
        for day in days:
            day_stops = [s for s in (day.get("stops") or []) if isinstance(s, dict) and (s.get("name") or s.get("address"))]
            if day_stops:
                first_stop = day_stops[0]
                add_pair(day.get("day"), "酒店候选到当天首个安排", hotel_name, hotel_address, destination_city, first_stop.get("name", ""), f"{first_stop.get('name', '')} {first_stop.get('address', '')}".strip(), destination_city)
        if departure_station and last_day_stops:
            last_stop = last_day_stops[-1]
            add_pair(days[-1].get("day"), "末段安排到返程车站", last_stop.get("name", ""), f"{last_stop.get('name', '')} {last_stop.get('address', '')}".strip(), destination_city, departure_station, departure_station, destination_city)

    unique_addresses = {}
    for pair in pairs:
        for side in ("from", "to"):
            key = (pair[f"{side}_city"], pair[f"{side}_address"])
            unique_addresses.setdefault(key, None)
    with ThreadPoolExecutor(max_workers=5) as pool:
        futures = {pool.submit(amap_geocode, city, address, api_key): (city, address) for city, address in unique_addresses}
        for future in as_completed(futures):
            key = futures[future]
            try:
                unique_addresses[key] = future.result()
            except Exception as exc:
                unique_addresses[key] = ("", str(exc)[:300])

    for pair in pairs:
        pair["from_location"], from_error = unique_addresses[(pair["from_city"], pair["from_address"])]
        pair["to_location"], to_error = unique_addresses[(pair["to_city"], pair["to_address"])]
        pair["status"] = "pending"
        pair["error"] = from_error or to_error

    with ThreadPoolExecutor(max_workers=5) as pool:
        futures = {}
        for index, pair in enumerate(pairs):
            if pair["from_location"] and pair["to_location"]:
                futures[pool.submit(amap_driving_route, pair["from_location"], pair["to_location"], api_key)] = index
        for future in as_completed(futures):
            index = futures[future]
            try:
                pairs[index].update(future.result())
            except Exception as exc:
                pairs[index].update({"status": "unavailable", "error": str(exc)[:300]})

    return pairs, {"status": "complete", "requested": len(pairs), "returned": sum(1 for p in pairs if p.get("status") == "success")}



def _dp_norm(value):
    return re.sub(r"[\s·,，、()（）\[\]【】#>*`|｜+\-—:：；;'\"“”‘’<>]", "", str(value or "")).lower()


def _dp_clean(text):
    text = str(text or "")
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    text = text.replace("**", "").replace("`", "")
    text = re.sub(r"^[\s>\-*+]+", "", text)
    return text.strip()


def _dp_type(text):
    if re.search(r"早餐|午餐|晚餐|下午茶|夜宵|餐厅|小吃|美食|咖啡|冰吧|傣味|手抓饭|夜市", text):
        return "美食"
    if re.search(r"酒店|客栈|民宿|住宿|宾馆", text):
        return "酒店"
    if re.search(r"站|车次|动车|火车|高铁|返程|去程|航班|机场|\b[DCTG]\d+", text, re.I):
        return "交通"
    return "景点"


def _dp_time(text):
    m = re.search(r"(\d{1,2}:\d{2})", text)
    if m:
        return m.group(1)
    m = re.search(r"上午|下午|晚上|清晨|早间|午后|傍晚", text)
    return m.group(0) if m else ""


def _dp_extract_name(text):
    text = str(text or "")
    bolds = [b.strip() for b in re.findall(r"\*\*(.+?)\*\*", text) if b.strip()]
    for b in bolds:
        clean = _dp_clean(b)
        if len(clean) >= 2 and not re.fullmatch(r"[¥￥\d.,\s]+", clean):
            clean = re.sub(r"[，,].*$", "", clean).strip()
            return clean[:80]
    clean = _dp_clean(text)
    clean = re.sub(r"^[：:]\s*", "", clean)
    return clean[:80]


def _dp_extract_address(text):
    m = re.search(r"[（(]([^）)]{2,80})[）)]", str(text or ""))
    if not m:
        return ""
    address = m.group(1).strip()
    if address.startswith(("来源", "美团", "高德", "备注", "依据")):
        return ""
    return address


def _dp_table(section_lines):
    rows, i = [], 0
    while i < len(section_lines):
        line = section_lines[i].strip()
        if line.startswith("|") and i + 1 < len(section_lines) and re.match(r"^\s*\|?[\s:|-]+\|?\s*$", section_lines[i + 1].strip()):
            header = [c.strip() for c in line.strip("|").split("|")]
            data = []
            i += 2
            while i < len(section_lines) and section_lines[i].strip().startswith("|"):
                cells = [c.strip() for c in section_lines[i].strip().strip("|").split("|")]
                if any(cells):
                    data.append(cells)
                i += 1
            rows.append((header, data))
            continue
        i += 1
    return rows


def _dp_section(lines, keyword):
    start = None
    for i, line in enumerate(lines):
        if re.match(r"^#{2,3}\s", line) and keyword in line:
            start = i + 1
            break
    if start is None:
        return []
    out = []
    for line in lines[start:]:
        if re.match(r"^##\s", line):
            break
        out.append(line)
    return out


def _dp_poi_index(outputs):
    index = []
    seen = set()
    for point in outputs.get("map_points") or []:
        if not isinstance(point, dict):
            continue
        name = str(point.get("name") or "").strip()
        key = _dp_norm(name)
        if not key or key in seen:
            continue
        seen.add(key)
        index.append({
            "key": key,
            "name": name,
            "address": point.get("address") or "",
            "rating": point.get("rating") or "",
            "price": point.get("price") or "",
            "photos": [p for p in (point.get("photos") or []) if isinstance(p, dict) and p.get("url")],
            "location": point.get("location"),
            "kind": point.get("kind") or "",
        })
    return index


def _dp_find_poi(name, index):
    key = _dp_norm(name)
    if not key:
        return None
    for poi in index:
        if poi["key"] == key:
            return poi
    best = None
    for poi in index:
        pk = poi["key"]
        if len(key) >= 4 and (key in pk or pk in key):
            if best is None or len(pk) > len(best["key"]):
                best = poi
    if best:
        return best
    short = key[:4]
    if len(short) >= 4:
        for poi in index:
            if poi["key"].startswith(short):
                return poi
    return None


def _dp_enrich(item, index):
    poi = _dp_find_poi(item.get("name"), index)
    if not poi:
        return item
    if not item.get("address"):
        item["address"] = poi.get("address") or ""
    if not item.get("rating"):
        item["rating"] = poi.get("rating") or ""
    if not item.get("price"):
        item["price"] = poi.get("price") or ""
    if not item.get("photos"):
        item["photos"] = poi.get("photos") or []
    if not item.get("location"):
        item["location"] = poi.get("location")
    return item


def _dp_stop(name, kind, time_slot="", address="", price="", rating="", description="", source="行程"):
    return {
        "name": name.strip(),
        "type": kind,
        "time_slot": time_slot,
        "address": address.strip(),
        "price": price.strip(),
        "rating": rating.strip(),
        "description": description.strip(),
        "source": source,
        "photos": [],
        "location": None,
        "link": "",
    }


def _dp_transport_stops(raw):
    text = _dp_clean(raw)
    m = re.search(r"([A-Z]\d{2,5})\s*([\u4e00-\u9fa5]{2,8})\s*(\d{1,2}:\d{2})\s*[→\-—]\s*([\u4e00-\u9fa5]{2,8})\s*(\d{1,2}:\d{2})", text)
    if not m:
        return []
    train, dep, dep_time, arr, arr_time = m.groups()
    dep = dep if dep.endswith("站") else dep + "站"
    arr = arr if arr.endswith("站") else arr + "站"
    return [
        _dp_stop(dep, "交通", dep_time, "", "", "", train + " 出发", "行程"),
        _dp_stop(arr, "交通", arr_time, "", "", "", train + " 到达", "行程"),
    ]


def _dp_parse_markdown(md, outputs, origin="", destination="", start_date="", travel_days="", companions=""):
    lines = str(md or "").replace("\r", "").split("\n")
    day_starts = []
    for i, line in enumerate(lines):
        m = re.match(r"^#{2,4}\s*(?:Day\s*(\d+)|D\s*(\d+)|第\s*(\d+)\s*天)(.*)$", line, re.I)
        if m:
            num = int(m.group(1) or m.group(2) or m.group(3))
            heading = _dp_clean(m.group(4))
            date = ""
            dm = re.search(r"(\d{1,2}[./-]\d{1,2})", heading)
            if dm:
                date = dm.group(1)
            for _ in range(2):
                heading = re.sub(r"^\d{1,2}[./-]\d{1,2}[（(][^）)]*[）)]\s*", "", heading)
                heading = re.sub(r"^\d{1,2}[./-]\d{1,2}\s*[·:：-]*\s*", "", heading)
            heading = re.sub(r"^[（(][^）)]*[）)]\s*", "", heading).strip()
            day_starts.append((i, num, date, heading))
    days = []
    for pos, (line_no, num, date, heading) in enumerate(day_starts):
        end = day_starts[pos + 1][0] if pos + 1 < len(day_starts) else len(lines)
        section = lines[line_no + 1:end]
        # stop at next top-level section
        clean_section = []
        for line in section:
            if re.match(r"^##\s", line):
                break
            clean_section.append(line)
        day = {"day": num, "date": date, "title": heading, "stops": [], "notes": []}
        tables = _dp_table(clean_section)
        table_line_numbers = set()
        for header, rows in tables:
            for row in rows:
                joined = " ".join(row)
                if not joined.strip():
                    continue
                cells = {header[i] if i < len(header) else str(i): row[i] if i < len(row) else "" for i in range(max(len(header), len(row)))}
                time_cell = next((v for k, v in cells.items() if "时间" in k), "")
                place_cell = next((v for k, v in cells.items() if "地点" in k or "景点" in k or "名称" in k), row[1] if len(row) > 1 else row[0])
                price_cell = next((v for k, v in cells.items() if "门票" in k or "价格" in k or "预算" in k), "")
                note_cell = next((v for k, v in cells.items() if "依据" in k or "备注" in k), "")
                name = _dp_extract_name(place_cell)
                if not name or name in ("地点", "景点", "名称"):
                    continue
                kind = _dp_type(joined)
                if kind == "交通" and "站" not in joined and not re.search(r"[DCTG]\d+", joined, re.I):
                    kind = "景点"
                stop = _dp_stop(name, kind, _dp_time(time_cell), _dp_extract_address(place_cell), _dp_clean(price_cell), "", _dp_clean(note_cell), "行程")
                day["stops"].append(stop)
        cur_slot = ""
        for line in clean_section:
            hm = re.match(r"^\s*(?:[-*]\s*)?\*\*(上午|中午|下午|傍晚|晚上|夜间|凌晨|早晨)", line)
            if hm:
                cur_slot = hm.group(1)
            if not re.match(r"^\s*[-*]\s+|^\s*\d+\.\s+", line):
                continue
            raw = re.sub(r"^\s*(?:[-*]|\d+\.)\s+", "", line).strip()
            if not raw:
                continue
            # 时间区间写法：- 15:30–17:00 人民解放纪念碑、解放碑商圈。
            tr = re.match(r"^(\d{1,2}[:：]\d{2})\s*[–\-—~至]\s*\d{1,2}[:：]\d{2}\s*(.+)$", raw)
            if tr:
                slot0, body = tr.group(1), tr.group(2).strip()
                nm = re.split(r"[，,。；;、/（(]|\s{2,}", body)[0].strip()
                nm = re.sub(r"^\*\*|\*\*$", "", nm).strip()
                nm = re.sub(r"^(?:早餐|午餐|晚餐|宵夜|早饭|午饭|晚饭)\s*[：:]", "", nm).strip()
                nm = re.split(r"\s*[+＋]\s*|\s+或\s+", nm)[0].strip()
                nm = re.sub(r"^(?:到达|前往|回到|入住|退房|地铁|打车|步行|从|乘)", "", nm).strip()
                kd = "交通" if re.search(r"航班|高铁|动车|机场|站|→", body) else _dp_type(body)
                if nm and len(nm) >= 2 and not any(_dp_norm(nm) == _dp_norm(x.get("name")) for x in day["stops"]):
                    day["stops"].append(_dp_stop(nm, kd, slot0, "", "", "", _dp_clean(body)[:240], "行程"))
                continue
            # 餐次写法：- 晚餐：北步园火锅村（总店），建议提前排号。
            mr = re.match(r"^(早餐|午餐|晚餐|宵夜|早饭|午饭|晚饭)\s*[：:]\s*(.+)$", raw)
            if mr:
                body = mr.group(2).strip()
                nm = re.split(r"[，,。；;（(]", body)[0].strip()
                nm = re.sub(r"^\*\*|\*\*$", "", nm).strip()
                nm = re.split(r"\s*[+＋]\s*|\s+或\s+", nm)[0].strip()
                if nm and len(nm) >= 2 and not any(_dp_norm(nm) == _dp_norm(x.get("name")) for x in day["stops"]):
                    day["stops"].append(_dp_stop(nm, "美食", mr.group(1), "", "", "", _dp_clean(body)[:240], "行程"))
                continue
            name = _dp_extract_name(raw)
            if not name:
                continue
            raw_norm = _dp_norm(raw)
            # this bullet describes an already-added stop: append as detail, don't duplicate
            existing = next((x for x in day["stops"] if _dp_norm(x.get("name")) and _dp_norm(name) and _dp_norm(x.get("name")) == _dp_norm(name)), None)
            if existing:
                detail = _dp_clean(raw)
                if detail and detail not in existing.get("description", ""):
                    existing["description"] = (existing.get("description") or "") + ("\n" if existing.get("description") else "") + detail[:300]
                continue
            kind = _dp_type(raw)
            no_bold = not re.search(r"\*\*.+?\*\*", raw)
            if name.startswith(("这是", "该", "此")) or "不确定性" in name or raw.startswith(("提前", "⚠️", "数据", "补充", "备选", "若", "建议", "当天", "注意", "提示", "这是", "早间", "晚间")):
                day["notes"].append(_dp_clean(raw))
                continue
            if no_bold and not re.search(r"[DCTG]\d+", raw, re.I):
                day["notes"].append(_dp_clean(raw))
                continue
            if kind == "交通" and not re.search(r"站|车|航班|D\d+|C\d+|G\d+", raw, re.I):
                day["notes"].append(_dp_clean(raw))
                continue
            if kind == "交通":
                parts = _dp_transport_stops(raw)
                if parts:
                    for part in parts:
                        if not any(_dp_norm(x["name"]) == _dp_norm(part["name"]) for x in day["stops"]):
                            day["stops"].append(part)
                    continue
            stop = _dp_stop(name, kind, _dp_time(raw) or cur_slot, _dp_extract_address(raw), "", "", _dp_clean(raw)[:240], "行程")
            # avoid duplicate stop names within a day
            if any(_dp_norm(x["name"]) == _dp_norm(stop["name"]) or _dp_norm(stop["name"]) in _dp_norm(x["name"]) for x in day["stops"]):
                continue
            day["stops"].append(stop)
        # 地点有时写在加粗小标题里：**下午 · 人民公园 → 宽窄巷子景区（…）**
        # 这类行不会进上面的 bullet 分支，再扫一遍，否则当天会被读成空的
        slot_re = re.compile(r"^\*\*\s*(上午|中午|下午|傍晚|晚上|夜间|凌晨|早晨)\s*[·:：\-]?\s*(.+?)\s*\*\*\s*$")
        for line in clean_section:
            hm = slot_re.match(line.strip())
            if not hm:
                continue
            slot, rest = hm.group(1), hm.group(2)
            rest = re.sub(r"[（(][^）)]*[）)]", "", rest).strip()
            for part in re.split(r"[→\-—+＋]|，|,", rest):
                name = (part or "").strip()
                if not name or len(name) < 2:
                    continue
                if any(w in name for w in ("用餐", "抵达", "安顿", "返程", "自由活动", "休息", "入住", "退房")):
                    continue
                if any(_dp_norm(name) == _dp_norm(x.get("name")) or _dp_norm(name) in _dp_norm(x.get("name")) for x in day["stops"]):
                    continue
                day["stops"].append(_dp_stop(name, _dp_type(name), slot, "", "", "", "", "行程"))
        if day["stops"] or day["notes"]:
            days.append(day)

    # hotel table
    hotels = []
    hotel_section = _dp_section(lines, "住宿")
    for header, rows in _dp_table(hotel_section):
        for row in rows:
            cells = {header[i]: row[i] for i in range(min(len(header), len(row)))}
            name = _dp_extract_name(next((v for k, v in cells.items() if "酒店" in k or "名称" in k), row[0] if row else ""))
            if not name or name in ("酒店", "名称"):
                continue
            hotels.append({
                "name": name,
                "address": _dp_clean(next((v for k, v in cells.items() if "位置" in k or "地址" in k), "")),
                "price": _dp_clean(next((v for k, v in cells.items() if "价" in k or "预算" in k), "")),
                "rating": _dp_clean(next((v for k, v in cells.items() if "评分" in k), "")),
                "description": _dp_clean(next((v for k, v in cells.items() if "备注" in k), "")),
                "source": "行程",
                "photos": [],
                "location": None,
            })

    # food table
    foods = []
    food_section = _dp_section(lines, "餐饮")
    for header, rows in _dp_table(food_section):
        for row in rows:
            cells = {header[i]: row[i] for i in range(min(len(header), len(row)))}
            meal = _dp_clean(next((v for k, v in cells.items() if "餐次" in k), ""))
            name = _dp_extract_name(next((v for k, v in cells.items() if "餐厅" in k or "名称" in k), row[1] if len(row) > 1 else ""))
            if not name or name in ("餐厅", "名称"):
                continue
            day_no = None
            dm = re.search(r"D\s*(\d+)", meal, re.I)
            if dm:
                day_no = int(dm.group(1))
            food = {
                "name": name,
                "type": "美食",
                "time_slot": re.sub(r"D\s*\d+\s*", "", meal).strip() or _dp_time(meal),
                "address": _dp_clean(next((v for k, v in cells.items() if "地址" in k or "时间" in k), "")),
                "price": _dp_clean(next((v for k, v in cells.items() if "人均" in k or "价格" in k), "")),
                "rating": _dp_clean(next((v for k, v in cells.items() if "评分" in k), "")),
                "description": _dp_clean(next((v for k, v in cells.items() if "来源" in k), "")),
                "source": "餐饮候选",
                "photos": [],
                "location": None,
                "day": day_no,
            }
            foods.append(food)

    # assign foods with a day to that day's stops; other foods stay in foods
    for food in foods:
        if food.get("day"):
            day = next((d for d in days if d["day"] == food["day"]), None)
            if day:
                day["stops"].append(food)
    foods = [f for f in foods if not f.get("day")]

    # summary from form
    date_range = ""
    try:
        if start_date:
            from datetime import datetime, timedelta
            n = max(1, int(travel_days or 1))
            end = (datetime.strptime(start_date, "%Y-%m-%d") + timedelta(days=n - 1)).strftime("%Y-%m-%d")
            date_range = f"{start_date} 至 {end}"
    except Exception:
        date_range = start_date
    return {
        "trip_summary": {
            "origin_city": origin,
            "destination_city": destination,
            "date_range": date_range,
            "days": len(days) or int(travel_days or 0) or None,
            "companions": companions,
        },
        "days": days,
        "hotels": hotels,
        "foods": foods,
        "source_format": "markdown",
    }


def _dp_distance_km(a, b):
    try:
        lng1, lat1 = float(a[0]), float(a[1]); lng2, lat2 = float(b[0]), float(b[1])
        from math import radians, sin, cos, asin, sqrt
        dlat = radians(lat2 - lat1); dlng = radians(lng2 - lng1)
        h = sin(dlat / 2) ** 2 + cos(radians(lat1)) * cos(radians(lat2)) * sin(dlng / 2) ** 2
        return 2 * 6371 * asin(sqrt(h))
    except Exception:
        return 99999


def _dp_geocode_missing(data, origin, destination, api_key):
    if not api_key:
        return
    calls = 0
    anchors = []
    for day in data.get("days", []):
        for stop in day.get("stops", []):
            if stop.get("location") and stop.get("type") != "交通":
                anchors.append(stop["location"])
    for hotel in data.get("hotels", []):
        if hotel.get("location"):
            anchors.append(hotel["location"])

    def fill(item, default_city):
        nonlocal calls
        if calls >= 10 or item.get("location"):
            return
        city = default_city or destination or origin
        address = str(item.get("address") or "").strip()
        if item.get("type") == "交通":
            text = str(item.get("name") or "")
            for token in ("成都南", "成都东", "成都", "勐腊", "景洪", "西双版纳"):
                if token in text:
                    city = destination if token in ("勐腊", "景洪", "西双版纳") else (origin or city)
                    address = token + "站"
                    break
        if not address:
            address = str(item.get("name") or "").strip()
        if not address:
            return
        calls += 1
        try:
            loc, _ = amap_geocode(city, address, api_key)
            if loc and "," in loc:
                lng, lat = [float(x) for x in loc.split(",", 1)]
                if item.get("type") == "交通":
                    item["location"] = [lng, lat]
                elif 90 > lat > -90 and 70 < lng < 140:
                    # reject geocodes that land hundreds of km away from the
                    # destination anchors (e.g. a hotel name matching another city)
                    if not anchors or min(_dp_distance_km([lng, lat], a) for a in anchors) < 300:
                        item["location"] = [lng, lat]
        except Exception:
            return

    for day in data.get("days", []):
        for stop in day.get("stops", []):
            fill(stop, destination)
    for hotel in data.get("hotels", []):
        fill(hotel, destination)
    for food in data.get("foods", []):
        fill(food, destination)


def _dp_photo_pools(outputs):
    """Collect real Amap photos per kind so Meituan-only places can borrow one."""
    pools = {"景点": [], "美食": [], "酒店": [], "交通": []}
    for point in outputs.get("map_points") or []:
        if not isinstance(point, dict):
            continue
        photos = [p for p in (point.get("photos") or []) if isinstance(p, dict) and p.get("url")]
        if not photos:
            continue
        kind = str(point.get("kind") or "")
        if kind not in pools:
            continue
        pools[kind].extend(photos[:2])
    for key in pools:
        # stable order so results are reproducible
        seen, unique = set(), []
        for photo in pools[key]:
            url = photo.get("url")
            if url and url not in seen:
                seen.add(url)
                unique.append(photo)
        pools[key] = unique
    return pools


def _dp_kind_of(item):
    text = str(item.get("type") or "")
    name = str(item.get("name") or "")
    if re.search(r"美食|餐|小吃|夜市|米线|火锅|烧烤|冰吧|手抓饭", text + name):
        return "美食"
    if re.search(r"酒店|住宿|客栈|民宿|宾馆", text + name):
        return "酒店"
    if re.search(r"交通|站|车", text):
        return "交通"
    return "景点"


def attach_similar_photos(data, outputs):
    """Give Meituan-only places a same-city, same-kind reference photo.

    Meituan returns no image files, only links to its app. Borrowing a real
    photo of the same kind in the same city keeps the card visual honest as
    long as it is labelled as a reference, not the actual shop.
    """
    pools = _dp_photo_pools(outputs)
    cursors = {key: 0 for key in pools}

    def pick(item):
        if item.get("photos"):
            return
        kind = _dp_kind_of(item)
        pool = pools.get(kind) or []
        if not pool:
            return
        photo = pool[cursors[kind] % len(pool)]
        cursors[kind] += 1
        item["photos"] = [{
            "url": photo.get("url"),
            "title": photo.get("title") or "",
            "source": "amap",
            "reference": True,
            "label": "同类参考图",
        }]

    for day in data.get("days") or []:
        for stop in day.get("stops") or []:
            pick(stop)
    for hotel in data.get("hotels") or []:
        pick(hotel)
    for food in data.get("foods") or []:
        pick(food)


CLOTHING_BANDS = [
    (28, "短袖、短裤，穿透气衣物"),
    (22, "短袖或薄长袖"),
    (16, "薄长袖 + 薄外套"),
    (10, "外套 + 长裤，早晚加件毛衣"),
    (3, "厚外套/羽绒服，注意保暖"),
    (-99, "羽绒服 + 保暖内衣"),
]


def weather_day_tips(day):
    """Derive clothing / sunscreen / umbrella advice from one weather day."""
    tips = []
    try:
        tmax = float(day.get("temp_max"))
    except (TypeError, ValueError):
        tmax = None
    try:
        tmin = float(day.get("temp_min"))
    except (TypeError, ValueError):
        tmin = None
    text = str(day.get("text_day") or "") + str(day.get("text_night") or "")
    if tmax is not None:
        band = next(label for limit, label in CLOTHING_BANDS if tmax >= limit)
        if tmin is not None and tmax - tmin >= 10:
            band += "，早晚温差大，带一件可脱的外套"
        tips.append("穿衣：" + band)

    uv = str(day.get("uv") or "")
    cloud = day.get("cloud")
    try:
        cloud_val = float(cloud)
    except (TypeError, ValueError):
        cloud_val = 60.0
    uv_num = None
    m = re.search(r"\d+", uv)
    if m:
        uv_num = int(m.group(0))
    if "雨" not in text and (uv_num is not None and uv_num >= 6 or uv_num is None and cloud_val <= 40):
        tips.append("防晒：需要，紫外线偏强" if (uv_num is None or uv_num >= 6) else "防晒：建议涂防晒")
    elif uv_num is not None and uv_num <= 2:
        tips.append("防晒：不需要，紫外线弱")
    else:
        tips.append("防晒：轻微，长时间户外再补涂")

    try:
        pop = float(day.get("pop") or 0)
    except (TypeError, ValueError):
        pop = 0.0
    if any(k in text for k in ("雨", "雪", "雷")):
        tips.append("带伞：要带，当天有降水")
    elif pop >= 40:
        tips.append("带伞：建议带，降水概率较高")
    elif pop >= 20:
        tips.append("带伞：可带折叠伞")
    else:
        tips.append("带伞：不需要")
    return tips


def _cards_weather(cards):
    """从 v2 cards 信封的 weather 分组里取天气块；没有则返回 None。"""
    if not isinstance(cards, dict):
        return None
    for block in cards.get("cards") or []:
        if isinstance(block, dict) and block.get("type") == "weather":
            data = block.get("data")
            if isinstance(data, dict):
                return data
    return None


def compact_weather(weather):
    """Trim the weather block to short, scannable advice."""
    if not isinstance(weather, dict) or not weather.get("available"):
        return weather
    for day in weather.get("days") or []:
        day["tips"] = weather_day_tips(day)
    verdict = weather.get("trip_verdict") or {}
    days = weather.get("days") or []
    lines = []
    if days:
        first = days[0]
        lines.append("%s %s，%s~%s℃。" % (first.get("date"), first.get("text_day"),
                                          first.get("temp_min"), first.get("temp_max")))
        star = (first.get("stargazing") or {}).get("level")
        if star:
            lines.append("观星：%s。" % star)
        sun = (first.get("sunrise_view") or {}).get("level")
        if sun:
            lines.append("日出：%s。" % sun)
    if verdict.get("level") and verdict.get("level") != "很好":
        lines.append("整体：%s。" % verdict.get("level"))
    best = (weather.get("recommendation") or {}).get("best") or []
    if best:
        lines.append("替代日期：" + "、".join(b.get("date") for b in best[:3]) + "。")
    weather["advice_compact"] = lines[:5]
    return weather


def build_display_plan(outputs, plan, origin="", destination="", start_date="", travel_days="", companions=""):
    index = _dp_poi_index(outputs)
    if not isinstance(plan, dict):
        data = _dp_parse_markdown(outputs.get("itinerary_json") or outputs.get("itinerary_json_raw") or outputs.get("itinerary_text") or "", outputs, origin, destination, start_date, travel_days, companions)
    else:
        summary = plan.get("trip_summary") or {}
        days = []
        for raw_day in plan.get("itinerary") or []:
            if not isinstance(raw_day, dict):
                continue
            day = {"day": raw_day.get("day"), "date": raw_day.get("date") or "", "title": raw_day.get("route_summary") or "", "stops": [], "notes": []}
            for raw_stop in raw_day.get("stops") or []:
                if not isinstance(raw_stop, dict):
                    continue
                kind = str(raw_stop.get("type") or "景点")
                stop = _dp_stop(
                    str(raw_stop.get("name") or ""),
                    kind,
                    str(raw_stop.get("time_slot") or ""),
                    str(raw_stop.get("address") or ""),
                    str(raw_stop.get("price_or_budget") or raw_stop.get("price") or ""),
                    str(raw_stop.get("rating") or ""),
                    str(raw_stop.get("description") or ""),
                    str(raw_stop.get("source") or "行程"),
                )
                if isinstance(raw_stop.get("photos"), list):
                    stop["photos"] = [p for p in raw_stop["photos"] if isinstance(p, dict) and p.get("url")]
                if isinstance(raw_stop.get("location"), list) and len(raw_stop["location"]) == 2:
                    stop["location"] = raw_stop["location"]
                link = str(raw_stop.get("link") or "").strip()
                if link.startswith("http"):
                    stop["link"] = link
                day["stops"].append(stop)
            days.append(day)
        hotels = []
        for raw in plan.get("hotel_candidates") or []:
            if not isinstance(raw, dict):
                continue
            photos = [p for p in (raw.get("photos") or []) if isinstance(p, dict) and p.get("url")]
            gallery = [str(u).strip() for u in (raw.get("images") or []) if str(u).strip()]
            image = str(raw.get("image") or "").strip()
            urls = []
            if image:
                urls.append(image)
            for u in gallery:
                if u not in urls:
                    urls.append(u)
            for u in reversed(urls):
                if not any(p.get("url") == u for p in photos):
                    photos.insert(0, {"url": u, "source": "rollinggo"})
            location = raw.get("location") if isinstance(raw.get("location"), list) else None
            if not location:
                try:
                    location = [float(raw.get("lng")), float(raw.get("lat"))]
                except (TypeError, ValueError):
                    location = None
            tags = [str(t) for t in (raw.get("tags") or []) if t][:4]
            hotels.append({
                "name": str(raw.get("name") or ""),
                "address": str(raw.get("address") or ""),
                "price": str(raw.get("price") or ""),
                "price_note": str(raw.get("price_note") or ""),
                "rating": str(raw.get("rating") or ""),
                "star": str(raw.get("star") or ""),
                "brand": str(raw.get("brand") or ""),
                "distance": str(raw.get("distance") or ""),
                "tags": tags,
                "booking_url": str(raw.get("booking_url") or ""),
                "intro": str(raw.get("intro") or ""),
                "description": str(raw.get("intro") or raw.get("verification_note") or ""),
                "source": str(raw.get("source") or "RollingGo"),
                "photos": photos,
                "location": location,
            })
        data = {
            "trip_summary": {
                "origin_city": summary.get("origin_city") or origin,
                "destination_city": summary.get("destination_city") or destination,
                "date_range": summary.get("date_range") or start_date,
                "days": summary.get("days") or len(days),
                "companions": summary.get("companions") or companions,
            },
            "days": days,
            "hotels": hotels,
            "foods": [],
            "source_format": "json",
        }

    for day in data.get("days", []):
        slot_order = {"凌晨": 0, "早晨": 1, "上午": 1.5, "中午": 2, "下午": 3, "傍晚": 4, "晚上": 5, "夜间": 6}
        try:
            day["stops"].sort(key=lambda s: slot_order.get(str(s.get("time_slot") or ""), 3.5))
        except Exception:
            pass
        # 一条里写了多个地点（A → B、A + B、A 或 B）时拆开
        expanded, seen_names = [], set()
        for st in day.get("stops", []):
            nm = re.sub(r"^\*\*|\*\*$", "", str(st.get("name") or "")).strip()
            parts = [p.strip() for p in re.split(r"→|\s*[+＋]\s*|或", nm) if p.strip()]
            for part in (parts or [nm]):
                key = _dp_norm(part)
                if not key or key in seen_names:
                    continue
                seen_names.add(key)
                clone = dict(st)
                clone["name"] = part
                expanded.append(clone)
        day["stops"] = expanded
        for stop in day.get("stops", []):
            _dp_enrich(stop, index)
            # clean empty transport names
        day["stops"] = [s for s in day["stops"] if s.get("name") and _dp_norm(s["name"]) not in ("nam", "none")]
    try:
        intercity = parse_jsonish(outputs.get("intercity_json"))
    except Exception:
        intercity = None
    if isinstance(intercity, str):
        intercity = parse_jsonish(intercity)
    if isinstance(intercity, dict) and intercity.get("items"):
        data["intercity"] = intercity["items"]
    data["hotels"] = [_dp_enrich(h, index) for h in data.get("hotels", []) if h.get("name")]
    data["foods"] = [_dp_enrich(f, index) for f in data.get("foods", []) if f.get("name")]
    attach_similar_photos(data, outputs)
    weather = parse_jsonish(outputs.get("weather_json"))
    if not (isinstance(weather, dict) and weather.get("available")):
        cards_weather = _cards_weather(outputs.get("cards"))
        if isinstance(cards_weather, dict):
            weather = cards_weather
    if isinstance(weather, dict) and weather.get("available"):
        if isinstance(plan, dict) and plan.get("weather_advice"):
            weather["llm_advice"] = str(plan.get("weather_advice"))[:800]
        data["weather"] = weather
    elif isinstance(weather, dict):
        data["weather"] = {"available": False, "reason": weather.get("reason") or "天气数据不可用"}
    if isinstance(data.get("weather"), dict):
        data["weather"] = compact_weather(data["weather"])
    data["trips_days"] = len(data.get("days", []))
    _dp_geocode_missing(data, origin, destination, os.getenv("AMAP_WEB_KEY", "").strip())
    return data

@app.post("/api/travel-plan")
def travel_plan():
    """Web bridge: send travel inputs to the Dify workflow, which queries Meituan and Amap."""

    form = request.get_json(silent=True) or {}
    origin = str(form.get("origin_city", "")).strip()
    destination = str(form.get("destination_city", "")).strip()
    start_date = str(form.get("start_date", "")).strip()
    if not origin or not destination or not start_date:
        return jsonify({"error": "请填写出发城市、目的地城市和出发日期。"}), 400

    if not rate_limit_ok():
        return jsonify({
            "error": "请求过于频繁",
            "hint": "每个 IP 每小时可生成 %d 次行程，请稍后再试。" % RATE_LIMIT_PER_HOUR,
        }), 429

    cache_key = _cache_key({
        "o": origin, "d": destination, "s": start_date,
        "n": str(form.get("travel_days", "")), "c": str(form.get("companions", "")),
        "m": str(form.get("must_visit", "")), "b": str(form.get("budget", "")),
        "p": str(form.get("pace", "")), "w": str(form.get("walking_tolerance", "")),
        "t": str(form.get("need_transport", "")) + "/" + str(form.get("transport_scope", "")),
        "v": "cards-v2",
    })
    cached = cache_read(cache_key)
    if cached:
        response = jsonify(cached)
        response.headers["X-Travel-Cache"] = "hit"
        return response

    if not _TRAVEL_SLOTS.acquire(timeout=TRAVEL_QUEUE_WAIT):
        return jsonify({
            "error": "当前生成任务较多",
            "hint": "同时最多处理 %d 个行程，请等十几秒后重试。" % TRAVEL_MAX_CONCURRENT,
        }), 429
    try:
        result = _run_travel_plan(origin, destination, start_date, form)
    finally:
        _TRAVEL_SLOTS.release()

    if isinstance(result, tuple) and len(result) == 2:
        payload, status = result
    else:
        payload, status = result, 200
    if status == 200 and isinstance(payload, dict):
        cache_write(cache_key, payload)
    response = jsonify(payload)
    response.headers["X-Travel-Cache"] = "miss"
    return response, status

def _run_travel_plan(origin, destination, start_date, form, progress=None):
    """Run the Dify workflow for one request and return (payload, status)."""
    base_url = os.getenv("DIFY_BASE_URL", "").strip().rstrip("/")
    api_key = os.getenv("TRAVEL_DIFY_API_KEY", "").strip()
    if not base_url or not api_key:
        return {
            "error": "旅行工作流尚未配置 API 密钥。先在 Dify 发布你检查后的旅行工作流，再把该应用的 API 密钥填入 .env 的 TRAVEL_DIFY_API_KEY。"
        }, 400

    # Meituan travel queries now run inside the Dify workflow (5 HTTP nodes).
    # Flask no longer shells out to mttravel, so the web app has no local CLI
    # dependency and can be deployed without the Mac.
    meituan_result = "{}"
    meituan_categories = {}
    meituan_original_bytes = 0
    meituan_sent_bytes = 0

    walking_tolerance = str(form.get("walking_tolerance", "")).strip()
    if not walking_tolerance:
        # Dify select inputs reject empty strings even when the field is marked optional.
        walking_tolerance = "适中"
    elif walking_tolerance not in {"少走路", "适中", "可以多走"}:
        return ({"error": "走路接受度选项无效，请选择少走路、适中或可以多走。"}), 400
    pace = str(form.get("pace", "")).strip() or "适中"
    if pace not in {"轻松", "适中", "紧凑"}:
        return ({"error": "旅行节奏选项无效，请选择轻松、适中或紧凑。"}), 400
    # 交通开关：先问要不要查车次航班，再问去程/返程/往返，避免浪费 MCP 额度。
    need_transport = str(form.get("need_transport", "")).strip() or "不需要"
    if need_transport not in {"需要", "不需要"}:
        need_transport = "不需要"
    transport_scope = str(form.get("transport_scope", "")).strip() or "往返"
    if transport_scope not in {"去程", "返程", "往返"}:
        transport_scope = "往返"

    inputs = {
        "origin_city": origin,
        "destination_city": destination,
        "start_date": start_date,
        "travel_days": str(form.get("travel_days", "")).strip(),
        "companions": str(form.get("companions", "")).strip(),
        "must_visit": str(form.get("must_visit", "")).strip(),
        "walking_tolerance": walking_tolerance,
        "budget": str(form.get("budget", "")).strip(),
        "pace": pace,
        # 新版工作流先问「是否需要城际交通」，再按去/回/往返查询，用来省 MCP 额度。
        "need_transport": need_transport,
        "transport_scope": transport_scope,
        # Kept for backward compatibility with the start-node schema; the
        # workflow now queries Meituan directly and ignores this value.
        "meituan_result": meituan_result,
    }
    try:
        response = requests.post(
            base_url + "/workflows/run",
            headers={"Authorization": "Bearer " + api_key, "Content-Type": "application/json"},
            json={"inputs": inputs, "response_mode": "streaming", "user": "local-travel-user"},
            timeout=(10, 720),
            stream=True,
        )
    except requests.Timeout:
        return ({"error": "等待 Dify 旅行工作流超时，请稍后重试。"}), 504
    except requests.RequestException as exc:
        return ({"error": "连接 Dify 旅行工作流失败：" + str(exc)}), 502

    content_type = response.headers.get("Content-Type", "")
    if not response.ok:
        try:
            failed_payload = response.json()
            detail = failed_payload.get("message") or failed_payload.get("code") or failed_payload
        except ValueError:
            detail = response.text[:1200]
        status_code = response.status_code
        response.close()
        return ({"error": "Dify 旅行工作流请求失败（HTTP " + str(status_code) + "）。", "detail": detail}), 502

    if "text/event-stream" in content_type.lower():
        final_event = None
        stream_error = None
        current_node = None
        failed_node = None
        run_id = None
        task_id = None
        stream_deadline = time.time() + 600
        try:
            for raw_line in response.iter_lines(decode_unicode=True):
                if time.time() > stream_deadline:
                    raise requests.Timeout("Dify 超过 10 分钟仍未完成")
                line = raw_line.decode("utf-8", errors="replace") if isinstance(raw_line, bytes) else str(raw_line or "")
                if not line.startswith("data:"):
                    continue
                event_text = line[5:].strip()
                if not event_text or event_text == "[DONE]":
                    continue
                try:
                    event = json.loads(event_text)
                except ValueError:
                    continue
                event_type = event.get("event", "")
                event_data = event.get("data") or {}
                run_id = event.get("workflow_run_id") or run_id
                task_id = event.get("task_id") or task_id
                if event_type == "node_started":
                    current_node = event_data.get("title") or current_node
                    if progress:
                        try:
                            progress(current_node)
                        except Exception:
                            pass
                elif event_type == "node_finished" and event_data.get("status") not in (None, "succeeded"):
                    failed_node = {
                        "title": event_data.get("title") or current_node,
                        "error": event_data.get("error") or event_data.get("status"),
                    }
                if event_type == "workflow_finished":
                    final_event = event_data
                    break
                if event_type in ("error", "workflow_failed", "workflow_run_failed"):
                    stream_error = event_data.get("message") or event_data.get("error") or event_data or event
                    break
        except requests.Timeout as exc:
            response.close()
            stop_dify_task(base_url, api_key, task_id)
            return ({
                "error": "Dify 工作流超时（超过 10 分钟）。",
                "detail": str(exc),
                "failed_node": current_node,
                "run_id": run_id,
                "hint": "本次生成通常需要 6–8 分钟（当前模型较慢）。若超过 10 分钟仍失败，请在 Dify 把“整合每日旅行草案”的模型换成更快的模型，或减少天数后重试。",
            }), 504
        except requests.RequestException as exc:
            response.close()
            return ({"error": "读取 Dify 工作流进度时连接中断。", "detail": str(exc)}), 502
        finally:
            response.close()
        if stream_error:
            return ({"error": "Dify 工作流执行失败。", "detail": stream_error}), 502
        if final_event is None:
            return ({"error": "Dify 连接结束了，但没有收到工作流完成事件。", "detail": "Content-Type: " + content_type}), 502
        if final_event.get("status") not in (None, "succeeded", "partial-succeeded"):
            node_title = (failed_node or {}).get("title") or current_node
            detail = (failed_node or {}).get("error") or final_event.get("error") or final_event.get("status")
            hint = (
                "失败发生在 LLM 节点时，通常是单次输入过大导致 Dify 插件超时。"
                "本次生成通常需要 6–8 分钟（当前模型较慢）。若超过 10 分钟仍失败，请把 LLM 节点换成更快的模型，或减少天数后重试。"
            )
            return ({
                "error": "Dify 工作流未成功完成。",
                "detail": detail,
                "failed_node": node_title,
                "run_id": run_id,
                "hint": hint,
            }), 502
        outputs = final_event.get("outputs")
        if outputs is None:
            outputs = (final_event.get("data") or {}).get("outputs")
        payload = {"data": {"outputs": outputs}}
    else:
        try:
            payload = response.json()
        except ValueError:
            detail = response.text[:1200]
            response.close()
            return ({
                "error": "Dify 返回内容不是 JSON 或事件流（HTTP " + str(response.status_code) + "，" + (content_type or "无 Content-Type") + "）。",
                "detail": detail,
            }), 502
        response.close()

    if not response.ok:
        message = payload.get("message") or payload.get("code") or "请检查工作流是否已发布以及 API 密钥是否正确。"
        return ({"error": "Dify 旅行工作流请求失败：" + str(message)}), 502
    outputs = (payload.get("data") or {}).get("outputs") if isinstance(payload, dict) else None
    if outputs is None:
        return ({"error": "Dify 返回中没有 data.outputs。", "detail": payload}), 502
    if not isinstance(outputs, dict):
        return ({"error": "Dify 的 data.outputs 格式不是对象。", "detail": outputs}), 502
    if isinstance(outputs.get("itinerary_text"), str):
        outputs["itinerary_text"] = sanitize_itinerary_text(outputs["itinerary_text"])
    # 新版工作流把全部结构化结果压进一张 cards_json（version 2.0）：
    # transport / sights / foods / hotels / weather / route 六类卡片。
    # 原样解析后透传给页面，页面按卡片渲染；解析失败不影响老的 display_plan 路径。
    cards = parse_jsonish(outputs.get("cards_json"))
    if isinstance(cards, dict):
        cards, taxonomy_meta = normalize_cards_json(cards)
        outputs["cards"] = cards
        outputs["taxonomy_meta"] = taxonomy_meta
    plan = parse_travel_plan(outputs.get("itinerary_json"))
    if plan is None:
        plan = parse_travel_plan(outputs.get("itinerary_json_raw"))
    if plan is None and outputs.get("trip_summary") and outputs.get("itinerary"):
        plan = outputs
    if plan is not None and plan.get("_parse_warning") and outputs.get("itinerary_json") is not None:
        outputs["itinerary_json_raw"] = outputs.get("itinerary_json")
    if plan is not None and not isinstance(outputs.get("itinerary_json"), dict):
        outputs["itinerary_json"] = plan
    if plan is None and outputs.get("itinerary_json"):
        outputs["itinerary_json_raw"] = outputs.get("itinerary_json")
    amap_web_key = os.getenv("AMAP_WEB_KEY", "").strip()
    if isinstance(plan, dict):
        point_routes, point_route_status = build_point_routes(plan, amap_web_key)
        outputs["amap_point_routes"] = point_routes
        outputs["amap_point_routes_status"] = point_route_status
    # Even when Dify returns Markdown instead of structured JSON, the Amap raw
    # responses still contain POIs with coordinates. Build map markers from them
    # so the 3D map keeps working in Markdown mode.
    outputs["map_points"] = build_map_points(outputs, amap_web_key)
    outputs["map_points_status"] = {
        "count": len(outputs["map_points"]),
        "with_coordinates": sum(1 for point in outputs["map_points"] if point.get("location")),
    }
    outputs["display_plan"] = build_display_plan(
        outputs,
        plan,
        origin=origin,
        destination=destination,
        start_date=start_date,
        travel_days=str(form.get("travel_days", "")).strip(),
        companions=str(form.get("companions", "")).strip(),
    )
    # 顶层镜像结构化天气块，便于接口与页面直接读取。
    outputs["weather"] = (outputs["display_plan"] or {}).get("weather")
    # 把本次拿到的酒店写入本地索引，供 /hotel/<id> 详情页读取
    if isinstance(cards, dict) and isinstance(cards.get("cards"), list):
        _index_hotels(cards)

    query_status = {
        name: {
            "status": "success",
            "has_result": True,
            "error": "",
            "source": "Dify workflow",
        }
        for name in ("transport", "transport_return", "attractions", "hotels", "food")
    }
    return ({
        "outputs": outputs,
        "meituan_query_status": query_status,
        "meituan_input_stats": {
            "original_bytes": meituan_original_bytes,
            "sent_bytes": meituan_sent_bytes,
            "trimmed": meituan_original_bytes > meituan_sent_bytes,
        },
    }), 200

# ---------------------------------------------------------------------------
# 异步任务：生成一次要 2-3 分钟，公网穿透（Cloudflare 100 秒上限）必须靠轮询
# ---------------------------------------------------------------------------
_JOBS = {}
_JOBS_LOCK = threading.Lock()
JOB_TTL = int(os.getenv("JOB_TTL", "3600"))


def _job_new():
    import uuid
    return uuid.uuid4().hex[:12]


def _job_set(jid, **fields):
    with _JOBS_LOCK:
        job = _JOBS.setdefault(jid, {})
        job.update(fields)


def _job_get(jid):
    with _JOBS_LOCK:
        job = _JOBS.get(jid)
        return dict(job) if job else None


def _job_gc():
    now = time.time()
    with _JOBS_LOCK:
        for jid in [k for k, v in _JOBS.items() if now - v.get("created", now) > JOB_TTL]:
            _JOBS.pop(jid, None)


def _job_worker(jid, origin, destination, start_date, form, cache_key):
    try:
        def progress(title):
            _job_set(jid, node=title, updated=time.time())

        payload, status = _run_travel_plan(origin, destination, start_date, form, progress=progress)
        if status == 200 and isinstance(payload, dict):
            cache_write(cache_key, payload)
        _job_set(jid, state="done" if status == 200 else "error", payload=payload,
                 status=status, node="", finished=time.time())
    except Exception as exc:  # keep the job observable instead of dying silently
        _job_set(jid, state="error", status=500,
                 payload={"error": "生成失败：" + str(exc)}, finished=time.time())
    finally:
        _TRAVEL_SLOTS.release()


@app.post("/api/travel-plan/start")
def travel_plan_start():
    """Kick off a generation and return a job id immediately (long-poll friendly)."""
    form = request.get_json(silent=True) or {}
    origin = str(form.get("origin_city", "")).strip()
    destination = str(form.get("destination_city", "")).strip()
    start_date = str(form.get("start_date", "")).strip()
    if not origin or not destination or not start_date:
        return jsonify({"error": "请填写出发城市、目的地城市和出发日期。"}), 400

    if not rate_limit_ok():
        return jsonify({
            "error": "请求过于频繁",
            "hint": "每个 IP 每小时可生成 %d 次行程，请稍后再试。" % RATE_LIMIT_PER_HOUR,
        }), 429

    cache_key = _cache_key({
        "o": origin, "d": destination, "s": start_date,
        "n": str(form.get("travel_days", "")), "c": str(form.get("companions", "")),
        "m": str(form.get("must_visit", "")), "b": str(form.get("budget", "")),
        "p": str(form.get("pace", "")), "w": str(form.get("walking_tolerance", "")),
        "t": str(form.get("need_transport", "")) + "/" + str(form.get("transport_scope", "")),
        "v": "cards-v2",
    })
    cached = cache_read(cache_key)
    if cached:
        return jsonify({"state": "done", "cached": True, "result": cached})

    if not _TRAVEL_SLOTS.acquire(blocking=False):
        return jsonify({
            "error": "当前生成任务较多",
            "hint": "同时最多处理 %d 个行程，请等十几秒后再点一次。" % TRAVEL_MAX_CONCURRENT,
        }), 429

    _job_gc()
    jid = _job_new()
    _job_set(jid, state="running", created=time.time(), updated=time.time(),
             node="准备中", origin=origin, destination=destination, start_date=start_date)
    threading.Thread(target=_job_worker,
                     args=(jid, origin, destination, start_date, form, cache_key),
                     daemon=True).start()
    return jsonify({"state": "running", "job_id": jid}), 202


@app.get("/api/travel-plan/last")
def travel_plan_last():
    """最近一次生成过的行程（读磁盘缓存）；老结果缺 days 时按新解析器现建一遍。"""
    try:
        names = [f for f in os.listdir(_CACHE_DIR) if f.endswith(".json") and not f.startswith("_")]
    except OSError:
        names = []
    names.sort(key=lambda f: os.path.getmtime(os.path.join(_CACHE_DIR, f)), reverse=True)
    for name in names[:6]:
        path = os.path.join(_CACHE_DIR, name)
        try:
            with open(path, "r", encoding="utf-8") as handle:
                data = json.load(handle)
        except (OSError, ValueError):
            continue
        outputs = data.get("outputs") if isinstance(data, dict) else None
        if not isinstance(outputs, dict):
            continue
        cards = outputs.get("cards")
        if isinstance(cards, dict):
            # 归一化是幂等的；旧缓存也需要补齐费用/预约/营业时间和新评分。
            outputs["cards"], outputs["taxonomy_meta"] = normalize_cards_json(cards)
        plan = outputs.get("display_plan") or {}
        days = plan.get("days") if isinstance(plan, dict) else None
        total_stops = sum(len((d or {}).get("stops") or []) for d in (days or []))
        weather_ready = isinstance(plan.get("weather"), dict) and plan["weather"].get("available")
        if not days or total_stops < len(days) or not weather_ready:
            summary = (plan.get("trip_summary") or {}) if isinstance(plan, dict) else {}
            try:
                rebuilt = build_display_plan(
                    outputs, None,
                    str(summary.get("origin_city") or ""),
                    str(summary.get("destination_city") or ""),
                    "", str(summary.get("days") or ""), str(summary.get("companions") or ""),
                )
            except Exception:
                rebuilt = None
            if rebuilt and rebuilt.get("days"):
                if summary.get("date_range"):
                    rebuilt.setdefault("trip_summary", {})["date_range"] = summary.get("date_range")
                outputs["display_plan"] = rebuilt
                outputs["weather"] = rebuilt.get("weather")
                cache_write(name[:-5], data)
        else:
            # 已有日程但缺结构化天气时，直接从 cards 信封补齐并镜像到顶层。
            outputs["weather"] = (plan.get("weather") or _cards_weather(outputs.get("cards")))
        return jsonify({"result": data, "cached_at": int(os.path.getmtime(path))})
    return jsonify({"error": "还没有可恢复的行程"}), 404


@app.get("/api/travel-plan/status/<job_id>")
def travel_plan_status(job_id):
    job = _job_get(job_id)
    if not job:
        return jsonify({"error": "任务不存在或已过期，请重新生成。"}), 404
    payload = {
        "state": job.get("state", "running"),
        "node": job.get("node", ""),
        "elapsed": int(time.time() - job.get("created", time.time())),
    }
    if job.get("state") == "done":
        result_payload = job.get("payload")
        if isinstance(result_payload, dict):
            outputs = result_payload.get("outputs")
            if isinstance(outputs, dict):
                cards = outputs.get("cards")
                if isinstance(cards, dict):
                    outputs["cards"], outputs["taxonomy_meta"] = normalize_cards_json(cards)
        payload["result"] = result_payload
    elif job.get("state") == "error":
        payload["error"] = (job.get("payload") or {}).get("error", "生成失败")
        payload["detail"] = job.get("payload")
    return jsonify(payload)


# ---------------------------------------------------------------------------
# AI 配图：真实图缺失时的兜底，使用免 Key 图片服务并本地缓存
# ---------------------------------------------------------------------------
AI_IMAGE_PROVIDER = os.getenv("AI_IMAGE_PROVIDER", "pollinations").strip().lower()
AI_IMAGE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "generated")
AI_IMAGE_TIMEOUT = int(os.getenv("AI_IMAGE_TIMEOUT", "45"))
AI_IMAGE_MAX_PER_MIN = int(os.getenv("AI_IMAGE_MAX_PER_MIN", "40"))
AI_IMAGE_SEMAPHORE = threading.Semaphore(2)
AI_IMAGE_STATE = {"window_start": 0.0, "count": 0, "last_request": 0.0}
AI_IMAGE_MIN_INTERVAL = int(os.getenv("AI_IMAGE_MIN_INTERVAL", "46"))
AI_IMAGE_LOCK = threading.Lock()

try:
    os.makedirs(AI_IMAGE_DIR, exist_ok=True)
except OSError:
    pass


def ai_image_key(city, kind, name):
    raw = "|".join([str(city or "").strip(), str(kind or "").strip(), str(name or "").strip()])
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:24]


def ai_image_prompt(city, kind, name):
    city = str(city or "").strip()
    name = str(name or "").strip()
    kind = str(kind or "景点")
    base = "%s%s" % (city, name) if city and city not in name else name
    if kind in ("美食",) or re.search(r"餐|小吃|夜市|米线|火锅|烧烤|咖啡|冰吧|手抓饭|傣味", name):
        return ("%s，招牌菜与餐桌特写，暖色灯光，写实美食摄影，浅景深，"
                "无文字，无水印，无菜单，不出现品牌标识" % base)
    if kind in ("酒店", "住宿") or re.search(r"酒店|客栈|民宿|宾馆", name):
        return ("%s，酒店外观与公共区域，傍晚暖光，写实建筑摄影，"
                "无文字，无水印，不出现品牌标识，不要房价信息" % base)
    return ("%s，当地实景外观，自然光线，写实旅行摄影，广角构图，"
            "无文字，无水印，不带人物特写" % base)


def ai_image_file(key):
    return os.path.join(AI_IMAGE_DIR, key + ".jpg")


def ai_image_rate_ok():
    now = time.time()
    with AI_IMAGE_LOCK:
        if now - AI_IMAGE_STATE["window_start"] > 60:
            AI_IMAGE_STATE["window_start"] = now
            AI_IMAGE_STATE["count"] = 0
        if AI_IMAGE_STATE["count"] >= AI_IMAGE_MAX_PER_MIN:
            return False
        AI_IMAGE_STATE["count"] += 1
        return True


def ai_image_generate(city, kind, name):
    """Generate one image via a keyless provider and cache it on disk."""
    key = ai_image_key(city, kind, name)
    path = ai_image_file(key)
    if os.path.isfile(path) and os.path.getsize(path) > 2048:
        return {"url": "/static/generated/%s.jpg" % key}
    if AI_IMAGE_PROVIDER == "off" or not ai_image_rate_ok():
        return {}
    # The keyless provider allows roughly one image per 45s per IP; respect it
    # globally so a page load cannot burn the quota in one burst.
    with AI_IMAGE_LOCK:
        wait = AI_IMAGE_MIN_INTERVAL - (time.time() - AI_IMAGE_STATE["last_request"])
        if wait > 0:
            return {"retry_after": int(wait) + 1}
        AI_IMAGE_STATE["last_request"] = time.time()
    prompt = ai_image_prompt(city, kind, name)
    if not prompt:
        return {}
    from urllib.parse import quote

    if AI_IMAGE_PROVIDER == "doubao":
        # 有豆包图片模型额度时优先用它：POST /api/v3/images/generations
        ark_key = os.getenv("DOUBAO_API_KEY", "").strip()
        ark_model = os.getenv("DOUBAO_IMAGE_MODEL", "doubao-seedream-5-0-flash-260915").strip()
        if not ark_key:
            return {}
        try:
            created = requests.post(
                "https://ark.cn-beijing.volces.com/api/v3/images/generations",
                headers={"Authorization": "Bearer " + ark_key, "Content-Type": "application/json"},
                json={"model": ark_model, "prompt": prompt[:320], "size": "1024x1024",
                      "response_format": "url", "watermark": False},
                timeout=(8, AI_IMAGE_TIMEOUT),
            )
            payload = created.json() if created.content else {}
            item = (payload.get("data") or [{}])[0]
            image_url = item.get("url") or ""
            if not image_url and item.get("b64_json"):
                import base64
                tmp = path + ".part"
                with open(tmp, "wb") as handle:
                    handle.write(base64.b64decode(item["b64_json"]))
                os.replace(tmp, path)
                return {"url": "/static/generated/%s.jpg" % key}
            if image_url:
                fetched = requests.get(image_url, timeout=(8, AI_IMAGE_TIMEOUT))
                if fetched.status_code == 200 and len(fetched.content) > 2048:
                    tmp = path + ".part"
                    with open(tmp, "wb") as handle:
                        handle.write(fetched.content)
                    os.replace(tmp, path)
                    return {"url": "/static/generated/%s.jpg" % key}
        except (requests.RequestException, ValueError):
            return {}
        return {}

    url = ("https://image.pollinations.ai/prompt/%s?width=1024&height=640&nologo=true&model=flux"
           % quote(prompt[:320], safe=""))
    got = AI_IMAGE_SEMAPHORE.acquire(timeout=20)
    try:
        response = requests.get(url, timeout=(8, AI_IMAGE_TIMEOUT))
        if response.status_code == 200 and response.content and len(response.content) > 2048:
            content_type = response.headers.get("Content-Type", "")
            if "image" in content_type.lower():
                tmp = path + ".part"
                with open(tmp, "wb") as handle:
                    handle.write(response.content)
                os.replace(tmp, path)
                return {"url": "/static/generated/%s.jpg" % key}
    except requests.RequestException:
        return {}
    finally:
        if got:
            AI_IMAGE_SEMAPHORE.release()
    return {}


@app.get("/api/ai-photo")
def ai_photo():
    """Return (and lazily generate) an AI illustration for one place."""
    name = str(request.args.get("name", "")).strip()[:80]
    kind = str(request.args.get("type", "")).strip()[:16]
    city = str(request.args.get("city", "")).strip()[:40]
    if not name:
        return jsonify({"error": "缺少地点名称。"}), 400
    result = ai_image_generate(city, kind, name)
    if not result or not result.get("url"):
        payload = {"available": False, "reason": "AI 配图暂不可用"}
        if isinstance(result, dict) and result.get("retry_after"):
            payload["retry_after"] = result["retry_after"]
        return jsonify(payload), 200
    return jsonify({
        "available": True,
        "url": result["url"],
        "ai_generated": True,
        "label": "AI 生成示意图",
        "note": "非实景，仅作氛围参考",
    })


def _photo_headers(hostname):
    """Amap images need a ditu.amap.com referer; RollingGo CDN does not."""
    headers = {"User-Agent": "Mozilla/5.0 (compatible; LocalFoodFinder/1.0)"}
    if hostname and ("amap.com" in hostname or "autonavi.com" in hostname):
        headers["Referer"] = "https://ditu.amap.com/"
    return headers


# ---------------------------------------------------------------------------
# 酒店详情页：把 cards 里的酒店写入本地索引，再走 /hotel/<id>
# ---------------------------------------------------------------------------
_HOTELS_PATH = os.path.join(_CACHE_DIR, "_hotels.json")


def _load_hotel_index():
    try:
        with open(_HOTELS_PATH, "r", encoding="utf-8") as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _index_hotels(cards):
    items = []
    for card in cards.get("cards") or []:
        if isinstance(card, dict) and card.get("type") == "hotels":
            items.extend([h for h in (card.get("items") or []) if isinstance(h, dict)])
    if not items:
        return
    with _CACHE_LOCK:
        index = _load_hotel_index()
        for hotel in items:
            hid = str(hotel.get("hotelId") or "").strip()
            name = str(hotel.get("name") or "").strip()
            key = hid or ("n-" + hashlib.sha1(name.encode("utf-8")).hexdigest()[:10] if name else "")
            if not key:
                continue
            hotel = dict(hotel)
            hotel["slug"] = key
            hotel["saved_at"] = int(time.time())
            index[key] = hotel
        try:
            os.makedirs(_CACHE_DIR, exist_ok=True)
            tmp = _HOTELS_PATH + ".part"
            with open(tmp, "w", encoding="utf-8") as handle:
                json.dump(index, handle, ensure_ascii=False)
            os.replace(tmp, _HOTELS_PATH)
        except OSError:
            pass


@app.get("/api/hotel/<hotel_id>")
def api_hotel(hotel_id):
    hotel = _load_hotel_index().get(hotel_id)
    if not hotel:
        return jsonify({"error": "没有这家酒店的缓存记录，请先生成一次含该酒店的行程。"}), 404
    return jsonify(hotel)


@app.get("/hotel/<hotel_id>")
def hotel_page(hotel_id):
    return render_template("hotel.html", hotel_id=hotel_id)


@app.get("/api/photo")
def photo():
    """Fetch real Amap photos server-side to avoid browser hotlink restrictions."""
    image_url = request.args.get("url", "").strip()
    for _ in range(6):
        parsed = urlparse(image_url)
        if parsed.scheme not in ("http", "https") or parsed.hostname not in PHOTO_HOSTS or parsed.port:
            return "不允许访问这个图片地址", 400
        try:
            upstream = requests.get(
                image_url,
                headers=_photo_headers(parsed.hostname),
                timeout=(8, 20),
                allow_redirects=False,
                stream=True,
            )
        except requests.RequestException:
            return "图片来源暂时无法访问", 502

        if upstream.is_redirect:
            next_url = upstream.headers.get("Location")
            upstream.close()
            if not next_url:
                return "图片来源返回了无效跳转", 502
            image_url = urljoin(image_url, next_url)
            continue
        if not upstream.ok:
            upstream.close()
            return "图片来源返回 HTTP " + str(upstream.status_code), 502

        content_type = upstream.headers.get("Content-Type", "application/octet-stream").split(";", 1)[0].lower()
        chunks = []
        total = 0
        try:
            for chunk in upstream.iter_content(64 * 1024):
                if not chunk:
                    continue
                total += len(chunk)
                if total > 12 * 1024 * 1024:
                    return "图片文件超过 12 MB", 413
                chunks.append(chunk)
        except requests.RequestException:
            return "图片下载中断", 502
        finally:
            upstream.close()

        body = b"".join(chunks)
        valid_image = content_type.startswith("image/") or body.startswith((b"\xff\xd8\xff", b"\x89PNG\r\n\x1a\n", b"GIF8", b"RIFF"))
        if not valid_image:
            return "图片来源返回的内容不是图片", 502
        if not content_type.startswith("image/"):
            if body.startswith(b"\xff\xd8\xff"):
                content_type = "image/jpeg"
            elif body.startswith(b"\x89PNG\r\n\x1a\n"):
                content_type = "image/png"
            elif body.startswith(b"GIF8"):
                content_type = "image/gif"
            elif body.startswith(b"RIFF") and body[8:12] == b"WEBP":
                content_type = "image/webp"
        return Response(body, content_type=content_type, headers={"Cache-Control": "private, max-age=3600", "X-Content-Type-Options": "nosniff"})

    return "图片来源跳转次数过多", 502


if __name__ == "__main__":
    # Local-only development server; do not expose this app to a public network.
    app.run(host="127.0.0.1", port=5000, debug=False)
