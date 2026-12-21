"""单日时间递推、中断、违规与诊断假设。"""
from __future__ import annotations

from typing import Any

from .constants import DAY_START_SEC, DAY_END_SEC
from .hours import evaluate_hours, apply_force_open_today, apply_supply_hours
from .matrix import decide_leg
from .meals import (
    is_main_meal,
    meal_sequence_penalty,
    preferred_meal_start_sec,
    timing_penalty,
)
from .visit_preferences import visit_timing_penalty

START_ID = "__start__"


def _index_pois(pois: list[dict]) -> dict[str, dict]:
    return {p["poiId"]: p for p in pois if not p.get("removedByUser")}


def effective_window(poi: dict, date_str: str, patch: dict | None) -> dict | None:
    window = poi.get("openWindow")
    patch = patch or {}
    force = patch.get("forceOpenTodayOverride")
    if force and force.get("poiId") == poi["poiId"] and force.get("date") == date_str:
        return apply_force_open_today(window, force, date_str)
    supply = patch.get("supplyHoursOverride")
    if supply and supply.get("poiId") == poi["poiId"] and supply.get("date") == date_str:
        return apply_supply_hours(window, supply, date_str)
    return window


def _not_computed_leg(from_id: str, to_id: str, reason: str) -> dict:
    return {
        "fromId": from_id,
        "toId": to_id,
        "requested": None,
        "approved": None,
        "upgraded": False,
        "reason": None,
        "overLimit": False,
        "distanceM": None,
        "durationSec": None,
        "fetchedAt": None,
        "refreshFailedAt": None,
        "provider": "amap",
        "status": "not_computed",
        "interruptReason": reason,
        "hypotheticalAfterViolation": False,
        "cacheHit": False,
    }


def propagate(
    order_ids: list[str],
    *,
    date_str: str,
    start: dict,
    pois: list[dict],
    edges: dict[tuple[str, str], dict],
    taxi_allowed: bool = False,
    walk_max_m: int = 3000,
    patch: dict | None = None,
    stay_overrides: dict[str, int] | None = None,
    leg_overrides: dict[tuple[str, str], str] | None = None,
    end: dict | None = None,
) -> dict[str, Any]:
    """按唯一时间公式递推。edges[(from,to)] = {"walk":..., "drive":...}。"""
    patch = patch or {}
    stay_overrides = stay_overrides or {}
    leg_overrides = leg_overrides or {}
    by_id = _index_pois(pois)

    items: list[dict] = []
    legs: list[dict] = []
    violations: list[dict] = []
    unknowns: list[dict] = []

    current_id = START_ID
    prev_leave = DAY_START_SEC
    terminal: str | None = None
    terminal_poi_id: str | None = None
    hypothetical = False
    finish_at: int | None = None
    total_walk_m = 0
    meal_penalty_min = 0
    meal_warnings: list[dict] = []
    visit_penalty_min = 0
    visit_warnings: list[dict] = []
    main_meal_count = 0

    for poi_id in order_ids:
        poi = by_id[poi_id]

        if terminal:
            legs.append(_not_computed_leg(current_id, poi_id, terminal))
            note_map = {
                "upstream_unknown": "上游未知营业时间导致未推算",
                "upstream_failed": "上游路线失败导致未推算",
                "upstream_closed": "上游地点闭馆导致未推算",
            }
            unknowns.append({
                "scope": "leg",
                "refId": f"{current_id}->{poi_id}",
                "field": "not_computed",
                "note": note_map.get(terminal, "上游中断导致未推算"),
            })
            items.append({
                "poiId": poi_id,
                "kind": poi.get("kind", "other"),
                "arriveAtSec": None,
                "effectiveArriveSec": None,
                "leaveAtSec": None,
                "waitSec": 0,
                "stayMin": int(poi.get("stayMin", 0)),
                "selectedSegmentIndex": None,
                "hypotheticalAfterViolation": hypothetical,
                "notComputed": terminal,
            })
            current_id = poi_id
            continue

        edge = edges.get((current_id, poi_id))
        override_mode = leg_overrides.get((current_id, poi_id))
        decision = decide_leg(
            edge,
            taxi_allowed=taxi_allowed,
            override_mode=override_mode,
            walk_max_m=walk_max_m,
        )

        if decision["status"] in ("failed", "stale") or decision.get("approved") is None:
            leg = {
                "fromId": current_id, "toId": poi_id,
                "requested": decision.get("requested"),
                "approved": decision.get("approved"),
                "upgraded": decision.get("upgraded", False),
                "reason": decision.get("reason"),
                "overLimit": decision.get("overLimit", False),
                "distanceM": decision.get("distanceM"),
                "durationSec": decision.get("durationSec"),
                "fetchedAt": None, "refreshFailedAt": None, "provider": "amap",
                "status": decision["status"],
                "interruptReason": None,
                "hypotheticalAfterViolation": hypothetical,
                "cacheHit": False,
            }
            legs.append(leg)
            unknowns.append({
                "scope": "leg", "refId": f"{current_id}->{poi_id}",
                "field": "durationSec",
                "note": "路线数据失败或为旧缓存，后续时刻无法计算",
            })
            terminal = "upstream_failed"
            terminal_poi_id = poi_id
            items.append({
                "poiId": poi_id, "kind": poi.get("kind", "other"),
                "arriveAtSec": None, "effectiveArriveSec": None, "leaveAtSec": None,
                "waitSec": 0, "stayMin": int(poi.get("stayMin", 0)),
                "selectedSegmentIndex": None,
                "hypotheticalAfterViolation": hypothetical,
                "notComputed": terminal,
            })
            current_id = poi_id
            continue

        duration = int(decision["durationSec"])
        arrive = prev_leave + duration
        stay_min = int(stay_overrides.get(poi_id, poi.get("stayMin")))
        window = effective_window(poi, date_str, patch)

        forced_idx = None
        seg_override = patch.get("segmentOverride")
        if seg_override and seg_override.get("poiId") == poi_id:
            forced_idx = seg_override.get("segmentIndex")

        # 正餐在上午到达时，不把它包装成“9 点吃火锅”；先保留为餐段等待。
        # 若前面能排入景点，枚举排序会因总完成时间更短而自然选择先游玩。
        meal_wait_sec = 0
        planned_arrive = arrive
        meal_index = main_meal_count
        if is_main_meal(poi):
            main_meal_count += 1
        earliest_meal = preferred_meal_start_sec(poi, meal_index)
        if earliest_meal is not None and arrive < earliest_meal:
            meal_wait_sec = earliest_meal - arrive
            planned_arrive = earliest_meal

        hours = evaluate_hours(window, date_str, planned_arrive, stay_min, forced_idx)
        reference_hours = hours["status"] == "open_reference"
        reference_close_risk = reference_hours and hours.get("reason") == "reference_close_risk"

        leg = {
            "fromId": current_id, "toId": poi_id,
            "requested": decision.get("requested"),
            "approved": decision.get("approved"),
            "upgraded": decision.get("upgraded", False),
            "reason": decision.get("reason"),
            "overLimit": decision.get("overLimit", False),
            "distanceM": decision.get("distanceM"),
            "durationSec": duration,
            "fetchedAt": None, "refreshFailedAt": None, "provider": "amap",
            "status": "ok",
            "interruptReason": None,
            "hypotheticalAfterViolation": hypothetical,
            "cacheHit": False,
        }
        legs.append(leg)
        if decision.get("approved") == "walk" and decision.get("distanceM") is not None:
            total_walk_m += int(decision["distanceM"])

        if decision.get("overLimit"):
            violations.append({
                "code": "TRAVEL_OVERLOAD",
                "poiId": poi_id,
                "fromId": current_id,
                "toId": poi_id,
                "constraint": "walk_distance_limit",
                "detail": f"步行距离超过 {walk_max_m}m，且未获得可用打车方式",
                "distanceM": decision.get("distanceM"),
                "durationSec": duration,
                "slackSec": None,
            })

        if hours["status"] == "unknown":
            unknowns.append({
                "scope": "poi", "refId": poi_id, "field": "openWindow",
                "note": "营业时间不足，后续停留与离开时刻无法可靠计算",
            })
            meal_penalty, meal_message = timing_penalty(
                poi, arrive, arrive + stay_min * 60
            )
            meal_penalty_min += int(meal_penalty or 0)
            meal_warning = None
            if meal_message:
                meal_warning = {
                    "code": "MEAL_TIME_MISMATCH",
                    "poiId": poi_id,
                    "detail": meal_message,
                    "penaltyMin": int(meal_penalty or 0),
                }
                meal_warnings.append(meal_warning)
            visit_penalty, visit_message = visit_timing_penalty(
                poi, arrive, arrive + stay_min * 60
            )
            visit_penalty_min += int(visit_penalty or 0)
            visit_warning = None
            if visit_message:
                visit_warning = {
                    "code": "VISIT_TIME_MISMATCH",
                    "poiId": poi_id,
                    "detail": visit_message,
                    "penaltyMin": int(visit_penalty or 0),
                }
                visit_warnings.append(visit_warning)
            terminal = "upstream_unknown"
            terminal_poi_id = poi_id
            items.append({
                "poiId": poi_id, "kind": poi.get("kind", "other"),
                "arriveAtSec": arrive, "effectiveArriveSec": None, "leaveAtSec": None,
                "waitSec": meal_wait_sec, "stayMin": stay_min,
                "selectedSegmentIndex": None,
                "hypotheticalAfterViolation": hypothetical,
                "notComputed": terminal,
                "mealWarning": meal_warning,
                "visitWarning": visit_warning,
            })
            current_id = poi_id
            continue

        effective_arrive = hours["effectiveArriveSec"]
        leave = hours["leaveAtSec"]
        wait_sec = meal_wait_sec + int(hours.get("waitSec") or 0)

        if hours["status"] == "closed_day":
            violations.append({
                "code": "CLOSED_DAY", "poiId": poi_id,
                "constraint": "weekday_business_hours",
                "detail": "来源完整覆盖星期且当日无营业时段",
                "slackSec": None,
            })
            terminal = "upstream_closed"
            terminal_poi_id = poi_id
            items.append({
                "poiId": poi_id, "kind": poi.get("kind", "other"),
                "arriveAtSec": arrive, "effectiveArriveSec": None, "leaveAtSec": None,
                "waitSec": 0, "stayMin": stay_min,
                "selectedSegmentIndex": None,
                "hypotheticalAfterViolation": hypothetical,
                "notComputed": terminal,
            })
            current_id = poi_id
            continue

        item_hypothetical = hypothetical
        item_hypothetical = hypothetical
        if hours["status"] == "open_violation":
            violations.append({
                "code": "OPEN_HOURS_VIOLATION", "poiId": poi_id,
                "constraint": "closeTime",
                "detail": "完整停留后晚于关门时间",
                "slackSec": hours["slackSec"],
            })
            hypothetical = True
            item_hypothetical = True

        if leave > DAY_END_SEC:
            violations.append({
                "code": "STATION_OVERTIME", "poiId": poi_id,
                "constraint": "DAY_END",
                "detail": "离开时间晚于 20:00",
                "slackSec": DAY_END_SEC - leave,
            })
            hypothetical = hypothetical or item_hypothetical

        meal_penalty, meal_message = timing_penalty(poi, effective_arrive, leave)
        meal_penalty_min += int(meal_penalty or 0)
        meal_warning = None
        if meal_message:
            meal_warning = {
                "code": "MEAL_TIME_MISMATCH",
                "poiId": poi_id,
                "detail": meal_message,
                "penaltyMin": int(meal_penalty or 0),
            }
            meal_warnings.append(meal_warning)

        visit_penalty, visit_message = visit_timing_penalty(poi, effective_arrive, leave)
        visit_penalty_min += int(visit_penalty or 0)
        visit_warning = None
        if visit_message:
            visit_warning = {
                "code": "VISIT_TIME_MISMATCH",
                "poiId": poi_id,
                "detail": visit_message,
                "penaltyMin": int(visit_penalty or 0),
            }
            visit_warnings.append(visit_warning)

        items.append({
            "poiId": poi_id,
            "kind": poi.get("kind", "other"),
            "arriveAtSec": arrive,
            "effectiveArriveSec": effective_arrive,
            "leaveAtSec": leave,
            "waitSec": wait_sec,
            "stayMin": stay_min,
            "selectedSegmentIndex": hours.get("selectedSegmentIndex"),
            "hoursStatus": hours["status"],
            "hoursReferenceOnly": reference_hours,
            "hoursReferenceCloseRisk": reference_close_risk,
            "hypotheticalAfterViolation": item_hypothetical,
            "notComputed": None,
            "mealWarning": meal_warning,
            "visitWarning": visit_warning,
        })
        prev_leave = leave
        finish_at = leave
        current_id = poi_id

    sequence_penalty, sequence_warnings = meal_sequence_penalty(order_ids, by_id, items)
    meal_penalty_min += sequence_penalty
    meal_warnings.extend(sequence_warnings)
    timing_penalty_min = meal_penalty_min + visit_penalty_min

    if end and order_ids:
        end_id = str(end.get("poiId") or "lodging")
        if terminal:
            legs.append(_not_computed_leg(current_id, end_id, terminal))
            unknowns.append({
                "scope": "leg",
                "refId": f"{current_id}->{end_id}",
                "field": "not_computed",
                "note": "上游时间未确定，返回住宿时刻暂无法推算",
            })
            items.append({
                "poiId": end_id,
                "kind": "hotel",
                "arriveAtSec": None,
                "effectiveArriveSec": None,
                "leaveAtSec": None,
                "waitSec": 0,
                "stayMin": 0,
                "selectedSegmentIndex": None,
                "hypotheticalAfterViolation": hypothetical,
                "notComputed": terminal,
                "anchor": "stay_checkin",
            })
            return {
                "items": items,
                "legs": legs,
                "violations": violations,
                "unknowns": unknowns,
                "finishAt": finish_at,
                "terminal": terminal,
                "terminalPoiId": terminal_poi_id,
                "hypotheticalAfterViolation": hypothetical,
                "totalWalkM": total_walk_m,
            }
        edge = edges.get((current_id, end_id))
        decision = decide_leg(
            edge,
            taxi_allowed=taxi_allowed,
            override_mode=leg_overrides.get((current_id, end_id)),
            walk_max_m=walk_max_m,
        )
        end_leg = {
            "fromId": current_id, "toId": end_id,
            "requested": decision.get("requested"),
            "approved": decision.get("approved"),
            "upgraded": decision.get("upgraded", False),
            "reason": decision.get("reason"),
            "overLimit": decision.get("overLimit", False),
            "distanceM": decision.get("distanceM"),
            "durationSec": decision.get("durationSec"),
            "fetchedAt": None, "refreshFailedAt": None, "provider": "amap",
            "status": decision["status"],
            "interruptReason": None,
            "hypotheticalAfterViolation": hypothetical,
            "cacheHit": False,
        }
        legs.append(end_leg)
        if decision["status"] in ("failed", "stale") or decision.get("approved") is None:
            unknowns.append({
                "scope": "leg", "refId": f"{current_id}->{end_id}",
                "field": "durationSec",
                "note": "返回住宿的路线数据失败或为旧缓存，到店时刻无法计算",
            })
            terminal = "upstream_failed"
        else:
            duration = int(decision["durationSec"])
            arrive = prev_leave + duration
            if decision.get("approved") == "walk" and decision.get("distanceM") is not None:
                total_walk_m += int(decision["distanceM"])
            items.append({
                "poiId": end_id,
                "kind": "hotel",
                "arriveAtSec": arrive,
                "effectiveArriveSec": arrive,
                "leaveAtSec": arrive,
                "waitSec": 0,
                "stayMin": 0,
                "selectedSegmentIndex": None,
                "hypotheticalAfterViolation": hypothetical,
                "notComputed": None,
                "anchor": "stay_checkin",
            })
            finish_at = arrive
            current_id = end_id

    return {
        "items": items,
        "legs": legs,
        "violations": violations,
        "unknowns": unknowns,
        "finishAt": None if terminal else finish_at,
        "terminal": terminal,
        "terminalPoiId": terminal_poi_id,
        "hypotheticalAfterViolation": hypothetical,
        "totalWalkM": total_walk_m,
        "mealPenaltyMin": meal_penalty_min,
        "mealWarnings": meal_warnings,
        "visitPenaltyMin": visit_penalty_min,
        "visitWarnings": visit_warnings,
        "timingPenaltyMin": timing_penalty_min,
    }


def classify_arrangement(result: dict) -> str:
    terminal = result.get("terminal")
    has_violation = bool(result.get("violations"))
    if terminal == "upstream_closed":
        return "V"
    if terminal in ("upstream_failed", "upstream_unknown"):
        return "V" if has_violation else "U"
    return "V" if has_violation else "C"


def aggregate_data_integrity(legs: list[dict]) -> str:
    computed = [l for l in legs if l.get("status") in ("ok", "failed", "stale")]
    if any(l["status"] == "failed" for l in computed):
        return "partial"
    if any(l["status"] == "stale" for l in computed):
        return "stale"
    return "complete"
