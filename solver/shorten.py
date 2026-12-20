"""缩短量计算、传播重算验证与多点累试。"""
from __future__ import annotations

import math
from typing import Any

from .constants import DAY_END_SEC, STAY_MIN_RANGE
from .timeline import propagate


def reduce_min_for_open(slack_sec: int) -> int:
    return math.ceil(abs(int(slack_sec)) / 60)


def shrink_stay_min(current_min: int, slack_sec: int) -> int | None:
    """OPEN 单点缩短后的分钟；低于 5 分钟不提供。"""
    reduce_min = reduce_min_for_open(slack_sec)
    target = int(current_min) - reduce_min
    if target < STAY_MIN_RANGE[0]:
        return None
    return target


def _target_leave(result: dict, poi_id: str) -> int | None:
    for item in result.get("items", []):
        if item["poiId"] == poi_id:
            return item.get("leaveAtSec")
    return None


def _first_overtime_violation(result: dict) -> dict | None:
    for v in result.get("violations", []):
        if v["code"] == "STATION_OVERTIME":
            return v
    return None


def _propagate_with(
    context: dict,
    order_ids: list[str],
    stay_overrides: dict[str, int],
) -> dict:
    return propagate(
        order_ids,
        date_str=context["date_str"],
        start=context["start"],
        pois=context["pois"],
        edges=context["edges"],
        taxi_allowed=context.get("taxi_allowed", False),
        walk_max_m=context.get("walk_max_m", 3000),
        patch=context.get("patch"),
        stay_overrides=stay_overrides,
        leg_overrides=context.get("leg_overrides"),
    )


def gain_for_shrink(
    context: dict,
    order_ids: list[str],
    base_result: dict,
    changed_poi_id: str,
    candidate_stay_min: int,
    measure_poi_id: str | None = None,
    base_overrides: dict[str, int] | None = None,
) -> int:
    """单独缩短 changed_poi 后，测量站（默认自身）leave 的实际提前秒数。"""
    measure_poi_id = measure_poi_id or changed_poi_id
    base_leave = _target_leave(base_result, measure_poi_id)
    if base_leave is None:
        return 0
    overrides = dict(base_overrides or {})
    overrides[changed_poi_id] = candidate_stay_min
    trial = _propagate_with(context, order_ids, overrides)
    new_leave = _target_leave(trial, measure_poi_id)
    if new_leave is None:
        return 0
    return max(0, base_leave - new_leave)


def build_overtime_shrink_patch(
    context: dict,
    order_ids: list[str],
    base_result: dict,
    *,
    allow_must_go: bool = False,
    existing_overrides: dict[str, int] | None = None,
) -> dict[str, Any]:
    """
    逆序累试违反站及其前序站；每一步都用 propagate 重算。
    第一轮 mustGo=false；若需要必去点且未授权，返回 needsMustGoConfirm。
    """
    violation = _first_overtime_violation(base_result)
    if not violation:
        return {"status": "not_applicable", "overrides": []}

    target_id = violation["poiId"]
    if target_id not in order_ids:
        return {"status": "no_action", "overrides": [], "reason": "target_missing"}
    end_idx = order_ids.index(target_id)
    candidates = list(reversed(order_ids[: end_idx + 1]))
    pois_by_id = {p["poiId"]: p for p in context["pois"]}

    overrides = dict(existing_overrides or {})
    current_result = base_result
    used_must_go: list[str] = []

    for poi_id in candidates:
        current_leave = _target_leave(current_result, target_id)
        if current_leave is not None and current_leave <= DAY_END_SEC:
            break

        poi = pois_by_id[poi_id]
        is_must = bool(poi.get("mustGo"))
        if is_must and not allow_must_go:
            continue

        current_stay = int(
            overrides.get(poi_id)
            or next((i["stayMin"] for i in current_result["items"] if i["poiId"] == poi_id), None)
            or poi.get("stayMin", 40)
        )
        floor_stay = STAY_MIN_RANGE[0]
        if current_stay <= floor_stay:
            continue

        # 先验证压到地板是否有真实增益；时间门控站可能 gain=0。
        floor_trial_overrides = dict(overrides)
        floor_trial_overrides[poi_id] = floor_stay
        floor_result = _propagate_with(context, order_ids, floor_trial_overrides)
        floor_leave = _target_leave(floor_result, target_id)
        current_target_leave = _target_leave(current_result, target_id)
        floor_gain = (current_target_leave - floor_leave) if floor_leave is not None else 0
        if floor_gain <= 0:
            continue

        excess_sec = max(0, current_target_leave - DAY_END_SEC)
        # 非最后贡献点：若地板增益小于剩余超时，直接压到 5 分钟。
        if floor_gain < excess_sec:
            overrides[poi_id] = floor_stay
            current_result = floor_result
            if is_must:
                used_must_go.append(poi_id)
            continue

        # 最后贡献点：按分钟取最小缩短量，并重算校准（最多再降几分钟）。
        reduce_min = math.ceil(excess_sec / 60)
        chosen_stay = max(floor_stay, current_stay - reduce_min)
        trial_overrides = dict(overrides)
        trial_overrides[poi_id] = chosen_stay
        trial_result = _propagate_with(context, order_ids, trial_overrides)
        trial_leave = _target_leave(trial_result, target_id)

        while (
            trial_leave is not None
            and trial_leave > DAY_END_SEC
            and chosen_stay > floor_stay
        ):
            chosen_stay -= 1
            trial_overrides[poi_id] = chosen_stay
            trial_result = _propagate_with(context, order_ids, trial_overrides)
            trial_leave = _target_leave(trial_result, target_id)

        overrides[poi_id] = chosen_stay
        current_result = trial_result
        if is_must:
            used_must_go.append(poi_id)

    final_leave = _target_leave(current_result, target_id)
    if final_leave is not None and final_leave <= DAY_END_SEC:
        patch = [
            {"poiId": pid, "stayMin": mins}
            for pid, mins in overrides.items()
            if pid in order_ids
        ]
        return {
            "status": "ok",
            "overrides": patch,
            "usedMustGo": used_must_go,
            "needsConfirm": bool(used_must_go),
            "finalLeaveSec": final_leave,
        }

    # 非必去候选已耗尽；检查是否存在可在确认后缩短的必去点。
    if not allow_must_go:
        must_available = any(
            bool(pois_by_id[pid].get("mustGo"))
            and int(pois_by_id[pid].get("stayMin", 5)) > STAY_MIN_RANGE[0]
            for pid in candidates
        )
        if must_available:
            return {
                "status": "needs_must_go_confirm",
                "overrides": [],
                "needsConfirm": True,
                "reason": "must_go_shrink_requires_confirmation",
            }

    return {"status": "no_action", "overrides": [], "reason": "insufficient_shrink_gain"}


def merge_stay_overrides(*groups: list[dict]) -> list[dict]:
    merged: dict[str, int] = {}
    for group in groups:
        for item in group or []:
            pid, mins = item["poiId"], int(item["stayMin"])
            # 缩短量更大 = 最终 stayMin 更小；同点取较小值。
            merged[pid] = min(mins, merged[pid]) if pid in merged else mins
    return [{"poiId": pid, "stayMin": mins} for pid, mins in sorted(merged.items())]
