"""M1 发现页与探索搜索 API。

只做编排和 DTO 组装；求解规则仍在 solver 包内。
"""
from __future__ import annotations

import json
import os
import re
import time
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path

from flask import Blueprint, current_app, jsonify, render_template, request

from solver.hours import parse_reference_hours

from .catalog import (
    CATALOG_VERSION,
    CATEGORY_MAP,
    CHIP_MAP,
    PRIMARY_MAP,
    SECONDARY_MAP,
    catalog_payload,
    chip_label,
    primary_label,
    secondary_label,
)

bp = Blueprint("explore", __name__)

_CACHE_TTL_SEC = int(os.getenv("EXPLORE_SEARCH_CACHE_TTL", "600"))
_RATE_PER_MIN = int(os.getenv("EXPLORE_SEARCH_RATE_PER_MIN", "60"))
_CACHE_LOCK_GUARD = None
_SEARCH_CACHE: dict[str, tuple[float, dict]] = {}
_RATE_BUCKETS: dict[str, tuple[float, int]] = {}

_FACET_VALUE_TO_CHIP = {
    ("fee", "free"): "fee_free",
    ("fee", "paid"): "fee_paid",
    ("environment", "indoor"): "environment_indoor",
    ("environment", "outdoor"): "environment_outdoor",
    ("costLevel", "low"): "cost_low",
    ("costLevel", "mid"): "cost_mid",
    ("costLevel", "high"): "cost_high",
    ("flavor", "spicy"): "flavor_spicy",
    ("flavor", "light"): "flavor_light",
    ("reservation", "required"): "reservation_required",
    ("serviceNotice", "queue_or_reservation"): "queue_or_reservation",
}
_MUNICIPALITY_PREFIXES = {"北京": "11", "天津": "12", "上海": "31", "重庆": "50"}


def _now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _city_scope(adcode: str | None, city_name: str = "") -> str | None:
    code = re.sub(r"\D", "", str(adcode or ""))
    if len(code) < 4:
        for name, prefix in _MUNICIPALITY_PREFIXES.items():
            if name in str(city_name or ""):
                return prefix
        return None
    if code[:2] in {"11", "12", "31", "50"}:
        return code[:2]
    return code[:4]


def _client_ip() -> str:
    forwarded = request.headers.get("X-Forwarded-For", "")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.remote_addr or "0.0.0.0"


def _rate_allowed() -> bool:
    if _RATE_PER_MIN <= 0:
        return True
    now = time.time()
    window = 60.0
    ip = _client_ip()
    started, count = _RATE_BUCKETS.get(ip, (now, 0))
    if now - started >= window:
        started, count = now, 0
    count += 1
    _RATE_BUCKETS[ip] = (started, count)
    return count <= _RATE_PER_MIN


def _cache_key(payload: dict) -> str:
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _amap_get(path: str, params: dict) -> dict:
    key = (current_app.config.get("AMAP_WEB_KEY") or os.getenv("AMAP_WEB_KEY", "")).strip()
    if not key:
        return {"status": "0", "info": "MISSING_AMAP_KEY"}
    params = {**params, "key": key}
    url = "https://restapi.amap.com" + path + "?" + urllib.parse.urlencode(params)
    with urllib.request.urlopen(url, timeout=12) as resp:  # noqa: S310 - 固定高德域名
        return json.loads(resp.read().decode("utf-8"))


def _parse_location(location: str) -> tuple[float | None, float | None]:
    try:
        lng_s, lat_s = str(location).split(",", 1)
        lat, lng = float(lat_s), float(lng_s)
        if not (-90 <= lat <= 90 and -180 <= lng <= 180):
            return None, None
        return lat, lng
    except (ValueError, AttributeError):
        return None, None


def _as_float(value) -> float | None:
    try:
        if value in (None, "", []):
            return None
        number = float(value)
        return number if number == number else None
    except (TypeError, ValueError):
        return None


def _cost_text(biz_ext: dict) -> tuple[str | None, float | None]:
    raw = biz_ext.get("cost") if isinstance(biz_ext, dict) else None
    if raw in (None, "", []):
        return None, None
    match = re.search(r"\d+(?:\.\d+)?", str(raw))
    if not match:
        return str(raw), None
    amount = float(match.group(0))
    return f"人均 ¥{amount:g}", amount


def _result_chip(key: str, label: str, *, runtime_status: str, source: str,
                 query_behavior: str, display_style: str = "outline",
                 tooltip: str = "") -> dict:
    support = "user_only" if source == "user_input" else "query_intent"
    return {
        "key": key,
        "label": label,
        "selection": "single",
        "support": support,
        "runtimeStatus": runtime_status,
        "source": source,
        "queryBehavior": query_behavior,
        "displayStyle": display_style,
        "tooltip": tooltip,
        "group": "facts",
    }


def _normalize_hours(raw_text: str | None) -> dict | None:
    hours = parse_reference_hours(raw_text)
    if not hours:
        return None
    if hours.get("confidence") == "medium":
        hours["confidence"] = "mid"
    hours["fetchedAt"] = _now_iso()
    hours.setdefault("source", "amap_biz_ext")
    hours.setdefault("referenceOnly", True)
    hours.setdefault("weekCoverageComplete", False)
    return hours


def _selected_chip_keys(facets: dict, preferences: list) -> list[str]:
    keys: list[str] = []
    for dimension, value in facets.items():
        mapped = _FACET_VALUE_TO_CHIP.get((str(dimension), str(value)))
        if mapped:
            keys.append(mapped)
    keys.extend(str(key) for key in preferences)
    # 去重但保持顺序。
    return list(dict.fromkeys(keys))


def _validate_query(body: dict) -> tuple[dict | None, tuple[dict, int] | None]:
    city = str(body.get("city") or "").strip()
    adcode = str(body.get("adcode") or "").strip() or None
    if not city:
        return None, ({"error": "CITY_REQUIRED", "message": "请先选择搜索城市。"}, 400)

    category = str(body.get("category") or "sight").strip()
    if category not in CATEGORY_MAP:
        return None, ({"error": "INVALID_FILTERS", "message": "分类不存在。"}, 400)

    primary_key = str(body.get("primaryKey") or "").strip()
    if primary_key not in PRIMARY_MAP[category]:
        return None, ({"error": "INVALID_FILTERS", "message": "一级分类不存在。"}, 400)

    secondary_key = body.get("secondaryKey")
    secondary_key = str(secondary_key).strip() if secondary_key not in (None, "") else None
    if secondary_key and secondary_key not in SECONDARY_MAP[category]:
        return None, ({"error": "INVALID_FILTERS", "message": "二级分类不存在。"}, 400)

    facets = body.get("facets") if isinstance(body.get("facets"), dict) else {}
    preferences = body.get("preferences") if isinstance(body.get("preferences"), list) else []
    preferences = [str(x).strip() for x in preferences if str(x).strip()]
    selected_keys = _selected_chip_keys(facets, preferences)

    if len(selected_keys) > 3:
        return None, ({"error": "INVALID_FILTERS", "message": "互斥筛选和偏好最多选择 3 个。"}, 400)
    unknown = [key for key in selected_keys if key not in CHIP_MAP]
    if unknown:
        return None, ({"error": "INVALID_FILTERS", "message": f"不支持的筛选：{', '.join(unknown)}。"}, 400)

    known_facet_pairs = set(_FACET_VALUE_TO_CHIP.keys())
    unknown_facets = [
        f"{dimension}={value}" for dimension, value in facets.items()
        if (str(dimension), str(value)) not in known_facet_pairs
    ]
    if unknown_facets:
        return None, ({"error": "INVALID_FILTERS", "message": f"不支持的筛选维度：{', '.join(unknown_facets)}。"}, 400)

    try:
        page = max(1, int(body.get("page") or 1))
    except (TypeError, ValueError):
        page = 1
    try:
        page_size = int(body.get("pageSize") or 20)
    except (TypeError, ValueError):
        page_size = 20
    page_size = min(50, max(1, page_size))

    normalized_adcode = None
    if adcode:
        digits = re.sub(r"\D", "", adcode)
        normalized_adcode = digits if re.fullmatch(r"\d{6}", digits) else None

    query = {
        "city": city,
        "adcode": normalized_adcode,
        "category": category,
        "primaryKey": primary_key,
        "secondaryKey": secondary_key,
        "facets": facets,
        "preferences": preferences,
        "page": page,
        "pageSize": page_size,
        "selectedChipKeys": selected_keys,
    }
    return query, None


def _keywords(query: dict, *, include_secondary: bool, query_chip_keys: list[str]) -> str:
    terms = [CATEGORY_MAP[query["category"]]["label"], primary_label(query["category"], query["primaryKey"])]
    if include_secondary:
        terms.append(secondary_label(query["category"], query["secondaryKey"]))
    for key in query_chip_keys:
        behavior = CHIP_MAP[key]["queryBehavior"]
        if behavior in {"soft_query", "hard_filter"}:
            terms.append(chip_label(key))
    return " ".join(term for term in terms if term)


def _map_poi(raw: dict, query: dict, expected_scope: str | None) -> dict:
    location = str(raw.get("location") or "")
    lat, lng = _parse_location(location)
    provider_poi_id = str(raw.get("id") or location or "").strip()
    biz_ext = raw.get("biz_ext") if isinstance(raw.get("biz_ext"), dict) else {}
    cost_text, cost_amount = _cost_text(biz_ext)
    rating = _as_float(biz_ext.get("rating") or raw.get("rating"))
    returned_adcode = str(raw.get("adcode") or "").strip() or None
    city_name = raw.get("cityname") if isinstance(raw.get("cityname"), str) and raw.get("cityname") else raw.get("pname")
    district_name = raw.get("adname")
    photo_url = None
    photos = raw.get("photos")
    if isinstance(photos, list) and photos and isinstance(photos[0], dict):
        photo_url = photos[0].get("url") or photos[0].get("photo_url")
        if isinstance(photo_url, str) and photo_url.startswith("http://"):
            photo_url = "https://" + photo_url[7:]

    location_status = "ok"
    if not location or lat is None or lng is None:
        location_status = "missing_coordinate" if not location else "invalid_coordinate"

    warnings: list[str] = []
    if expected_scope and returned_adcode:
        actual_scope = _city_scope(returned_adcode, city_name or "")
        if actual_scope and actual_scope != expected_scope:
            warnings.append("city_mismatch")
    if location_status != "ok":
        warnings.append("missing_coordinate")

    chips = [
        _result_chip(
            f"classification_{query['primaryKey']}",
            primary_label(query["category"], query["primaryKey"]) or query["primaryKey"],
            runtime_status="preference", source="catalog", query_behavior="display_only",
            tooltip="当前搜索分类",
        )
    ]
    sec_label = secondary_label(query["category"], query.get("secondaryKey"))
    if sec_label:
        chips.append(_result_chip(
            f"classification_{query['secondaryKey']}", sec_label,
            runtime_status="preference", source="catalog", query_behavior="display_only",
            tooltip="当前搜索二级分类",
        ))
    for key in query["selectedChipKeys"]:
        catalog_chip = CHIP_MAP[key]
        chips.append(_result_chip(
            key, catalog_chip["label"], runtime_status="preference",
            source="catalog", query_behavior=catalog_chip["queryBehavior"],
            tooltip=catalog_chip["tooltip"],
        ))
    if rating is not None:
        chips.append(_result_chip(
            "verified_rating", f"评分 {rating:g}", runtime_status="verified",
            source="amap_biz_ext", query_behavior="display_only", display_style="muted",
            tooltip="来自高德字段",
        ))
    if cost_text:
        chips.append(_result_chip(
            "verified_cost", cost_text, runtime_status="verified",
            source="amap_biz_ext", query_behavior="display_only", display_style="muted",
            tooltip="来自高德费用字段，仅供参考",
        ))

    return {
        "provider": "amap",
        "providerPoiId": provider_poi_id or None,
        "dedupeKey": f"amap:{provider_poi_id}" if provider_poi_id else None,
        "solverPoiId": f"amap_{provider_poi_id}" if provider_poi_id else None,
        "name": raw.get("name") or "未命名地点",
        "address": raw.get("address") or None,
        "lat": lat,
        "lng": lng,
        "adcode": returned_adcode,
        "provinceName": raw.get("pname"),
        "cityName": city_name,
        "districtName": district_name,
        "rating": rating,
        "costText": cost_text,
        "costAmount": cost_amount,
        "photoUrl": photo_url,
        "referenceHours": _normalize_hours(biz_ext.get("open_time")),
        "locationStatus": location_status,
        "classification": {
            "catalogVersion": CATALOG_VERSION,
            "primaryKey": query["primaryKey"],
            "secondaryKey": query.get("secondaryKey"),
            "facets": query["facets"],
            "preferences": query["preferences"],
        },
        "chips": chips,
        "warnings": warnings,
    }


def _upstream_search(query: dict, *, include_secondary: bool,
                     query_chip_keys: list[str]) -> tuple[list[dict], int | None, dict]:
    data = _amap_get("/v3/place/text", {
        "keywords": _keywords(
            query,
            include_secondary=include_secondary,
            query_chip_keys=query_chip_keys,
        ),
        "city": query["city"] or query["adcode"],
        "citylimit": "true" if query["city"] or query["adcode"] else "false",
        "offset": min(25, query["pageSize"]),
        "page": query["page"],
        "extensions": "all",
    })
    if data.get("status") != "1":
        return [], None, data
    raw_pois = data.get("pois") if isinstance(data.get("pois"), list) else []
    total = None
    try:
        total = int(data.get("count"))
    except (TypeError, ValueError):
        total = None
    expected_scope = _city_scope(query.get("adcode"), query.get("city") or "")
    items = [_map_poi(p, query, expected_scope) for p in raw_pois if isinstance(p, dict)]
    # 同一页内按稳定 ID 去重，保留高德原始顺序。
    deduped: list[dict] = []
    seen: set[str] = set()
    for item in items:
        key = item.get("dedupeKey") or f"coord:{item['lat']},{item['lng']}:{item['name']}"
        if key in seen:
            continue
        seen.add(key)
        deduped.append(item)
    return deduped, total, data


@bp.get("/explore/")
def explore_page():
    template_path = Path(current_app.root_path) / "templates" / "explore.html"
    if template_path.exists():
        return render_template("explore.html")
    return current_app.response_class(
        "<h1>探索页模板缺失</h1>", status=500, mimetype="text/html; charset=utf-8"
    )


@bp.get("/api/explore/catalog")
def explore_catalog():
    return jsonify(catalog_payload())


@bp.get("/api/explore/reverse-geocode")
def explore_reverse_geocode():
    lat = _as_float(request.args.get("lat"))
    lng = _as_float(request.args.get("lng"))
    if lat is None or lng is None or not (-90 <= lat <= 90) or not (-180 <= lng <= 180):
        return jsonify({"error": "INVALID_LOCATION"}), 400
    data = _amap_get("/v3/geocode/regeo", {
        "location": f"{lng:.6f},{lat:.6f}",
        "extensions": "base",
    })
    if data.get("status") != "1" or not data.get("regeocodes"):
        return jsonify({"error": "GEOCODE_NOT_FOUND", "provider": data.get("info")}), 404
    item = data["regeocodes"][0]
    component = item.get("addressComponent") if isinstance(item.get("addressComponent"), dict) else {}
    city_name = component.get("city")
    if not isinstance(city_name, str) or not city_name:
        city_name = component.get("province")
    return jsonify({
        "name": item.get("formatted_address") or "当前位置",
        "address": item.get("formatted_address"),
        "lat": lat,
        "lng": lng,
        "adcode": component.get("adcode"),
        "provinceName": component.get("province"),
        "cityName": city_name,
        "districtName": component.get("district"),
    })


@bp.post("/api/explore/search")
def explore_search():
    if not _rate_allowed():
        return jsonify({"error": "SEARCH_RATE_LIMITED", "message": "搜索过于频繁，请稍后再试。"}), 429

    body = request.get_json(silent=True) or {}
    query, error = _validate_query(body)
    if error:
        payload, status = error
        return jsonify(payload), status

    cacheable_query = {k: v for k, v in query.items() if k != "selectedChipKeys"}
    cache_key = _cache_key(cacheable_query)
    now = time.time()
    cached = _SEARCH_CACHE.get(cache_key)
    if cached and now - cached[0] < _CACHE_TTL_SEC:
        return jsonify(cached[1])

    query_added_keys = [
        key for key in query["selectedChipKeys"]
        if CHIP_MAP[key]["queryBehavior"] in {"soft_query", "hard_filter"}
    ]
    removed_preferences: list[str] = []
    removed_secondary: str | None = None
    reason: str | None = None

    try:
        items, total, upstream = _upstream_search(
            query, include_secondary=True, query_chip_keys=query_added_keys
        )
        if not items and query_added_keys:
            removed_preferences = query_added_keys
            items, total, upstream = _upstream_search(
                query, include_secondary=True, query_chip_keys=[]
            )
            reason = "NO_RESULT_AFTER_SOFT_FILTERS"
        if not items and query.get("secondaryKey"):
            removed_secondary = query["secondaryKey"]
            items, total, upstream = _upstream_search(
                query, include_secondary=False, query_chip_keys=[]
            )
            reason = "NO_RESULT_AFTER_SECONDARY_FILTER"
    except Exception as exc:  # noqa: BLE001 - 上游网络/JSON 失败统一错误契约
        current_app.logger.warning("explore search failed: %s", exc)
        return jsonify({
            "error": "UPSTREAM_SEARCH_FAILED",
            "message": "地点搜索暂时不可用，请稍后重试或手动添加地点。",
        }), 502

    if upstream.get("status") != "1":
        return jsonify({
            "error": "UPSTREAM_SEARCH_FAILED",
            "provider": upstream.get("info"),
            "message": "地点搜索服务暂时失败，请稍后重试。",
        }), 502

    warnings: list[str] = []
    if not query.get("adcode"):
        warnings.append("adcode_missing")
    if any("city_mismatch" in item.get("warnings", []) for item in items):
        warnings.append("city_mismatch")

    page_size = query["pageSize"]
    has_more = len(items) >= page_size
    if total is not None:
        has_more = query["page"] * min(25, page_size) < total

    response = {
        "schemaVersion": 1,
        "catalogVersion": CATALOG_VERSION,
        "query": {
            "city": query["city"],
            "adcode": query["adcode"],
            "category": query["category"],
            "primaryKey": query["primaryKey"],
            "secondaryKey": query["secondaryKey"],
            "facets": query["facets"],
            "preferences": query["preferences"],
        },
        "items": items,
        "page": query["page"],
        "pageSize": page_size,
        "total": total,
        "hasMore": has_more,
        "relaxedFilters": {
            "applied": bool(removed_preferences or removed_secondary),
            "removedPreferences": removed_preferences,
            "removedSecondary": removed_secondary,
            "reason": reason,
        },
        "warnings": warnings,
        "fetchedAt": _now_iso(),
    }
    if _CACHE_TTL_SEC > 0:
        _SEARCH_CACHE[cache_key] = (now, response)
    return jsonify(response)
