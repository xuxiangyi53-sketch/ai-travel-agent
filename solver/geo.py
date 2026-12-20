"""地理距离与城市键工具。"""
from __future__ import annotations

import math
import re


def haversine_m(a: dict, b: dict) -> int:
    lat1, lng1 = float(a["lat"]), float(a["lng"])
    lat2, lng2 = float(b["lat"]), float(b["lng"])
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lng2 - lng1)
    x = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return int(round(2 * r * math.asin(math.sqrt(x))))


def normalize_city_name(name: str | None) -> str:
    if not name:
        return ""
    s = str(name).strip().lower()
    s = re.sub(r"\s+", "", s)
    for suffix in ("市", "地区", "自治州", "盟"):
        if s.endswith(suffix):
            s = s[: -len(suffix)]
    return s


def city_cache_key(adcode: str | None, city_name: str | None) -> str:
    if adcode:
        return f"adcode:{adcode}"
    return f"name:{normalize_city_name(city_name)}"


def city_scope_code(adcode: str | None) -> str | None:
    """返回用于同城判断的行政区划前缀；无法确认时返回 None。"""
    code = str(adcode or "").strip()
    if not re.fullmatch(r"\d{6}", code):
        return None
    # 直辖市的区/县可能使用不同的第三、四位，但仍属于同一城市。
    if code[:2] in {"11", "12", "31", "50"}:
        return code[:2]
    return code[:4]


def same_city_by_adcode(a: str | None, b: str | None) -> bool | None:
    left, right = city_scope_code(a), city_scope_code(b)
    if left is None or right is None:
        return None
    return left == right
