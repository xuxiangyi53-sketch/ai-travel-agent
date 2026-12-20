"""POI 合并、乐观装箱、统一 first-fit 分天与同步请求校验。"""
from __future__ import annotations

import re
from datetime import datetime, timedelta

from .constants import (
    DEFAULT_STAY_MIN, STAY_MIN_RANGE, MAX_POIS_TOTAL, MAX_POIS_PER_DAY,
    MAX_DAY_COUNT, MAX_LEG_OVERRIDES, PACKING_DAY_LIMIT_SEC,
    WALK_SPEED_MPS, DRIVE_SPEED_MPS,
    DEFAULT_WALK_MAX_M, WALK_MAX_M_RANGE, DEFAULT_WALK_BUDGET_M,
    WALK_BUDGET_M_RANGE,
)
from .geo import haversine_m, same_city_by_adcode
from .meals import is_main_meal
from .timeutil import (
    parse_date, parse_iso_datetime, accepted_at_boundary, same_local_date,
    hhmm_to_sec,
)


def normalize_poi_name(name: str) -> str:
    s = str(name or "").strip().lower()
    s = re.sub(r"\s+", "", s)
    s = re.sub(r"[（(].*?[）)]", "", s)
    for prefix in ("北京市", "上海市", "广州市", "深圳市", "昆明市", "普洱市"):
        if s.startswith(prefix):
            s = s[len(prefix):]
    return s


def merge_pois(pois: list[dict], start: dict | None = None) -> tuple[list[dict], list[str]]:
    warnings: list[str] = []
    merged: list[dict] = []
    by_id: dict[str, int] = {}

    for poi in pois:
        idx = None
        if poi.get("poiId") and poi["poiId"] in by_id:
            idx = by_id[poi["poiId"]]
        else:
            norm = normalize_poi_name(poi.get("name", ""))
            for j, old in enumerate(merged):
                same_adcode = poi.get("adcode") and poi.get("adcode") == old.get("adcode")
                same_name = norm and norm == normalize_poi_name(old.get("name", ""))
                close = haversine_m(poi, old) <= 100
                if (same_adcode and same_name and close) or close and same_name:
                    idx = j
                    break

        if idx is None:
            p = dict(poi)
            p.setdefault("stayMin", DEFAULT_STAY_MIN.get(p.get("kind", "other"), 40))
            p.setdefault("stayMinSource", "default")
            p.setdefault("mustGo", False)
            p.setdefault("removedByUser", False)
            p["mergedFrom"] = list(p.get("mergedFrom", []))
            merged.append(p)
            if p.get("poiId"):
                by_id[p["poiId"]] = len(merged) - 1
            continue

        old = merged[idx]
        old.setdefault("mergedFrom", [])
        old["mergedFrom"].append({
            "poiId": poi.get("poiId"), "lat": poi.get("lat"), "lng": poi.get("lng"),
            "stayMin": poi.get("stayMin"), "source": poi.get("source"),
            "rawText": poi.get("rawText"), "dayIndex": poi.get("dayIndex"),
        })
        user_values = [old.get("stayMin"), poi.get("stayMin")]
        user_sources = [old.get("stayMinSource"), poi.get("stayMinSource")]
        if "user" in user_sources:
            vals = [v for v, src in zip(user_values, user_sources) if src == "user" and v is not None]
            old["stayMin"] = max(vals) if vals else old.get("stayMin")
            old["stayMinSource"] = "user"
        else:
            vals = [v for v in user_values if v is not None]
            if vals:
                old["stayMin"] = max(vals)
        old["mustGo"] = bool(old.get("mustGo")) or bool(poi.get("mustGo"))
        days = [d.get("dayIndex") for d in (old, poi) if d.get("dayIndex") is not None]
        if days:
            old["dayIndex"] = min(days)
            if len(set(days)) > 1:
                warnings.append("dayIndex_merged")

    if start:
        for p in merged:
            if haversine_m(start, p) <= 50:
                warnings.append("DUPLICATE_START_POI")
                break
    return merged, warnings


def route_estimate_sec(nodes: list[dict], taxi_allowed: bool) -> int:
    """nodes 已按当天输入顺序排列；第一个通常是起点。"""
    total = 0.0
    for a, b in zip(nodes, nodes[1:]):
        d = haversine_m(a, b)
        walk = d / WALK_SPEED_MPS
        if taxi_allowed:
            total += min(walk, d / DRIVE_SPEED_MPS)
        else:
            total += walk
    total += sum(int(n.get("stayMin", 0)) * 60 for n in nodes[1:] if n.get("poiId"))
    return int(total)


def day_fits(
    start: dict,
    pois_in_order: list[dict],
    taxi_allowed: bool,
    daily_budget_sec: int | None = None,
) -> bool:
    limit_sec = daily_budget_sec or PACKING_DAY_LIMIT_SEC
    return route_estimate_sec([start, *pois_in_order], taxi_allowed) <= limit_sec


def assign_days_first_fit(
    pois: list[dict],
    day_count: int,
    start: dict,
    taxi_allowed: bool = False,
    balance_across_days: bool = False,
    daily_quotas: dict | None = None,
    daily_budget_sec: int | None = None,
) -> tuple[dict[int, list[str]], list[str]]:
    """指定点先落位；未指定点按输入顺序装箱。

    balance_across_days=False 时保持历史 first-fit；True 时在所有可容纳日期中
    选择当前估算负载最低的一天，避免少量 POI 全部堆在第一天、后续日期为空。
    返回 assignment 与未分配 id。
    """
    days: dict[int, list[dict]] = {i: [] for i in range(day_count)}
    by_id = {p["poiId"]: p for p in pois if not p.get("removedByUser")}

    specified = [p for p in pois if p.get("dayIndex") is not None]
    unspecified = [p for p in pois if p.get("dayIndex") is None]
    quotas = daily_quotas or {}
    sight_max = quotas.get("maxSights") if balance_across_days else None
    if balance_across_days:
        # 先分配午晚餐正餐，再分配小吃和景点，避免低负载装箱把两天的餐厅都堆到同一天。
        def allocation_rank(p: dict) -> int:
            if is_main_meal(p):
                return 0
            if p.get("kind") == "food":
                return 1
            return 2

        unspecified = sorted(unspecified, key=allocation_rank)

    for p in specified:
        idx = int(p["dayIndex"])
        if len(days[idx]) >= MAX_POIS_PER_DAY:
            return {}, [x["poiId"] for x in specified if int(x["dayIndex"]) == idx]
        days[idx].append(p)

    unplaced: list[str] = []
    for p in unspecified:
        feasible: list[tuple[tuple, int, int, list[dict]]] = []
        is_main_food = is_main_meal(p)
        is_sight = p.get("kind") == "sight"
        for i in range(day_count):
            current = days[i]
            if len(current) >= MAX_POIS_PER_DAY:
                continue
            sight_count = sum(x.get("kind") == "sight" for x in current)
            if sight_max and is_sight and sight_count >= int(sight_max):
                continue
            trial = [*current, p]
            if day_fits(start, trial, taxi_allowed, daily_budget_sec):
                load_sec = route_estimate_sec([start, *trial], taxi_allowed)
                main_meal_count = sum(is_main_meal(x) for x in current)
                if balance_across_days:
                    if is_main_food:
                        quota_key = (main_meal_count, load_sec, len(trial), i)
                    elif is_sight:
                        quota_key = (sight_count, load_sec, len(trial), i)
                    else:
                        quota_key = (load_sec, len(trial), i)
                else:
                    quota_key = (i,)
                feasible.append((quota_key, load_sec, i, trial))
        if not feasible:
            unplaced.append(p["poiId"])
            continue
        if balance_across_days:
            _, _, chosen_index, chosen_pois = min(feasible, key=lambda item: item[0])
        else:
            _, _, chosen_index, chosen_pois = min(feasible, key=lambda item: item[2])
        days[chosen_index] = chosen_pois

    assignment = {i: [p["poiId"] for p in ps] for i, ps in days.items()}
    return assignment, unplaced


def clamp_int(value, lo: int, hi: int, default: int) -> tuple[int, bool]:
    try:
        v = int(value)
    except (TypeError, ValueError):
        return default, True
    if v < lo:
        return lo, True
    if v > hi:
        return hi, True
    return v, False


def validate_request(req: dict, accepted_at: datetime | None = None) -> tuple[list[dict], list[str], dict]:
    """返回 (errors, warnings, clamped_values)。容量错误在分天后由 capacity_error 生成。"""
    accepted_at = accepted_at or datetime.now().astimezone()
    errors: list[dict] = []
    warnings: list[str] = []
    clamped: dict = {}

    try:
        start_date = parse_date(req.get("startDate", ""))
    except (ValueError, TypeError):
        errors.append({"code": "INVALID_DATE"})
        start_date = None

    if start_date:
        local_accepted = accepted_at.astimezone()
        if start_date < local_accepted.date():
            errors.append({"code": "PAST_DATE"})
        elif same_local_date(accepted_at, start_date.isoformat()) and accepted_at_boundary(accepted_at):
            errors.append({"code": "START_TIME_PASSED"})

    day_count = req.get("dayCount")
    if not isinstance(day_count, int) or not (1 <= day_count <= MAX_DAY_COUNT):
        errors.append({"code": "INVALID_DAY_COUNT"})

    pois = req.get("pois") or []
    if not isinstance(pois, list) or len(pois) == 0:
        errors.append({"code": "NO_POIS"})
    elif len(pois) > MAX_POIS_TOTAL:
        errors.append({"code": "TOO_MANY_POIS", "max": MAX_POIS_TOTAL})

    if isinstance(day_count, int) and 1 <= day_count <= MAX_DAY_COUNT and isinstance(pois, list):
        for p in pois:
            idx = p.get("dayIndex")
            if idx is not None and not (0 <= int(idx) < day_count):
                errors.append({"code": "INVALID_DAY_INDEX", "poiId": p.get("poiId")})
                break
        counts: dict[int, int] = {}
        for p in pois:
            if p.get("dayIndex") is not None:
                idx = int(p["dayIndex"])
                counts[idx] = counts.get(idx, 0) + 1
        for idx, n in counts.items():
            if n > MAX_POIS_PER_DAY:
                errors.append({"code": "TOO_MANY_POIS", "dayIndex": idx})

    start = req.get("start") or {}
    if not start.get("name") or start.get("lat") is None or start.get("lng") is None:
        errors.append({"code": "START_INVALID"})

    if isinstance(pois, list) and start.get("adcode"):
        for p in pois:
            same_city = same_city_by_adcode(start.get("adcode"), p.get("adcode"))
            if same_city is False:
                errors.append({
                    "code": "POI_OUT_OF_CITY",
                    "poiId": p.get("poiId"),
                    "name": p.get("name"),
                    "startAdcode": start.get("adcode"),
                    "poiAdcode": p.get("adcode"),
                })

    for key, lo, hi, default in [
        ("walkMaxM", *WALK_MAX_M_RANGE, DEFAULT_WALK_MAX_M),
        ("walkBudgetM", *WALK_BUDGET_M_RANGE, DEFAULT_WALK_BUDGET_M),
    ]:
        v, was_clamped = clamp_int(req.get(key, default), lo, hi, default)
        clamped[key] = v
        if was_clamped:
            warnings.append(f"param_clamped:{key}")

    for p in pois if isinstance(pois, list) else []:
        v, was_clamped = clamp_int(
            p.get("stayMin", DEFAULT_STAY_MIN.get(p.get("kind", "other"), 40)),
            *STAY_MIN_RANGE,
            DEFAULT_STAY_MIN.get(p.get("kind", "other"), 40),
        )
        p["stayMin"] = v
        if was_clamped:
            warnings.append(f"param_clamped:stayMin:{p.get('poiId')}")

    return errors, warnings, clamped


def _valid_same_day_segment(segment: dict) -> bool:
    if not isinstance(segment, dict):
        return False
    try:
        open_sec = hhmm_to_sec(segment.get("openTime"))
        close_sec = hhmm_to_sec(segment.get("closeTime"))
    except (TypeError, ValueError, IndexError):
        return False
    return open_sec < close_sec


def validate_patch(
    patch: dict | None,
    *,
    start_date: str,
    day_count: int,
    pois: list[dict],
) -> list[dict]:
    """校验用户调整。营业补充只允许覆盖本次行程内的目标日期。"""
    if patch in (None, {}):
        return []
    if not isinstance(patch, dict):
        return [{"code": "INVALID_OVERRIDE"}]

    errors: list[dict] = []
    poi_ids = {p.get("poiId") for p in pois if p.get("poiId")}

    leg_overrides = patch.get("legOverrides", [])
    if not isinstance(leg_overrides, list) or len(leg_overrides) > MAX_LEG_OVERRIDES:
        errors.append({"code": "INVALID_OVERRIDE", "field": "legOverrides"})
    else:
        for item in leg_overrides:
            if not isinstance(item, dict):
                errors.append({"code": "INVALID_OVERRIDE", "field": "legOverrides"})
                break
            if (
                not item.get("fromId") or not item.get("toId")
                or item.get("fromId") == item.get("toId")
                or item.get("mode") not in {"walk", "drive"}
            ):
                errors.append({"code": "INVALID_OVERRIDE", "field": "legOverrides"})
                break

    stay_overrides = patch.get("stayOverrides", [])
    if not isinstance(stay_overrides, list):
        errors.append({"code": "INVALID_OVERRIDE", "field": "stayOverrides"})
    else:
        for item in stay_overrides:
            if not isinstance(item, dict) or item.get("poiId") not in poi_ids:
                errors.append({"code": "INVALID_OVERRIDE", "field": "stayOverrides"})
                break
            value, clamped = clamp_int(
                item.get("stayMin"), *STAY_MIN_RANGE, STAY_MIN_RANGE[0]
            )
            if clamped or value != item.get("stayMin"):
                errors.append({"code": "INVALID_OVERRIDE", "field": "stayOverrides"})
                break

    removed = patch.get("removedPoiIds", [])
    if not isinstance(removed, list) or any(not isinstance(x, str) for x in removed):
        errors.append({"code": "INVALID_OVERRIDE", "field": "removedPoiIds"})

    try:
        first_day = parse_date(start_date)
        valid_dates = {
            (first_day + timedelta(days=i)).isoformat()
            for i in range(max(1, int(day_count)))
        }
    except (ValueError, TypeError):
        valid_dates = set()

    segment_override = patch.get("segmentOverride")
    if segment_override is not None:
        if (
            not isinstance(segment_override, dict)
            or segment_override.get("poiId") not in poi_ids
            or not isinstance(segment_override.get("segmentIndex"), int)
            or segment_override.get("segmentIndex") < 0
        ):
            errors.append({"code": "INVALID_OVERRIDE", "field": "segmentOverride"})

    force = patch.get("forceOpenTodayOverride")
    if force is not None:
        if (
            not isinstance(force, dict)
            or force.get("poiId") not in poi_ids
            or force.get("date") not in valid_dates
        ):
            errors.append({"code": "INVALID_OVERRIDE", "field": "forceOpenTodayOverride"})

    supply = patch.get("supplyHoursOverride")
    if supply is not None:
        segments = supply.get("segments") if isinstance(supply, dict) else None
        valid_supply = (
            isinstance(supply, dict)
            and supply.get("poiId") in poi_ids
            and supply.get("date") in valid_dates
            and isinstance(segments, list)
            and len(segments) == 1
            and _valid_same_day_segment(segments[0])
        )
        if not valid_supply:
            errors.append({"code": "INVALID_HOURS_INPUT", "field": "supplyHoursOverride"})

    return errors
