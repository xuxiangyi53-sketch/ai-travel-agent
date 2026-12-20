"""把 /travel 本次选择转换为现有 solver 请求。

第一版开放无酒店的 sight/food 核心路径；酒店/多日锚点由 feature flag 控制，
避免用户选了酒店却被静默丢弃。
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from solver.hours import parse_reference_hours
from solver.meals import is_main_meal
from travel_cards_normalize import default_stay_min


class TravelPlanningError(ValueError):
    def __init__(self, code: str, message: str, status_code: int = 400, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.details = details or {}


def _number(value: Any) -> float | None:
    try:
        if value in (None, ""):
            return None
        n = float(value)
        return n if n == n and n not in (float("inf"), float("-inf")) else None
    except (TypeError, ValueError):
        return None


def _parse_date(value: str) -> date:
    try:
        return date.fromisoformat(str(value)[:10])
    except Exception as exc:  # noqa: BLE001
        raise TravelPlanningError("INVALID_DATE", "请选择有效出发日期。") from exc


def build_day_anchors(
    start_date: str,
    day_count: int,
    hotels: list[dict[str, Any]] | None = None,
    origin: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """生成跨日住宿锚点。dayCount=1 不产生酒店晚数/锚点。"""
    day_count = int(day_count)
    if day_count <= 1:
        return []
    start = _parse_date(start_date)
    assignments = hotels or []
    anchors: list[dict[str, Any]] = []

    if not assignments:
        for i in range(day_count):
            if i == 0 and origin:
                start_anchor = {"type": "origin", "poiKey": None}
            else:
                start_anchor = {"type": "last_activity", "poiKey": None}
            anchors.append({
                "dayIndex": i,
                "date": (start + timedelta(days=i)).isoformat(),
                "start": start_anchor,
                "end": {"type": "last_activity", "poiKey": None},
            })
        return anchors

    # 简化但确定的第一版：单酒店覆盖全部夜晚；多酒店日期段由上层校验后传入。
    default_hotel = assignments[0]
    hotel_key = default_hotel.get("poiKey")
    for i in range(day_count):
        if i == 0 and origin:
            start_anchor = {"type": "origin", "poiKey": None}
        else:
            start_anchor = {"type": "stay", "poiKey": hotel_key, "phase": "checkout"}
        end_type = "stay_checkin" if i < day_count - 1 else "last_activity"
        anchors.append({
            "dayIndex": i,
            "date": (start + timedelta(days=i)).isoformat(),
            "start": start_anchor,
            "end": {"type": end_type, "poiKey": hotel_key if end_type != "last_activity" else None},
        })
    return anchors


def _open_window(item: dict[str, Any], start_date: str) -> dict[str, Any] | None:
    existing = item.get("openWindow")
    if isinstance(existing, dict) and existing.get("segments"):
        return existing
    raw = item.get("openTime") or item.get("businessHours") or item.get("opentime")
    window = parse_reference_hours(raw, source="travel_card") if raw else None
    if window and window.get("kind") == "open_window":
        # 第三方时间未覆盖完整星期；solver 会按 referenceOnly/低可信处理。
        window["weekdays"] = []
        window["startDate"] = start_date
    return window


def candidate_to_solver_poi(
    item: dict[str, Any],
    selection: dict[str, Any] | None,
    *,
    start_date: str,
) -> dict[str, Any]:
    selection = selection if isinstance(selection, dict) else {}
    domain = item.get("domain") or selection.get("domain") or "sight"
    poi_key = item.get("poiKey") or selection.get("poiKey")
    if not poi_key:
        raise TravelPlanningError("POI_KEY_MISSING", "地点缺少稳定 ID，请重新生成候选后再选。")

    lat = _number(item.get("lat"))
    lng = _number(item.get("lng"))
    if lat is None or lng is None:
        location = str(item.get("location") or "")
        if "," in location:
            a, b = location.split(",", 1)
            lng, lat = _number(a), _number(b)
    if lat is None or lng is None:
        raise TravelPlanningError(
            "POI_LOCATION_MISSING",
            f"“{item.get('name') or poi_key}”缺少坐标，暂不能计算路线。",
            details={"poiKey": poi_key, "name": item.get("name")},
        )

    taxonomy = item.get("taxonomy") if isinstance(item.get("taxonomy"), dict) else {}
    kind = "food" if domain == "food" else "sight"
    default_stay = default_stay_min(domain, taxonomy)
    stay_min = _number(selection.get("stayMin")) or _number(item.get("stayMin")) or default_stay

    meal_pref = selection.get("mealPreference") or "auto"
    meal_slot = selection.get("mealSlot")
    if meal_pref == "specified" and meal_slot not in {"breakfast", "lunch", "dinner", "snack"}:
        # 第一版前端不开放 specified；保留服务端契约校验。
        meal_pref = "auto"
        meal_slot = None

    return {
        "poiId": poi_key,
        "poiKey": poi_key,
        "name": str(item.get("name") or "未命名地点"),
        "lat": lat,
        "lng": lng,
        "adcode": item.get("adcode"),
        "address": item.get("address"),
        "kind": kind,
        "stayMin": max(15, min(360, int(stay_min))),
        "mustGo": bool(selection.get("mustGo", False)),
        "dayIndex": selection.get("dayIndex"),
        "openWindow": _open_window(item, start_date),
        "mealPreference": meal_pref,
        "mealSlot": meal_slot,
        "mealNote": selection.get("mealNote") or item.get("mealNote"),
        "cuisine": item.get("cuisine") or item.get("primaryCategoryName"),
        "category": item.get("category") or item.get("primaryCategoryName"),
        "categories": item.get("categories") or [],
        "tags": item.get("tags") or item.get("featureTags") or [],
        "primaryCategoryName": item.get("primaryCategoryName") or taxonomy.get("primaryName"),
        "secondaryCategoryName": item.get("secondaryCategoryName") or taxonomy.get("secondaryName"),
        "taxonomy": {
            "primaryCode": taxonomy.get("primaryCode"),
            "secondaryCode": taxonomy.get("secondaryCode"),
            "primaryName": taxonomy.get("primaryName"),
            "secondaryName": taxonomy.get("secondaryName"),
        },
    }


def _hotel_coordinates(item: dict[str, Any]) -> tuple[float | None, float | None]:
    lat = _number(item.get("lat") or item.get("latitude"))
    lng = _number(item.get("lng") or item.get("longitude"))
    if lat is not None and lng is not None:
        return lat, lng
    location = str(item.get("location") or "")
    if "," in location:
        a, b = location.split(",", 1)
        # 高德 location 通常是 “经度,纬度”。
        lng, lat = _number(a), _number(b)
    return lat, lng


def _validate_lodging_dates(start_date: str, day_count: int, hotels: list[dict[str, Any]]) -> dict[date, str]:
    covered: dict[date, str] = {}
    if not hotels:
        return covered
    if len(hotels) > 1 and not all(h.get("checkInDate") and h.get("checkOutDate") for h in hotels):
        raise TravelPlanningError(
            "STAY_MULTI_DATE_REQUIRED",
            "当前版本一次规划先支持一家住宿覆盖全程；多家酒店换住需要明确入住/退房日期。",
        )
    if day_count <= 1:
        raise TravelPlanningError(
            "STAY_DATE_INVALID",
            "一日游不产生住宿晚数；酒店可保留在收藏中，多日行程再参与排程。",
        )
    start = _parse_date(start_date)
    expected_checkout = start + timedelta(days=day_count - 1)
    for hotel in hotels:
        try:
            check_in = date.fromisoformat(str(hotel.get("checkInDate") or start.isoformat())[:10])
            check_out = date.fromisoformat(
                str(hotel.get("checkOutDate") or expected_checkout.isoformat())[:10]
            )
        except Exception as exc:  # noqa: BLE001
            raise TravelPlanningError("STAY_DATE_INVALID", "酒店入住/退房日期格式不正确。") from exc
        if check_out <= check_in:
            raise TravelPlanningError("STAY_DATE_INVALID", "退房日期必须晚于入住日期。")
        night = check_in
        while night < check_out:
            if night in covered and covered[night] != hotel.get("poiKey"):
                raise TravelPlanningError("STAY_NIGHT_OVERLAP", "同一晚选择了两家酒店。")
            covered[night] = hotel.get("poiKey") or "hotel"
            night += timedelta(days=1)
    expected_nights = {start + timedelta(days=i) for i in range(day_count - 1)}
    if set(covered) != expected_nights:
        raise TravelPlanningError(
            "STAY_DATE_INVALID",
            "酒店日期必须连续覆盖整个行程的住宿晚数。",
            details={
                "expected": [d.isoformat() for d in sorted(expected_nights)],
                "covered": [d.isoformat() for d in sorted(covered)],
            },
        )
    return covered


def _customer_profile(payload: dict[str, Any]) -> dict[str, Any]:
    raw = payload.get("customerProfile")
    source = raw if isinstance(raw, dict) else payload

    def _bool(key: str, default: bool = False) -> bool:
        value = source.get(key, default)
        if isinstance(value, str):
            return value.lower() in {"1", "true", "yes", "on"}
        return bool(value)

    budget_level = str(source.get("budgetLevel") or "comfortable")
    if budget_level not in {"economy", "comfortable", "premium"}:
        budget_level = "comfortable"
    diet = str(source.get("dietPreference") or "any")
    if diet not in {"any", "mild", "spicy", "vegetarian"}:
        diet = "any"
    mobility = str(source.get("mobility") or source.get("mobilityPreference") or "normal")
    if mobility not in {"relaxed", "normal", "active"}:
        mobility = "normal"
    travelers = max(1, int(_number(source.get("travelers")) or 1))
    return {
        "travelers": travelers,
        "budgetLevel": budget_level,
        "withChildren": _bool("withChildren"),
        "withElderly": _bool("withElderly"),
        "dietPreference": diet,
        "mobility": mobility,
    }


def build_solver_request(
    payload: dict[str, Any],
    *,
    lodging_enabled: bool = False,
) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise TravelPlanningError("INVALID_REQUEST", "请求体必须是对象。")

    city = str(payload.get("city") or payload.get("destinationCity") or "").strip()
    start_name = str(payload.get("startName") or payload.get("originName") or "").strip()
    start_lat = _number(payload.get("startLat") or payload.get("originLat"))
    start_lng = _number(payload.get("startLng") or payload.get("originLng"))
    start_date = str(payload.get("startDate") or "")
    day_count = int(_number(payload.get("dayCount") or payload.get("travelDays")) or 1)

    if not city:
        raise TravelPlanningError("CITY_REQUIRED", "请填写目标城市。")
    if not start_name or start_lat is None or start_lng is None:
        raise TravelPlanningError("START_INVALID", "请补全出发地名称和有效坐标。")
    _parse_date(start_date)
    if not 1 <= day_count <= 3:
        raise TravelPlanningError("INVALID_DAY_COUNT", "当前 solver 最多支持 3 天。")

    profile = _customer_profile(payload)
    mobility_walk = {
        "relaxed": (1200, 2500),
        "normal": (3000, 6000),
        "active": (5000, 10000),
    }
    default_walk_max, default_walk_budget = mobility_walk[profile["mobility"]]
    walk_max_m = int(_number(payload.get("walkMaxM")) or default_walk_max)
    walk_budget_m = int(_number(payload.get("walkBudgetM")) or default_walk_budget)

    raw_items = payload.get("items")
    selections = payload.get("selections") or {}
    if not isinstance(raw_items, list) or not raw_items:
        raise TravelPlanningError("NO_POIS", "请至少选择一个景点或餐厅。")

    hotels: list[dict[str, Any]] = []
    pois: list[dict[str, Any]] = []
    seen: set[str] = set()
    for raw in raw_items:
        if not isinstance(raw, dict):
            continue
        domain = raw.get("domain") or ("hotel" if raw.get("hotelId") or raw.get("stars") else "sight")
        selection = selections.get(raw.get("poiKey")) if isinstance(selections, dict) else None
        if domain == "hotel":
            hotels.append({**raw, **(selection if isinstance(selection, dict) else {})})
            continue
        poi = candidate_to_solver_poi(raw, selection, start_date=start_date)
        if poi["poiId"] in seen:
            raise TravelPlanningError("DUPLICATE_POI", f"重复选择了“{poi['name']}”。")
        seen.add(poi["poiId"])
        pois.append(poi)

    if hotels and not lodging_enabled:
        raise TravelPlanningError(
            "LODGING_PLANNING_DISABLED",
            "带酒店和跨日住宿锚点的规划正在完成中；本次可先生成不含酒店的景点/餐厅路线，酒店选择不会丢失。",
            status_code=409,
            details={"hotelCount": len(hotels)},
        )
    if not pois:
        raise TravelPlanningError("NO_ACTIVITY_POIS", "请至少选择一个景点或餐厅；酒店是住宿锚点，不替代活动点。")

    sight_count = sum(1 for p in pois if p["kind"] == "sight")
    main_meal_count = sum(1 for p in pois if is_main_meal(p))
    if payload.get("enforceDailyRules"):
        max_sights = day_count * 3
        min_sights = day_count * 2
        meal_target = day_count * 2
        if sight_count > max_sights:
            raise TravelPlanningError(
                "DAILY_SIGHT_LIMIT_EXCEEDED",
                f"每日景点最多 3 个；{day_count} 天最多安排 {max_sights} 个景点，当前有 {sight_count} 个。请减少景点或增加天数。",
                status_code=422,
            )
        missing_sights = max(0, min_sights - sight_count)
        missing_meals = max(0, meal_target - main_meal_count)
        if missing_sights or missing_meals:
            details = []
            if missing_meals:
                details.append(f"还缺 {missing_meals} 个午餐/晚餐候选")
            if missing_sights:
                details.append(f"还缺 {missing_sights} 个景点")
            raise TravelPlanningError(
                "DAILY_QUOTA_NOT_MET",
                "每日需包含午餐、晚餐，并安排 2–3 个景点；" + "，".join(details) + "。请手动补点或稍后重试候选加载。",
                status_code=422,
                details={"missingMeals": missing_meals, "missingSights": missing_sights},
            )

    # 必去餐厅同餐段冲突在没有显式 mealSlot 时无法可靠判定；auto 由 solver/结果层处理。
    must_food = [p for p in pois if p["kind"] == "food" and p.get("mustGo")]
    specified_slots = [p.get("mealSlot") for p in must_food if p.get("mealPreference") == "specified"]
    if len(specified_slots) != len(set(specified_slots)):
        raise TravelPlanningError("MEAL_SLOT_CONFLICT", "同一餐段有多家必去餐厅，请只保留一家必去或调整餐段。")

    covered_nights: dict[date, str] = {}
    lodging: list[dict[str, Any]] = []
    lodging_nights: list[str] = []
    if lodging_enabled and hotels:
        covered_nights = _validate_lodging_dates(start_date, day_count, hotels)
        hotel_by_key = {str(h.get("poiKey") or h.get("poiId") or ""): h for h in hotels}
        lodging_keys: set[str] = set()
        for night_index in range(day_count - 1):
            night = _parse_date(start_date) + timedelta(days=night_index)
            hotel_key = str(covered_nights[night])
            lodging_nights.append(hotel_key)
            if hotel_key in lodging_keys:
                continue
            hotel = hotel_by_key.get(hotel_key)
            if hotel is None:
                raise TravelPlanningError("LODGING_NOT_FOUND", "选中的住宿信息不完整，请重新选择酒店。")
            lat, lng = _hotel_coordinates(hotel)
            if lat is None or lng is None:
                raise TravelPlanningError(
                    "LODGING_LOCATION_MISSING",
                    f"“{hotel.get('name') or hotel_key}”缺少坐标，暂不能计算住宿接驳。",
                )
            check_in = str(hotel.get("checkInDate") or start_date)[:10]
            expected_checkout = (_parse_date(start_date) + timedelta(days=day_count - 1)).isoformat()
            check_out = str(hotel.get("checkOutDate") or expected_checkout)[:10]
            lodging.append({
                "poiId": hotel_key,
                "poiKey": hotel_key,
                "name": str(hotel.get("name") or "住宿"),
                "lat": lat,
                "lng": lng,
                "address": hotel.get("address"),
                "kind": "hotel",
                "checkInDate": check_in,
                "checkOutDate": check_out,
            })
            lodging_keys.add(hotel_key)

    anchors = build_day_anchors(
        start_date,
        day_count,
        hotels if lodging_enabled else [],
        {"name": start_name, "lat": start_lat, "lng": start_lng},
    )

    return {
        "city": city,
        "adcode": str(payload.get("adcode") or "").strip() or None,
        "startDate": start_date,
        "dayCount": day_count,
        "balanceDays": bool(payload.get("balanceDays", True)),
        "taxiAllowed": bool(payload.get("taxiAllowed", True)),
        "walkMaxM": walk_max_m,
        "walkBudgetM": walk_budget_m,
        "travelers": profile["travelers"],
        "customerProfile": profile,
        "start": {
            "name": start_name,
            "lat": start_lat,
            "lng": start_lng,
            "adcode": payload.get("startAdcode") or payload.get("adcode"),
        },
        "pois": pois,
        "lodging": lodging,
        "lodgingNights": lodging_nights,
        "dayAnchors": anchors,
        "mealWindow": {
            "preferredLunch": ["11:30", "13:30"],
            "preferredDinner": ["17:30", "19:30"],
        },
        "dailyQuotas": {
            "meals": 2,
            "mainMeals": 2,
            "lunch": 1,
            "dinner": 1,
            "minSights": 2,
            "maxSights": 3,
        },
        "featureFlags": {
            "travelPlanningCoreEnabled": True,
            "travelPlanningLodgingEnabled": lodging_enabled,
        },
    }
