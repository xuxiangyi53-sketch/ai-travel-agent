"""字典序全排列、C/V/U 分类排序与单日求解。"""
from __future__ import annotations

from itertools import permutations
from typing import Any

from .constants import DAY_START_SEC
from .hours import evaluate_hours
from .timeline import propagate, classify_arrangement, aggregate_data_integrity, effective_window


def _leg_override_map(patch: dict | None) -> dict[tuple[str, str], str]:
    out = {}
    for item in (patch or {}).get("legOverrides", []):
        out[(item["fromId"], item["toId"])] = item["mode"]
    return out


def _stay_override_map(patch: dict | None) -> dict[str, int]:
    return {x["poiId"]: int(x["stayMin"]) for x in (patch or {}).get("stayOverrides", [])}


def hours_check(pois: list[dict], date_str: str, patch: dict | None = None) -> tuple[str, int]:
    active = [p for p in pois if not p.get("removedByUser")]
    unknown = 0
    for p in active:
        window = effective_window(p, date_str, patch)
        result = evaluate_hours(window, date_str, DAY_START_SEC, int(p.get("stayMin", 40)))
        if result["status"] == "unknown":
            unknown += 1
    total = len(active)
    if total == 0 or unknown == 0:
        return "executed", 0
    if unknown == total:
        return "skipped", unknown
    return "partially_checked", unknown


def _failed_counts(result: dict) -> tuple[int, int, int]:
    failed = sum(1 for l in result["legs"] if l.get("status") == "failed")
    stale = sum(1 for l in result["legs"] if l.get("status") == "stale")
    unknown_poi = sum(1 for u in result["unknowns"] if u.get("scope") == "poi")
    return failed, stale, unknown_poi


def _v_slack_sum(result: dict) -> int:
    total = 0
    for v in result["violations"]:
        slack = v.get("slackSec")
        if slack is not None and slack < 0:
            total += abs(slack)
    return total


def solve_day(
    *,
    day_index: int,
    date_str: str,
    start: dict,
    pois: list[dict],
    edges: dict[tuple[str, str], dict],
    taxi_allowed: bool = False,
    walk_max_m: int = 3000,
    patch: dict | None = None,
    end: dict | None = None,
) -> dict[str, Any]:
    active = [p for p in pois if not p.get("removedByUser")]
    ids = sorted(p["poiId"] for p in active)
    leg_overrides = _leg_override_map(patch)
    stay_overrides = _stay_override_map(patch)

    evaluated = []
    for perm_index, order in enumerate(permutations(ids)):
        result = propagate(
            list(order),
            date_str=date_str,
            start=start,
            pois=active,
            edges=edges,
            taxi_allowed=taxi_allowed,
            walk_max_m=walk_max_m,
            patch=patch,
            stay_overrides=stay_overrides,
            leg_overrides=leg_overrides,
            end=end,
        )
        cls = classify_arrangement(result)
        failed, stale, unknown_poi = _failed_counts(result)
        duration = sum(int(l.get("durationSec") or 0) for l in result["legs"] if l.get("status") == "ok")
        evaluated.append({
            "permIndex": perm_index,
            "order": list(order),
            "class": cls,
            "result": result,
            "sort": {
                "C": (
                    result.get("timingPenaltyMin", result.get("mealPenaltyMin", 0)),
                    result.get("finishAt") or 10**12,
                    duration,
                    perm_index,
                ),
                "V": (
                    len(result["violations"]),
                    sum(1 for v in result["violations"] if v["code"] == "CLOSED_DAY"),
                    _v_slack_sum(result),
                    result.get("timingPenaltyMin", result.get("mealPenaltyMin", 0)),
                    perm_index,
                ),
                "U": (
                    failed,
                    stale,
                    unknown_poi,
                    result.get("timingPenaltyMin", result.get("mealPenaltyMin", 0)),
                    perm_index,
                ),
            }[cls],
            "failed": failed,
            "stale": stale,
            "unknownPoi": unknown_poi,
        })

    groups = {"C": [], "V": [], "U": []}
    for item in evaluated:
        groups[item["class"]].append(item)
    for cls in groups:
        groups[cls].sort(key=lambda x: x["sort"])

    if groups["C"]:
        chosen = groups["C"][0]
        status = "feasible"
    elif groups["U"]:
        chosen = groups["U"][0]
        status = "indeterminate"
    elif groups["V"]:
        chosen = groups["V"][0]
        status = "infeasible"
    else:
        # 理论不可达：至少一个启用 POI。
        chosen = None
        status = "infeasible"

    hours_status, unknown_count = hours_check(active, date_str, patch)
    if not active:
        return {
            "dayIndex": day_index,
            "date": date_str,
            "empty": True,
            "planningStatus": "feasible",
            "dataIntegrity": "complete",
            "hoursCheck": "executed",
            "items": [], "legs": [], "violations": [], "conflicts": [],
            "unknowns": [], "totalWalkM": 0, "finishAt": None,
            "mealPenaltyMin": 0, "mealWarnings": [],
            "visitPenaltyMin": 0, "visitWarnings": [], "timingPenaltyMin": 0,
            "uncomputedArrangementCount": 0, "permIndex": None,
            "poiOrder": [],
        }

    result = chosen["result"] if chosen else {
        "items": [], "legs": [], "violations": [], "unknowns": [],
        "finishAt": None, "totalWalkM": 0,
    }
    integrity = aggregate_data_integrity(result.get("legs", []))
    uncomputed = len(groups["U"])

    return {
        "dayIndex": day_index,
        "date": date_str,
        "empty": False,
        "planningStatus": status,
        "dataIntegrity": integrity,
        "hoursCheck": hours_status,
        "hoursUnknownCount": unknown_count,
        "items": result.get("items", []),
        "legs": result.get("legs", []),
        "violations": result.get("violations", []),
        "conflicts": [],
        "unknowns": result.get("unknowns", []),
        "totalWalkM": result.get("totalWalkM", 0),
        "finishAt": result.get("finishAt"),
        "mealPenaltyMin": result.get("mealPenaltyMin", 0),
        "mealWarnings": result.get("mealWarnings", []),
        "visitPenaltyMin": result.get("visitPenaltyMin", 0),
        "visitWarnings": result.get("visitWarnings", []),
        "timingPenaltyMin": result.get("timingPenaltyMin", result.get("mealPenaltyMin", 0)),
        "uncomputedArrangementCount": uncomputed,
        "permIndex": chosen["permIndex"] if chosen else None,
        "poiOrder": chosen["order"] if chosen else [],
        "classCounts": {k: len(v) for k, v in groups.items()},
        "infeasibilityScope": "policy_search_exhausted" if status == "infeasible" else None,
        "searchLimitations": ["greedy_segment_selection", "mode_enumeration_limited"]
        if status == "infeasible" else [],
        "provenHardImpossibility": False,
    }
