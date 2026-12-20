"""高德地点详情适配：补充景点/餐厅照片、标签、推荐菜和子地点。"""
from __future__ import annotations

import os
import re
import time
from typing import Any

import requests

DETAIL_URL = "https://restapi.amap.com/v3/place/detail"
_CACHE_TTL_SECONDS = 6 * 60 * 60
_cache: dict[str, tuple[float, dict[str, Any]]] = {}


class PoiDetailError(RuntimeError):
    def __init__(self, code: str, message: str, status_code: int = 502):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


def _split_tags(value: Any) -> list[str]:
    if value is None or value == []:
        return []
    if isinstance(value, list):
        values = value
    else:
        text = str(value).replace("，", ",").replace("、", ",")
        values = text.split(",")
    out: list[str] = []
    for item in values:
        text = str(item).strip()
        if text and text not in out:
            out.append(text)
    return out


def _photo_urls(photos: Any) -> list[str]:
    if not isinstance(photos, list):
        return []
    urls: list[str] = []
    for photo in photos:
        if isinstance(photo, str):
            url = photo
        elif isinstance(photo, dict):
            url = photo.get("url") or photo.get("src") or ""
        else:
            url = ""
        url = str(url).strip()
        if url.startswith("http") and url not in urls:
            urls.append(url)
    return urls[:12]


def _children(items: Any) -> list[dict[str, Any]]:
    if not isinstance(items, list):
        return []
    result = []
    for child in items[:30]:
        if not isinstance(child, dict):
            continue
        name = str(child.get("name") or "").strip()
        if not name:
            continue
        result.append({
            "name": name,
            "type": str(child.get("type") or child.get("keytag") or "").strip(),
            "tag": _split_tags(child.get("tag")),
            "address": str(child.get("address") or "").strip(),
        })
    return result


def _booking_hints(poi: dict[str, Any], children: list[dict[str, Any]], events: list[dict[str, Any]]) -> list[str]:
    """只抽取高德明确返回的票务/预约文本，不根据缺字段推断政策。"""
    candidates: list[str] = []
    for value in _split_tags(poi.get("tag")):
        candidates.append(value)
    for block in [*children, *events]:
        candidates.append(str(block.get("name") or ""))
        candidates.extend(str(x) for x in block.get("tag") or [])

    hints: list[str] = []
    for text in candidates:
        text = re.sub(r"\s+", " ", str(text)).strip()
        if text and re.search(r"票|预约|预订|开放时间", text) and text not in hints:
            hints.append(text[:160])
    return hints[:8]


def parse_poi_detail(payload: dict[str, Any]) -> dict[str, Any]:
    pois = payload.get("pois") if isinstance(payload, dict) else None
    if not isinstance(pois, list) or not pois or not isinstance(pois[0], dict):
        raise PoiDetailError("POI_DETAIL_EMPTY", "高德未返回该地点详情。", 404)
    poi = pois[0]
    biz_ext = poi.get("biz_ext") if isinstance(poi.get("biz_ext"), dict) else {}

    open_time = biz_ext.get("open_time") or biz_ext.get("opentime2") or ""
    cost = biz_ext.get("cost")
    if isinstance(cost, list):
        cost = ""
    rating = biz_ext.get("rating") or poi.get("rating") or ""
    children = _children(poi.get("children"))
    events = _children(poi.get("event"))

    return {
        "source": "高德地图",
        "amapId": str(poi.get("id") or ""),
        "name": str(poi.get("name") or "").strip(),
        "type": str(poi.get("type") or "").strip(),
        "keyTag": str(poi.get("keytag") or "").strip(),
        "tags": _split_tags(poi.get("tag")),
        "address": str(poi.get("address") or "").strip(),
        "tel": str(poi.get("tel") or "").strip(),
        "rating": rating,
        "cost": str(cost or "").strip(),
        "openTime": str(open_time or "").strip(),
        "level": str(biz_ext.get("level") or "").strip(),
        "photos": _photo_urls(poi.get("photos")),
        "children": children,
        "events": events,
        "bookingHints": _booking_hints(poi, children, events),
        "updatedAt": str(poi.get("timestamp") or "").strip(),
    }


def fetch_amap_detail(amap_id: str) -> dict[str, Any]:
    poi_id = str(amap_id or "").strip()
    if not poi_id:
        raise PoiDetailError("POI_ID_REQUIRED", "缺少高德地点 ID。", 400)

    cached = _cache.get(poi_id)
    now = time.time()
    if cached and now - cached[0] < _CACHE_TTL_SECONDS:
        return cached[1]

    key = (os.getenv("AMAP_WEB_KEY") or "").strip()
    if not key:
        raise PoiDetailError("AMAP_KEY_MISSING", "未配置高德 Web 服务 Key。", 503)

    try:
        resp = requests.get(
            DETAIL_URL,
            params={"key": key, "id": poi_id, "extensions": "all"},
            timeout=12,
        )
        resp.raise_for_status()
        payload = resp.json()
    except (requests.RequestException, ValueError) as exc:
        raise PoiDetailError("POI_DETAIL_FAILED", "地点详情暂时查询失败。") from exc

    if str(payload.get("status")) != "1":
        raise PoiDetailError(
            "AMAP_DETAIL_ERROR",
            str(payload.get("info") or "高德地点详情接口返回异常。"),
            502,
        )

    detail = parse_poi_detail(payload)
    _cache[poi_id] = (now, detail)
    return detail
