"""巷味旅行 cards_json v3 归一化与分类兜底。

只做服务端纯函数：稳定 ID、嵌套 taxonomy、taxonomy_meta、坐标和展示名补全。
不依赖 Flask request，方便单测和 Dify 联调。
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

from solver.hours import parse_reference_hours

TAXONOMY_VERSION = "travel-taxonomy-v1"
SCHEMA_VERSION = "3.0"
DOMAINS = ("sight", "food", "hotel")

_CATALOG_PATH = Path(__file__).resolve().parent / "static" / "travel" / "taxonomy-v1.json"


def load_taxonomy_catalog() -> dict[str, Any]:
    with _CATALOG_PATH.open("r", encoding="utf-8") as f:
        return json.load(f)


def _text(item: dict[str, Any], *keys: str) -> str:
    parts: list[str] = []
    for key in keys:
        value = item.get(key)
        if value is None:
            continue
        if isinstance(value, (list, tuple, set)):
            parts.extend(str(x) for x in value if x is not None)
        elif isinstance(value, dict):
            parts.append(json.dumps(value, ensure_ascii=False, sort_keys=True))
        else:
            parts.append(str(value))
    return " ".join(parts)


def _number(value: Any) -> float | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return None
    m = re.search(r"-?\d+(?:\.\d+)?", str(value).replace(",", ""))
    if not m:
        return None
    try:
        n = float(m.group(0))
    except ValueError:
        return None
    if not (-180 <= n <= 180):
        return None
    return n


def parse_coordinates(item: dict[str, Any]) -> tuple[float | None, float | None]:
    """返回 (lat, lng)，兼容 location=lng,lat、lat/lng、latitude/longitude。"""
    lat = _number(item.get("lat", item.get("latitude")))
    lng = _number(item.get("lng", item.get("lon", item.get("longitude"))))
    if lat is not None and lng is not None:
        if abs(lat) <= 90 and abs(lng) <= 180:
            return lat, lng
        # 极少数旧数据把顺序写反。
        if abs(lng) <= 90 and abs(lat) <= 180:
            return lng, lat

    location = item.get("location")
    if isinstance(location, str) and "," in location:
        a, b = location.split(",", 1)
        x, y = _number(a), _number(b)
        if x is not None and y is not None:
            if abs(y) <= 90 and abs(x) <= 180:
                return y, x
            if abs(x) <= 90 and abs(y) <= 180:
                return x, y
    if isinstance(location, (list, tuple)) and len(location) >= 2:
        x, y = _number(location[0]), _number(location[1])
        if x is not None and y is not None:
            if abs(y) <= 90 and abs(x) <= 180:
                return y, x
    return None, None


def _provider_and_native_id(item: dict[str, Any], domain: str) -> tuple[str, str | None]:
    explicit_provider = str(
        item.get("provider") or item.get("sourceProvider") or item.get("platform") or ""
    ).strip().lower()
    for key in (
        "sourceId", "providerId", "poiId", "id", "amapId", "hotelId",
        "meituanId", "mtId", "rollinggoId",
    ):
        value = item.get(key)
        if value not in (None, "", 0):
            text = str(value).strip()
            if text:
                if ":" in text and key in {"sourceId", "poiId"}:
                    provider, native = text.split(":", 1)
                    return provider or explicit_provider or "src", native or text
                provider = explicit_provider
                if not provider:
                    if key in {"hotelId", "rollinggoId"} or domain == "hotel":
                        provider = "rollinggo"
                    elif key in {"meituanId", "mtId"}:
                        provider = "meituan"
                    else:
                        provider = "amap"
                return provider, text

    text = _text(item, "tags", "category", "source", "platform")
    if "美团" in text or "meituan" in text.lower():
        return "meituan", None
    if "rollinggo" in text.lower() or "酒店" in text:
        return "rollinggo", None
    return "amap", None


def _fingerprint(domain: str, name: str, lat: float | None, lng: float | None, address: str) -> str:
    coord = ""
    if lat is not None and lng is not None:
        coord = f"{lat:.5f},{lng:.5f}"
    basis = "|".join([
        domain,
        re.sub(r"\s+", "", name.lower()),
        coord,
        re.sub(r"\s+", "", str(address or "").lower())[:80],
    ])
    return "fp:" + hashlib.sha1(basis.encode("utf-8")).hexdigest()[:16]


def build_source_and_poi_key(
    domain: str,
    item: dict[str, Any],
) -> tuple[str, str]:
    provider, native_id = _provider_and_native_id(item, domain)
    name = str(item.get("name") or item.get("title") or "").strip()
    address = str(item.get("address") or item.get("addr") or "").strip()
    lat, lng = parse_coordinates(item)
    if native_id:
        source_id = f"{provider}:{native_id}"
    else:
        source_id = _fingerprint(domain, name, lat, lng, address)
    poi_key = f"{domain}:{source_id}"
    return source_id, poi_key


CATALOG = load_taxonomy_catalog()
_PRIMARY_INDEX: dict[str, dict[str, dict[str, Any]]] = {}
_SECONDARY_TO_PRIMARY: dict[str, dict[str, str]] = {}
for _domain, _conf in CATALOG["domains"].items():
    _PRIMARY_INDEX[_domain] = {}
    for _p in _conf.get("primary", []):
        _PRIMARY_INDEX[_domain][_p["code"]] = _p
        for _s in _p.get("secondary", []):
            _SECONDARY_TO_PRIMARY.setdefault(_domain, {})[_s["code"]] = _p["code"]

# 中文 label -> code，供 Dify 仍输出中文时兼容。
_LABEL_TO_CODE: dict[str, dict[str, str]] = {}
_SECONDARY_LABEL_TO_CODE: dict[str, dict[str, tuple[str, str]]] = {}
_FILTER_GROUPS: dict[str, dict[str, dict[str, Any]]] = {}
for _domain, _conf in CATALOG["domains"].items():
    _LABEL_TO_CODE[_domain] = {}
    _SECONDARY_LABEL_TO_CODE[_domain] = {}
    _FILTER_GROUPS[_domain] = {}
    for _p in _conf.get("primary", []):
        _LABEL_TO_CODE[_domain][_p["label"]] = _p["code"]
        for _s in _p.get("secondary", []):
            _LABEL_TO_CODE[_domain][_s["label"]] = _s["code"]
            _SECONDARY_LABEL_TO_CODE[_domain][_s["label"]] = (_p["code"], _s["code"])
    for _group in _conf.get("filters", []):
        _FILTER_GROUPS[_domain][_group["key"]] = {
            "selection": _group.get("selection", "single"),
            "codes": {o["code"] for o in _group.get("options", [])},
            "labels": {o["label"]: o["code"] for o in _group.get("options", [])},
        }


def _infer_taxonomy(domain: str, text: str) -> tuple[str | None, str | None, list[str]]:
    """基于名称/标签的轻量兜底；Dify 正确输出时不会依赖这里。"""
    t = text.lower()
    rules: list[tuple[str, str, tuple[str, ...]]] = []
    if domain == "sight":
        rules = [
            ("night_tour_show", "night_market", ("夜市", "夜景市集", "星光夜市")),
            ("night_tour_show", "light_show", ("灯光秀", "光影秀", "夜游")),
            ("night_tour_show", "live_show", ("实景演出", "演出", "千古情", "印象")),
            ("ice_snow_wellness", "hot_spring", ("温泉",)),
            ("ice_snow_wellness", "ski", ("滑雪", "雪场")),
            ("ice_snow_wellness", "summer_wellness", ("避暑", "康养", "负氧离子")),
            ("rural_pastoral", "picking_farm", ("采摘", "农庄", "农场", "果园")),
            ("rural_pastoral", "flower_terrace", ("梯田", "花海", "花田")),
            ("rural_pastoral", "village_homestay", ("古村", "村寨", "民宿村")),
            ("theme_park", "zoo_aquarium", ("动物园", "海洋馆", "水族馆", "野生动物世界")),
            ("theme_park", "amusement_park", ("游乐园", "乐园", "欢乐谷", "游乐场")),
            ("theme_park", "family_park", ("亲子乐园", "儿童乐园")),
            ("history", "museum_red", ("博物馆", "纪念馆", "红色", "遗址")),
            ("history", "temple_historic_site", ("寺", "庙", "古塔", "古迹", "古城墙")),
            ("history", "ancient_town_village", ("古镇", "古城", "古村", "那柯里", "茶马古道")),
            ("nature", "canyon_waterfall", ("瀑布", "峡谷", "溪谷")),
            ("nature", "forest_grassland", ("森林公园", "森林", "草原", "茶山", "山林", "国家公园")),
            ("nature", "lake_mountain_sea", ("山", "湖", "海", "岛", "江", "河", "茶林")),
            ("city_leisure", "business_night_view", ("商圈", "步行街", "夜景", "购物公园")),
            ("city_leisure", "park_greenway", ("公园", "湿地", "绿道", "栈道")),
            ("city_leisure", "landmark_block", ("地标", "街区", "大道", "广场", "4a景区", "3a景区", "景区", "风景名胜", "旅游景点", "观景点")),
        ]
    elif domain == "food":
        rules = [
            ("food_street", "night_market_food", ("夜市", "美食街", "小吃街")),
            ("food_street", "snack_street", ("小吃街",)),
            ("food_street", "food_market", ("美食城", "美食市集", "市集")),
            ("vegetarian_halal", "halal", ("清真", "回族", "牛羊肉")),
            ("vegetarian_halal", "vegetarian", ("素食", "素斋")),
            ("vegetarian_halal", "wellness_meal", ("养生", "药膳", "菌子")),
            ("foreign_cuisine", "japanese_korean", ("日料", "寿司", "拉面", "韩餐", "烤肉")),
            ("foreign_cuisine", "southeast_asian", ("泰餐", "东南亚", "越南", "老挝", "缅甸")),
            ("foreign_cuisine", "western", ("西餐", "牛排", "披萨", "咖啡西餐")),
            ("dessert_drink", "ice_cream", ("冰淇淋", "雪糕")),
            ("dessert_drink", "pastry", ("糕点", "甜品", "蛋糕", "烘焙")),
            ("dessert_drink", "coffee_tea", ("咖啡", "奶茶", "茶饮", "茶馆", "果汁")),
            ("hotpot_bbq", "shabu", ("涮锅", "小火锅", "豆汤米干")),
            ("hotpot_bbq", "bbq", ("烧烤", "烤肉", "烤鸡", "烤鱼")),
            ("hotpot_bbq", "hotpot", ("火锅", "干锅")),
            ("snack_fastfood", "breakfast_night_snack", ("早餐", "夜宵", "烧烤早点", "豆浆", "油条")),
            ("snack_fastfood", "noodles", ("米线", "米干", "面条", "饵丝", "卷粉")),
            ("snack_fastfood", "local_snack", ("小吃", "粑粑", "凉粉", "豆腐", "烧烤")),
            ("local_cuisine", "ethnic_cuisine", ("傣味", "傣族", "哈尼", "彝族", "民族菜", "手抓饭")),
            ("local_cuisine", "regional_cuisine", ("川菜", "湘菜", "粤菜", "东北菜", "菜系")),
            ("local_cuisine", "local_dish", ("本地菜", "农家菜", "云南菜", "普洱菜", "菜", "餐厅", "饭店")),
        ]
    else:
        rules = [
            ("campsite", "tent_camp", ("帐篷", "露营", "营地")),
            ("campsite", "rv_camp", ("房车",)),
            ("campsite", "special_stay", ("树屋", "星空房", "特色住宿")),
            ("apartment", "villa", ("别墅", "villa")),
            ("apartment", "serviced_apartment", ("服务公寓", "公寓酒店")),
            ("apartment", "short_rent_apartment", ("公寓", "短租", "民宿套房")),
            ("hostel_inn", "youth_hostel", ("青年旅舍", "青旅", "背包客")),
            ("hostel_inn", "ancient_inn", ("客栈", "古城客栈")),
            ("hostel_inn", "family_inn", ("家庭旅馆", "民宿客栈")),
            ("resort", "hot_spring_resort", ("温泉度假",)),
            ("resort", "beach_resort", ("海滨度假", "海景度假")),
            ("resort", "ski_resort", ("滑雪度假",)),
            ("homestay", "designer_homestay", ("设计师民宿", "设计民宿")),
            ("homestay", "view_homestay", ("海景民宿", "山景民宿", "观景民宿")),
            ("homestay", "rural_homestay", ("民宿", "农家院", "村寨")),
            ("hotel", "luxury_resort", ("五星", "豪华", "高端", "度假酒店", "国际酒店")),
            ("hotel", "mid_business", ("商务酒店", "中端", "全季", "亚朵", "维也纳")),
            ("hotel", "economy", ("快捷", "如家", "汉庭", "7天", "经济型", "宾馆")),
        ]

    for primary, secondary, keywords in rules:
        if any(k.lower() in t for k in keywords):
            return primary, secondary, ["keyword_fallback"]

    # 只命中一级名时也可归类。
    for code, conf in _PRIMARY_INDEX.get(domain, {}).items():
        if conf["label"] in text:
            return code, None, ["primary_label_fallback"]
    return None, None, []


def _clean_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (list, tuple, set)):
        return " ".join(str(x) for x in value if x is not None)
    if isinstance(value, dict):
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    return str(value)


def _fee_info(item: dict[str, Any], text: str = "") -> dict[str, Any]:
    """返回免费/收费/未知三态；空票价不能被当成免费。"""
    explicit = str(
        item.get("ticketType") or item.get("feeType") or item.get("ticketStatus") or ""
    ).strip().lower()
    note = _clean_text(item.get("ticketNote") or item.get("feeNote") or item.get("ticketInfo"))
    combined = f"{text} {note}"
    price = item.get("ticketPrice")
    if price in (None, ""):
        price = item.get("ticket")
    if price in (None, ""):
        price = item.get("cost")
    amount = _number(price)

    if explicit in {"free", "0", "免费", "免票"} or amount == 0 or any(
        k in combined for k in ("免费", "免门票", "免票", "无需门票", "不收门票", "0元门票")
    ):
        fee_type = "free"
    elif explicit in {"paid", "charge", "收费", "购票"} or (amount is not None and amount > 0):
        fee_type = "paid"
    elif any(k in combined for k in ("门票价格", "票价：", "票价:", "收费门票", "门票￥", "门票¥")) and re.search(r"\d", combined):
        fee_type = "paid"
    else:
        fee_type = "unknown"

    return {
        "type": fee_type,
        "price": amount if fee_type == "paid" and amount is not None and amount > 0 else None,
        "note": note[:300],
    }


def _reservation_info(item: dict[str, Any], text: str = "") -> dict[str, Any]:
    raw = item.get("reservationRequired")
    if raw is None:
        raw = item.get("needReservation") or item.get("reservation")
    note = _clean_text(item.get("reservationNote") or item.get("bookingNote"))
    combined = f"{text} {note}"

    if isinstance(raw, bool):
        status = "required" if raw else "unknown"
    else:
        raw_text = str(raw or "").strip().lower()
        if raw_text in {"yes", "true", "1", "required", "需预约", "需要预约"}:
            status = "required"
        elif raw_text in {"no", "false", "0", "none", "无需预约"}:
            status = "none"
        elif any(k in combined for k in ("无需预约", "免预约", "不需要预约", "不用预约", "无需预订")):
            status = "none"
        elif any(k in combined for k in ("需预约", "需要预约", "请提前预约", "提前预约", "预约入园", "实名预约", "需提前预订", "请提前预订")):
            status = "required"
        elif any(k in combined for k in ("可预约", "可预订", "预约订座", "在线预约", "预约电话", "可订座")):
            status = "available"
        else:
            status = "unknown"

    return {"status": status, "note": note[:300]}


def _hours_info(item: dict[str, Any]) -> dict[str, Any]:
    raw = item.get("openTime") or item.get("businessHours") or item.get("openingHours") or item.get("opentime")
    text = re.sub(r"\s+", " ", _clean_text(raw)).strip()
    if not text:
        return {"status": "unknown", "text": "", "lateEntry": "", "referenceOnly": False}
    all_day = bool(re.search(r"24\s*小时|全天开放|全天候|全天营业", text, re.I))
    status = "all_day" if all_day else "scheduled"
    parsed = parse_reference_hours(text, source="travel_card")
    reference_only = bool(
        not all_day
        and parsed
        and parsed.get("kind") == "open_window"
        and parsed.get("referenceOnly") is True
    )
    late_match = re.search(r"((?:最晚|最迟|停止|截止)[^，,；;。)]{0,30}(?:入园|入场|进入|检票|接待)?)", text)
    return {
        "status": status,
        "text": text[:500],
        "lateEntry": late_match.group(1).strip() if late_match else "",
        "referenceOnly": reference_only,
    }


SCORE_WEIGHTS = {"reputation": 0.35, "fit": 0.30, "value": 0.20, "completeness": 0.15}


def _score_number(value: Any) -> float | None:
    n = _number(value)
    if n is None:
        return None
    if 0 < n <= 5:
        n *= 20
    return max(0.0, min(100.0, n))


def _heuristic_scores(
    domain: str,
    item: dict[str, Any],
    taxonomy: dict[str, Any],
    fee: dict[str, Any],
    reservation: dict[str, Any],
    hours: dict[str, Any],
) -> dict[str, float]:
    rating = _number(item.get("rating"))
    reputation = rating / 5 * 100 if rating is not None and 0 <= rating <= 5 else 70.0

    facets = taxonomy.get("facets") if isinstance(taxonomy.get("facets"), dict) else {}
    tags = taxonomy.get("featureTags") if isinstance(taxonomy.get("featureTags"), list) else []
    fit = 60.0
    fit += 15 if taxonomy.get("primaryCode") else 0
    fit += 10 if taxonomy.get("secondaryCode") else 0
    fit += min(15.0, 5.0 * (len(facets) + len(tags)))
    fit = min(100.0, fit)

    price = _number(item.get("cost") or item.get("price") or item.get("avgPrice"))
    if domain == "sight":
        if fee["type"] == "free":
            value = 90.0
        elif fee["type"] == "paid":
            value = 74.0
        else:
            value = 66.0
    elif price is not None:
        if domain == "food":
            value = 88.0 if price < 40 else 80.0 if price < 100 else 72.0
        else:
            value = 86.0 if price < 200 else 80.0 if price < 450 else 72.0
    else:
        value = 64.0

    has = lambda *keys: any(str(item.get(k) or "").strip() for k in keys)  # noqa: E731
    if domain == "sight":
        checks = [
            (8, has("name")), (18, has("image", "cover", "photoUrl")),
            (14, has("address")), (12, has("location", "lat")),
            (14, hours["status"] != "unknown"), (10, fee["type"] != "unknown"),
            (5, has("tel")), (7, bool(taxonomy.get("secondaryCode"))),
            (6, reservation["status"] != "unknown" or has("ticketNote")),
            (6, has("feature", "highlights", "description", "intro", "tips")),
        ]
    elif domain == "food":
        checks = [
            (8, has("name")), (18, has("image", "cover", "photoUrl")),
            (14, has("address")), (12, has("location", "lat")),
            (14, hours["status"] != "unknown"), (14, price is not None),
            (5, has("tel")), (7, bool(taxonomy.get("secondaryCode"))),
            (8, bool(tags)),
        ]
    else:
        checks = [
            (8, has("name")), (16, has("image", "cover", "photoUrl")),
            (12, has("address")), (10, has("location", "lat")),
            (16, price is not None), (4, has("tel")),
            (6, bool(taxonomy.get("secondaryCode"))), (14, has("amenities", "tags")),
            (8, bool(tags)), (6, has("priceNote", "bookingUrl", "cancelPolicy")),
        ]
    completeness = float(sum(weight for weight, ok in checks if ok))
    return {
        "reputation": round(reputation, 1),
        "fit": round(fit, 1),
        "value": round(value, 1),
        "completeness": round(completeness, 1),
    }


def build_score_info(
    domain: str,
    item: dict[str, Any],
    taxonomy: dict[str, Any],
    fee: dict[str, Any],
    reservation: dict[str, Any],
    hours: dict[str, Any],
) -> dict[str, Any]:
    heuristic = _heuristic_scores(domain, item, taxonomy, fee, reservation, hours)
    raw_details = item.get("scoreDetails")
    if not isinstance(raw_details, dict):
        raw_details = item.get("scores") if isinstance(item.get("scores"), dict) else {}

    aliases = {
        "reputation": ("reputation", "reputationScore", "口碑", "口碑分"),
        "fit": ("fit", "fitScore", "matchScore", "适配度", "匹配度"),
        "value": ("value", "valueScore", "costScore", "费用", "性价比"),
        "completeness": ("completeness", "infoScore", "informationScore", "信息完整度", "完整度"),
    }
    components: dict[str, float] = {}
    provided: list[str] = []
    for key, names in aliases.items():
        value = None
        for name in names:
            if name in raw_details:
                value = _score_number(raw_details.get(name))
                if value is not None:
                    break
        if value is None:
            value = heuristic[key]
        else:
            provided.append(key)
        components[key] = round(value, 1)

    if len(provided) == len(SCORE_WEIGHTS):
        source = "dify_rubric"
    elif provided:
        source = "mixed"
    else:
        source = "heuristic"

    total = round(sum(components[k] * w for k, w in SCORE_WEIGHTS.items()), 1)
    return {
        "total": total,
        "scale": 100,
        "source": source,
        "weights": SCORE_WEIGHTS,
        "components": components,
        "providedComponents": provided,
    }


def _infer_facets(
    domain: str,
    item: dict[str, Any],
    text: str,
    primary_code: str | None = None,
) -> tuple[dict[str, Any], list[str]]:
    facets: dict[str, Any] = {}
    tags: list[str] = []
    t = text.lower()

    def put(key: str, value: Any) -> None:
        if value not in (None, "", []):
            facets[key] = value

    def add_multi(key: str, value: str) -> None:
        if not value:
            return
        current = facets.setdefault(key, [])
        if not isinstance(current, list):
            current = [current]
            facets[key] = current
        if value not in current:
            current.append(value)

    if domain == "sight":
        fee = _fee_info(item, text)
        if fee["type"] != "unknown":
            put("fee", fee["type"])

        indoor_words = ("室内", "博物馆", "纪念馆", "海洋馆", "美术馆", "展览馆", "科技馆", "图书馆")
        outdoor_words = (
            "公园", "广场", "山", "湖", "河", "江", "海", "海滩", "森林", "峡谷", "瀑布",
            "草原", "户外", "景区", "古迹", "寺庙", "寺", "古塔", "古城", "古村", "村寨",
            "栈道", "湿地", "观景点", "风景名胜", "旅游景点", "水上活动",
        )
        if any(k in text for k in indoor_words):
            put("environment", "indoor")
        elif any(k in text for k in outdoor_words):
            put("environment", "outdoor")

        family_words = ("亲子", "儿童", "遛娃", "动物园", "乐园", "水上活动", "海洋馆", "游乐园", "孩子")
        couple_words = ("情侣", "浪漫", "约会", "夜景", "海滩", "观景台", "打卡点")
        if any(k in text for k in family_words):
            tags.append("family")
        if any(k in text for k in couple_words):
            tags.append("couple")
        if _reservation_info(item, text)["status"] == "required":
            tags.append("reservation_required")

    elif domain == "food":
        cost = _number(item.get("cost") or item.get("avgPrice") or item.get("price"))
        if cost is not None and cost > 0:
            put("priceLevel", "low" if cost < 40 else "mid" if cost < 100 else "high")
        elif any(k in text for k in ("人均低", "便宜", "小吃")):
            put("priceLevel", "low")
        elif any(k in text for k in ("高端", "人均高")):
            put("priceLevel", "high")
        if any(k in text for k in ("辣", "火锅", "烧烤", "烤串", "川菜", "湘菜", "傣味", "傣菜")):
            put("taste", "spicy")
        elif any(k in text for k in ("清淡", "粤菜", "甜品", "奶茶", "咖啡", "茶", "素食", "米线", "米干")):
            put("taste", "light")

        local_words = (
            "本地特色", "特色菜", "老字号", "民族", "傣味", "傣菜", "云南菜", "云贵",
            "本地菜", "小吃", "米线", "米干", "饵丝", "凉粉", "糯米饭", "烧烤",
            "火锅", "烤肉", "烤串", "川菜", "重庆菜", "江湖菜", "小面", "酸辣粉", "抄手",
        )
        local_primary = primary_code in {"local_cuisine", "snack_fastfood", "hotpot_bbq"}
        if local_primary or any(k in text for k in local_words):
            tags.append("local_specialty")
        # 美团/高德餐饮 POI 默认是可到店堂食的餐厅；明确仅外带/外卖时不默认堂食。
        if not any(k in text for k in ("仅外卖", "只做外卖", "外卖档口")):
            tags.append("dine_in")
        if any(k in text for k in ("外带", "打包", "外卖")):
            tags.append("takeout")
        if any(k in text for k in ("排队", "等位", "需排队", "排队较长")):
            tags.append("queue_expected")
        if _reservation_info(item, text)["status"] in {"available", "required"}:
            tags.append("reservable")

    else:
        price = _number(item.get("price") or item.get("minPrice"))
        if price is not None and price > 0:
            put("priceLevel", "low" if price < 200 else "mid" if price < 450 else "high")
        if any(k in text for k in ("景区", "景点旁", "山景", "海景", "古城内", "古镇内")):
            add_multi("locationFeature", "near_scenic")
        if any(k in text for k in ("市区", "市中心", "商圈", "步行街", "解放碑")):
            add_multi("locationFeature", "downtown")
        if any(k in text for k in ("地铁", "车站", "交通方便", "近机场", "近高铁", "高铁站")):
            add_multi("locationFeature", "transport_convenient")
        if any(k in text for k in ("亲子", "儿童", "家庭房")):
            add_multi("crowd", "family")
        if any(k in text for k in ("情侣", "浪漫", "大床")):
            add_multi("crowd", "couple")
        if any(k in text for k in ("商务", "出差", "会议室")):
            add_multi("crowd", "business")
        if any(k in text for k in ("停车", "停车场")):
            add_multi("facility", "parking")
        if any(k in text for k in ("泳池", "游泳池", "温泉池")):
            add_multi("facility", "pool")
        if any(k in text for k in ("宠物", "可带狗", "可带宠物", "允许宠物")):
            add_multi("facility", "pet_friendly")
        if any(k in text for k in ("免费取消", "可退改", "随时退", "免费退")):
            add_multi("feature", "free_cancellation")

    # 去重并遵守存储标签上限。
    deduped: list[str] = []
    for tag in tags:
        if tag not in deduped:
            deduped.append(tag)
    return facets, deduped[: CATALOG.get("storedFeatureTagLimit", 5)]


def _valid_taxonomy_code(domain: str, primary: Any, secondary: Any) -> tuple[bool, str | None]:
    if not isinstance(primary, str) or primary not in _PRIMARY_INDEX.get(domain, {}):
        return False, "invalid_primary"
    if secondary in (None, ""):
        return True, None
    allowed = {s["code"] for s in _PRIMARY_INDEX[domain][primary].get("secondary", [])}
    if secondary not in allowed:
        return False, "invalid_secondary_parent"
    return True, None


def _canonical_filter_values(domain: str, group_key: str, value: Any) -> list[str]:
    group = _FILTER_GROUPS.get(domain, {}).get(group_key)
    if not group or value in (None, "", []):
        return []
    values = value if isinstance(value, (list, tuple, set)) else [value]
    result: list[str] = []
    for raw in values:
        text_value = str(raw or "").strip()
        if not text_value:
            continue
        code = text_value if text_value in group["codes"] else text_value.lower()
        if code not in group["codes"]:
            code = group["labels"].get(text_value) or group["labels"].get(text_value.lower())
        if code and code not in result:
            result.append(code)
    return result


def normalize_taxonomy(domain: str, item: dict[str, Any], text: str) -> tuple[dict[str, Any], list[str]]:
    warnings: list[str] = []
    raw = item.get("taxonomy") if isinstance(item.get("taxonomy"), dict) else {}
    primary = raw.get("primaryCode") or raw.get("primary")
    secondary = raw.get("secondaryCode") or raw.get("secondary")
    status = str(raw.get("status") or "").strip()

    # 兼容 Dify 中文分类输出，但不把中文作为最终 code。
    if isinstance(primary, str) and primary in _LABEL_TO_CODE.get(domain, {}):
        primary = _LABEL_TO_CODE[domain][primary]
    if isinstance(secondary, str) and secondary in _LABEL_TO_CODE.get(domain, {}):
        mapped = _SECONDARY_LABEL_TO_CODE.get(domain, {}).get(secondary)
        if mapped:
            primary = primary if primary in _PRIMARY_INDEX[domain] else mapped[0]
            secondary = mapped[1]

    valid, reason = _valid_taxonomy_code(domain, primary, secondary)
    inferred_primary = inferred_secondary = None
    inferred_facets: dict[str, Any] = {}
    inferred_tags: list[str] = []
    if not valid:
        if primary or secondary:
            warnings.append("TAXONOMY_INVALID_ENUM:" + str(reason))
        inferred_primary, inferred_secondary, _ = _infer_taxonomy(domain, text)
        if inferred_primary:
            primary, secondary = inferred_primary, inferred_secondary
            status = "classified"
        else:
            primary = secondary = None
            status = "invalid" if raw and (raw.get("primaryCode") or raw.get("primary")) else "unknown"
    else:
        # 二级必须从属于一级；非法父子关系修复为只保留一级。
        if secondary and _SECONDARY_TO_PRIMARY.get(domain, {}).get(secondary) != primary:
            warnings.append("TAXONOMY_INVALID_SECONDARY_PARENT")
            secondary = None
        status = status if status in {"classified", "unknown", "invalid", "failed"} else "classified"

    inferred_facets, inferred_tags = _infer_facets(domain, item, text, primary)
    raw_facets = raw.get("facets") if isinstance(raw.get("facets"), dict) else {}

    facets: dict[str, Any] = {}
    for group_key, value in inferred_facets.items():
        group = _FILTER_GROUPS.get(domain, {}).get(group_key)
        if not group:
            continue
        values = _canonical_filter_values(domain, group_key, value)
        if not values:
            continue
        facets[group_key] = values if group["selection"] == "multi" else values[0]

    # Dify 显式值优先；多选组合并，单选覆盖推断值。中文 label 统一转 code。
    for group_key, raw_value in raw_facets.items():
        group = _FILTER_GROUPS.get(domain, {}).get(group_key)
        if not group:
            continue
        values = _canonical_filter_values(domain, group_key, raw_value)
        if not values:
            continue
        if group["selection"] == "multi":
            merged = list(facets.get(group_key) or [])
            for code in values:
                if code not in merged:
                    merged.append(code)
            facets[group_key] = merged
        else:
            facets[group_key] = values[0]

    raw_tags = raw.get("featureTags") if isinstance(raw.get("featureTags"), list) else []
    feature_values = [
        *inferred_tags,
        *(_canonical_filter_values(domain, "feature", tag) for tag in raw_tags),
        facets.get("feature", []),
    ]
    feature_tags: list[str] = []
    for value in feature_values:
        for code in (value if isinstance(value, list) else [value]):
            if code and code not in feature_tags:
                feature_tags.append(str(code))
    feature_tags = feature_tags[: CATALOG.get("storedFeatureTagLimit", 5)]
    if feature_tags:
        facets["feature"] = feature_tags

    taxonomy = {
        "domain": domain,
        "primaryCode": primary,
        "secondaryCode": secondary,
        "facets": facets,
        "featureTags": feature_tags,
        "status": status or ("classified" if primary else "unknown"),
        "statusReason": raw.get("statusReason") if status != "classified" else None,
        "taxonomyVersion": TAXONOMY_VERSION,
    }
    return taxonomy, warnings


def taxonomy_display_names(taxonomy: dict[str, Any]) -> tuple[str | None, str | None]:
    domain = taxonomy.get("domain") or ""
    p_code = taxonomy.get("primaryCode")
    s_code = taxonomy.get("secondaryCode")
    p = _PRIMARY_INDEX.get(domain, {}).get(p_code or "", {})
    primary_name = p.get("label")
    secondary_name = None
    for s in p.get("secondary", []):
        if s.get("code") == s_code:
            secondary_name = s.get("label")
            break
    return primary_name, secondary_name


def default_stay_min(domain: str, taxonomy: dict[str, Any] | None = None) -> int:
    if domain == "sight":
        return 120
    if domain == "hotel":
        return 0
    primary = (taxonomy or {}).get("primaryCode")
    if primary in {"snack_fastfood", "dessert_drink"}:
        return 30
    return 90


def normalize_domain_item(item: Any, domain: str) -> dict[str, Any] | None:
    if not isinstance(item, dict):
        return None
    normalized = dict(item)
    normalized["domain"] = domain
    text = _text(
        normalized, "name", "title", "tags", "category", "feature",
        "intro", "description", "desc", "highlights", "cuisine", "type",
        "openTime", "ticketNote", "address", "amenities", "priceNote",
        "reservationNote", "cancelPolicy", "tips",
    )
    source_id, poi_key = build_source_and_poi_key(domain, normalized)
    normalized["sourceId"] = source_id
    normalized["poiKey"] = poi_key

    lat, lng = parse_coordinates(normalized)
    if lat is not None and lng is not None:
        normalized["lat"] = lat
        normalized["lng"] = lng
        normalized["location"] = f"{lng:.6f},{lat:.6f}"

    taxonomy, warnings = normalize_taxonomy(domain, normalized, text)

    fee = {"type": "unknown", "price": None, "note": ""}
    if domain == "sight":
        fee = _fee_info(normalized, text)
        if fee["type"] == "unknown" and taxonomy.get("facets", {}).get("fee") in {"free", "paid"}:
            fee["type"] = taxonomy["facets"]["fee"]
        if fee["type"] != "unknown":
            taxonomy.setdefault("facets", {})["fee"] = fee["type"]

    reservation = _reservation_info(normalized, text)
    if reservation["status"] == "unknown":
        feature_tags = taxonomy.get("featureTags", [])
        if "reservation_required" in feature_tags:
            reservation["status"] = "required"
        elif "reservable" in feature_tags:
            reservation["status"] = "available"

    if domain == "sight" and reservation["status"] == "required":
        tags = taxonomy.setdefault("featureTags", [])
        if "reservation_required" not in tags and len(tags) < CATALOG.get("storedFeatureTagLimit", 5):
            tags.append("reservation_required")
            taxonomy.setdefault("facets", {})["feature"] = list(tags)
    if domain == "food" and reservation["status"] in {"available", "required"}:
        tags = taxonomy.setdefault("featureTags", [])
        if "reservable" not in tags and len(tags) < CATALOG.get("storedFeatureTagLimit", 5):
            tags.append("reservable")
            taxonomy.setdefault("facets", {})["feature"] = list(tags)

    hours_info = _hours_info(normalized)
    score_info = build_score_info(domain, normalized, taxonomy, fee, reservation, hours_info)

    normalized["taxonomy"] = taxonomy
    normalized["feeInfo"] = fee
    normalized["reservationInfo"] = reservation
    normalized["hoursInfo"] = hours_info
    normalized["scoreInfo"] = score_info
    if normalized.get("recommendScore") is not None:
        normalized["sourceRecommendScore"] = normalized.get("recommendScore")
    normalized["recommendScore"] = score_info["total"]
    primary_name, secondary_name = taxonomy_display_names(taxonomy)
    normalized["primaryCategoryName"] = primary_name
    normalized["secondaryCategoryName"] = secondary_name
    normalized.setdefault("stayMin", default_stay_min(domain, taxonomy))
    if warnings:
        normalized.setdefault("_normalizeWarnings", []).extend(warnings)
    return normalized


def _empty_counts() -> dict[str, int]:
    return {"sourceItemCounts": 0, "classified": 0, "unknown": 0, "invalid": 0, "failed": 0}


def normalize_cards_json(raw: Any) -> tuple[dict[str, Any], dict[str, Any]]:
    """归一化 Dify cards_json；支持 cards envelope 和 sights/foods/hotels 对象。"""
    if not isinstance(raw, dict):
        raw = {"cards": []}
    result = dict(raw)
    meta: dict[str, Any] = {
        "schemaVersion": SCHEMA_VERSION,
        "taxonomyVersion": TAXONOMY_VERSION,
        "sourceItemCounts": {d: 0 for d in DOMAINS},
        "classified": {d: 0 for d in DOMAINS},
        "unknown": {d: 0 for d in DOMAINS},
        "invalid": {d: 0 for d in DOMAINS},
        "failed": {d: 0 for d in DOMAINS},
        "orphanRefs": [],
        "warnings": [],
        "sourceIdToPoiKey": {},
    }

    def consume(domain: str, container: Any) -> list[dict[str, Any]]:
        if isinstance(container, dict) and "items" in container:
            items = container.get("items")
            wrapper = dict(container)
        elif isinstance(container, list):
            items = container
            wrapper = {"items": []}
        else:
            return []
        if not isinstance(items, list):
            wrapper["items"] = []
            return []
        normalized_items: list[dict[str, Any]] = []
        for raw_item in items:
            item = normalize_domain_item(raw_item, domain)
            if item is None:
                meta["warnings"].append(f"invalid_{domain}_item")
                continue
            normalized_items.append(item)
            meta["sourceItemCounts"][domain] += 1
            status = item["taxonomy"]["status"]
            if status in {"classified", "unknown", "invalid", "failed"}:
                meta[status][domain] += 1
            else:
                meta["unknown"][domain] += 1
            meta["sourceIdToPoiKey"][item["sourceId"]] = item["poiKey"]
            for warning in item.pop("_normalizeWarnings", []):
                meta["warnings"].append(warning)
        wrapper["items"] = normalized_items
        return wrapper

    type_to_domain = {
        "sights": "sight", "sight": "sight", "attractions": "sight", "景点": "sight",
        "foods": "food", "food": "food", "restaurants": "food", "美食": "food",
        "hotels": "hotel", "hotel": "hotel", "住宿": "hotel",
    }

    if isinstance(result.get("cards"), list):
        new_cards = []
        for block in result["cards"]:
            if not isinstance(block, dict):
                continue
            block_type = str(block.get("type") or block.get("domain") or "").strip()
            domain = type_to_domain.get(block_type) or type_to_domain.get(block_type.lower())
            if domain:
                block = consume(domain, block)
                block["type"] = {
                    "sight": "sights", "food": "foods", "hotel": "hotels"
                }[domain]
            new_cards.append(block)
        result["cards"] = new_cards

    for key, domain in (("sights", "sight"), ("foods", "food"), ("hotels", "hotel")):
        if key in result:
            result[key] = consume(domain, result[key])

    total = sum(meta["sourceItemCounts"].values())
    classified_total = sum(meta["classified"].values())
    if total and classified_total + sum(meta[k][d] for k in ("unknown", "invalid", "failed") for d in DOMAINS) != total:
        meta["warnings"].append("taxonomy_count_mismatch")
    result["schemaVersion"] = SCHEMA_VERSION
    result["taxonomyVersion"] = TAXONOMY_VERSION
    result["taxonomy_meta"] = meta
    return result, meta
