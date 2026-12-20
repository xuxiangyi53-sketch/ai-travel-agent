"""plan 创建、后台执行、聚合、取消、快照与回放的应用服务。"""
from __future__ import annotations

import math
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable

from . import POLICY_VERSION
from .amap_matrix import (
    AmapMatrixClient, mark_adopted_sources, BudgetExhausted,
    FatalMatrixError, MatrixCancelled,
)
from .budget import DayBudget, queue_starved_while_waiting
from .cache import JsonCache
from .constants import (
    TZ, MATRIX_USAGE_NOTE, WALK_SPEED_MPS, DRIVE_SPEED_MPS,
    PACKING_DAY_LIMIT_SEC, DAY_START_SEC,
)
from .geo import haversine_m
from .enumerate import solve_day
from .conflicts import build_day_conflicts
from .hours import evaluate_hours
from .matrix import request_hash
from .shorten import build_overtime_shrink_patch
from .planning import (
    validate_request, validate_patch, merge_pois, assign_days_first_fit,
)
from .store import PlanStore, owner_token, owner_hash, make_plan_id
from .timeutil import tzinfo
from .timeline import START_ID


class ValidationError(Exception):
    def __init__(self, errors: list[dict], status_code: int = 400):
        super().__init__("validation_failed")
        self.errors = errors
        self.status_code = status_code


class CapacityError(Exception):
    def __init__(self, unplaced: list[str], diagnostics: list[dict] | None = None):
        super().__init__("DAY_CAPACITY_EXCEEDED")
        self.unplaced = unplaced
        self.diagnostics = diagnostics or []


class QueueFull(Exception):
    pass


def _add_days(date_str: str, n: int) -> str:
    d = datetime.fromisoformat(date_str).date() + timedelta(days=n)
    return d.isoformat()


def _worst(values: list[str], rank: dict[str, int]) -> str | None:
    vals = [v for v in values if v]
    if not vals:
        return None
    return sorted(vals, key=lambda x: rank.get(x, 99))[0]


class PlanService:
    def __init__(
        self,
        runtime_dir: str | Path = "runtime/plan",
        *,
        amap_key: str | None = None,
        matrix_fetcher: Callable | None = None,
        accepted_at: datetime | None = None,
        monotonic_clock: Callable[[], float] | None = None,
    ):
        self.store = PlanStore(runtime_dir)
        self.clock = monotonic_clock or time.monotonic
        self.enqueued_at: dict[str, float] = {}
        self.runtime_dir = Path(runtime_dir)
        self.amap_key = amap_key
        self.matrix_fetcher = matrix_fetcher
        self.accepted_at = accepted_at
        self.executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="plan")
        self.cancel_events: dict[str, threading.Event] = {}
        self._lock = threading.Lock()
        self._active = 0
        self._waiting = 0

    def create_plan(
        self,
        request: dict,
        *,
        accepted_at_override: datetime | None = None,
        owner_token_value: str | None = None,
        matrix_force_by_day: dict | None = None,
    ) -> tuple[str, str]:
        accepted = accepted_at_override or self.accepted_at or datetime.now(tzinfo())
        errors, warnings, clamped = validate_request(request, accepted)
        if errors:
            raise ValidationError(errors)

        req = dict(request)
        req.setdefault("walkMaxM", clamped.get("walkMaxM", 3000))
        req.setdefault("walkBudgetM", clamped.get("walkBudgetM", 6000))
        patch = req.get("patch") or {}
        removed = set(patch.get("removedPoiIds", []))

        start = dict(req["start"])
        start["poiId"] = START_ID
        pois, merge_warnings = merge_pois(req.get("pois", []), start)
        for p in pois:
            if p["poiId"] in removed:
                p["removedByUser"] = True

        patch_errors = validate_patch(
            patch,
            start_date=req["startDate"],
            day_count=int(req["dayCount"]),
            pois=pois,
        )
        if patch_errors:
            raise ValidationError(patch_errors)

        day_count = int(req["dayCount"])
        assignment, unplaced = assign_days_first_fit(
            pois,
            day_count,
            start,
            bool(req.get("taxiAllowed", False)),
            balance_across_days=bool(req.get("balanceDays", False)),
            daily_quotas=req.get("dailyQuotas"),
            daily_budget_sec=req.get("dailyBudgetSec"),
        )
        if unplaced:
            raise CapacityError(
                unplaced,
                self._capacity_diagnostics(start, pois, unplaced, bool(req.get("taxiAllowed", False))),
            )

        with self._lock:
            if self._active + self._waiting >= 4:
                raise QueueFull()
            self._waiting += 1

        token = owner_token_value or owner_token()
        plan_id = make_plan_id()
        req["_mergedPois"] = pois
        req["_assignment"] = assignment
        req["_warnings"] = [*warnings, *merge_warnings]
        if matrix_force_by_day is not None:
            req["_matrixForceByDay"] = matrix_force_by_day
        req["acceptedAt"] = accepted.isoformat()

        state = {
            "planId": plan_id,
            "ownerTokenHash": owner_hash(token),
            "status": "queued",
            "stage": "queued",
            "progress": {"dayIndex": None, "done": 0, "total": None, "queuedSec": 0,
                         "remainingBudgetSec": None, "stalledSec": 0},
            "request": req,
            "acceptedAt": req["acceptedAt"],
            "dayAssignment": assignment,
            "dayStates": {},
            "matrixCalls": [],
            "warnings": req["_warnings"],
            "result": None,
            "policyVersion": POLICY_VERSION,
            "createdAt": datetime.now(tzinfo()).isoformat(),
            "updatedAt": datetime.now(tzinfo()).isoformat(),
        }
        self.store.create(plan_id, state)
        event = threading.Event()
        self.cancel_events[plan_id] = event
        self.enqueued_at[plan_id] = self.clock()
        self.executor.submit(self._run_guarded, plan_id, event)
        return plan_id, token

    @staticmethod
    def _capacity_diagnostics(
        start: dict,
        pois: list[dict],
        unplaced: list[str],
        taxi_allowed: bool,
    ) -> list[dict]:
        by_id = {p["poiId"]: p for p in pois}
        speed = DRIVE_SPEED_MPS if taxi_allowed else WALK_SPEED_MPS
        mode = "drive_optimistic" if taxi_allowed else "walk_optimistic"
        out = []
        for pid in unplaced:
            poi = by_id.get(pid)
            if not poi:
                continue
            distance_m = haversine_m(start, poi)
            travel_sec = int(distance_m / speed)
            stay_sec = int(poi.get("stayMin", 0)) * 60
            total_sec = travel_sec + stay_sec
            out.append({
                "poiId": pid,
                "name": poi.get("name"),
                "distanceM": int(distance_m),
                "travelModeEstimate": mode,
                "estimatedTravelSec": travel_sec,
                "staySec": stay_sec,
                "estimatedSinglePoiSec": total_sec,
                "dayPackingLimitSec": PACKING_DAY_LIMIT_SEC,
                "exceedsSinglePoiLimit": total_sec > PACKING_DAY_LIMIT_SEC,
            })
        return out

    def _run_guarded(self, plan_id: str, cancel_event: threading.Event) -> None:
        with self._lock:
            self._waiting -= 1
            self._active += 1
        try:
            state = self.store.read_state(plan_id) or {}
            day_count = int((state.get("request") or {}).get("dayCount", 1))
            queued_sec = int(self.clock() - self.enqueued_at.get(plan_id, self.clock()))
            if queue_starved_while_waiting(queued_sec, day_count):
                self._write_timeout(plan_id, state, "QUEUE_STARVED", queued_sec)
                return
            self._run(plan_id, cancel_event)
        except Exception as exc:  # noqa: BLE001 - 后台任务必须落失败状态
            self.store.update_state(plan_id, lambda s: s.update({
                "status": "failed",
                "stage": "failed",
                "error": str(exc),
            }))
        finally:
            with self._lock:
                self._active -= 1

    def _fetch_matrix(
        self,
        nodes,
        city_adcode,
        city_name,
        budget,
        day_index,
        force_dest_types=None,
        cancel_check=None,
    ):
        if self.matrix_fetcher is not None:
            return self.matrix_fetcher(nodes, city_adcode, city_name, budget, day_index)
        if not self.amap_key:
            return {}, [{
                "name": "amap_distance", "kind": "matrix", "status": "failed",
                "cached": False, "fetchedAt": None, "adoptedBySolver": False,
                "httpSeq": 0, "destination": None, "type": None,
                "errorReason": "missing_amap_key",
            }]
        cache = JsonCache(self.runtime_dir / "matrix_cache")
        client = AmapMatrixClient(self.amap_key, cache)
        return client.fetch_day(
            nodes, city_adcode=city_adcode, city_name=city_name,
            budget=budget, day_index=day_index,
            force_dest_types=force_dest_types, cancel_check=cancel_check,
        )

    def _run(self, plan_id: str, cancel_event: threading.Event) -> None:
        state = self.store.read_state(plan_id)
        req = state["request"]
        pois_all = req["_mergedPois"]
        assignment = req["_assignment"]
        start = dict(req["start"])
        start["poiId"] = START_ID
        patch = req.get("patch") or {}
        force_matrix = req.get("_matrixForceByDay") or {}
        day_count = int(req["dayCount"])
        lodging_by_id = {
            str(h.get("poiId") or h.get("poiKey")): h
            for h in (req.get("lodging") or [])
            if isinstance(h, dict)
        }
        lodging_nights = req.get("lodgingNights") or []

        def lodging_for_night(night_index: int) -> dict | None:
            if night_index < 0 or night_index >= len(lodging_nights):
                return None
            return lodging_by_id.get(str(lodging_nights[night_index]))

        self.store.update_state(plan_id, lambda s: s.update({
            "status": "running",
            "stage": "requesting_matrix",
        }))

        days = []
        all_sources = []
        matrices = []
        fatal_reason = None

        for day_index in range(day_count):
            if cancel_event.is_set():
                self._write_cancelled(plan_id, days, req, state)
                return

            date_str = _add_days(req["startDate"], day_index)
            ids = assignment.get(str(day_index), assignment.get(day_index, []))
            day_pois = [p for p in pois_all if p["poiId"] in ids and not p.get("removedByUser")]
            checkout_hotel = lodging_for_night(day_index - 1) if day_index > 0 else None
            checkin_hotel = lodging_for_night(day_index) if day_index < day_count - 1 else None
            day_start = checkout_hotel or start
            day_end = checkin_hotel
            nodes = [{"id": START_ID, "name": day_start.get("name"), "lat": day_start["lat"], "lng": day_start["lng"]}]
            nodes += [{"id": p["poiId"], "name": p.get("name"), "lat": p["lat"], "lng": p["lng"]} for p in day_pois]
            if day_end and not any(n["id"] == day_end["poiId"] for n in nodes):
                nodes.append({
                    "id": day_end["poiId"], "name": day_end.get("name"),
                    "lat": day_end["lat"], "lng": day_end["lng"],
                })

            budget = DayBudget(day_index, time.monotonic())
            try:
                force_keys = force_matrix.get(str(day_index), force_matrix.get(day_index))
                force_dest_types = {tuple(x) for x in force_keys} if force_keys else None
                edges, sources = self._fetch_matrix(
                    nodes, day_start.get("adcode") or start.get("adcode"), req.get("city"), budget, day_index,
                    force_dest_types=force_dest_types,
                    cancel_check=cancel_event.is_set,
                )
            except MatrixCancelled:
                self._write_cancelled(plan_id, days, req, state)
                return
            except (FatalMatrixError, BudgetExhausted) as exc:
                edges, sources = {}, [{
                    "name": "amap_distance", "kind": "matrix",
                    "status": "quota" if isinstance(exc, FatalMatrixError) else "failed",
                    "cached": False, "fetchedAt": None, "adoptedBySolver": False,
                    "httpSeq": 0, "destination": None, "type": None,
                    "errorReason": getattr(exc, "reason", str(exc)),
                }]
                fatal_reason = getattr(exc, "reason", str(exc))

            self.store.update_state(plan_id, lambda s: s.update({
                "stage": "enumerating",
                "progress": {
                    "dayIndex": day_index,
                    "done": 0,
                    "total": math.factorial(len(day_pois)),
                    "queuedSec": 0,
                    "remainingBudgetSec": max(0, budget.remaining_sec()),
                    "stalledSec": budget.stalled_sec(),
                },
            }))

            day = solve_day(
                day_index=day_index,
                date_str=date_str,
                start=day_start,
                pois=day_pois,
                edges=edges,
                taxi_allowed=bool(req.get("taxiAllowed", False)),
                walk_max_m=int(req.get("walkMaxM", 3000)),
                patch=patch,
                end=day_end,
            )
            day["lodging"] = {
                "checkoutPoiId": checkout_hotel.get("poiId") if checkout_hotel else None,
                "checkinPoiId": checkin_hotel.get("poiId") if checkin_hotel else None,
            }
            day["conflicts"] = build_day_conflicts(
                day,
                pois=day_pois,
                date_str=date_str,
                start=day_start,
                edges=edges,
                taxi_allowed=bool(req.get("taxiAllowed", False)),
                walk_max_m=int(req.get("walkMaxM", 3000)),
                patch=patch,
            )
            mark_adopted_sources(sources, day.get("legs", []))
            all_sources.extend(sources)
            matrices.append(self._matrix_view(day_index, nodes, edges))
            days.append(day)

            progress = {
                "dayIndex": day_index,
                "done": (day_index + 1) * 14,
                "total": 14 * day_count,
                "queuedSec": 0,
                "remainingBudgetSec": budget.remaining_sec(),
                "stalledSec": budget.stalled_sec(),
            }
            self.store.update_state(plan_id, lambda s: s.__setitem__("progress", progress))

        if cancel_event.is_set():
            self._write_cancelled(plan_id, days, req, state)
            return

        self.store.update_state(plan_id, lambda s: s.update({"stage": "composing"}))
        result = self._aggregate(plan_id, req, days, matrices, all_sources, fatal_reason)
        result["ownerTokenHash"] = state.get("ownerTokenHash")
        self.store.write_result(plan_id, result)
        snapshot = {
            "recordedAt": datetime.now(tzinfo()).isoformat(),
            "normalizedRequest": {k: v for k, v in req.items() if not k.startswith("_")},
            "acceptedAt": req["acceptedAt"],
            "dayAssignment": assignment,
            "poiSnapshots": pois_all,
            "matrixCalls": all_sources,
            "result": result,
            "warnings": req.get("_warnings", []),
        }
        snapshot_id = self.store.save_snapshot(plan_id, snapshot)
        result["snapshotId"] = snapshot_id

        def mark_done(latest: dict) -> None:
            latest["status"] = "done"
            latest["stage"] = "done"
            latest["result"] = result
            latest["snapshotId"] = snapshot_id

        self.store.update_state(plan_id, mark_done)

    @staticmethod
    def _matrix_view(day_index, nodes, edges):
        cells = []
        for a in nodes:
            row = []
            for b in nodes:
                if a["id"] == b["id"]:
                    row.append({"walk": None, "drive": None})
                else:
                    row.append(edges.get((a["id"], b["id"]), {"walk": None, "drive": None}))
            cells.append(row)
        return {"dayIndex": day_index, "nodes": nodes, "cells": cells}

    def _aggregate(self, plan_id, req, days, matrices, sources, fatal_reason):
        if any(d["planningStatus"] == "infeasible" for d in days):
            status = "infeasible"
        elif all(d["planningStatus"] == "feasible" for d in days):
            status = "feasible"
        else:
            status = "indeterminate"

        integrity = _worst(
            [d.get("dataIntegrity") for d in days if not d.get("empty")],
            {"partial": 0, "stale": 1, "complete": 2},
        ) or "complete"
        hours = _worst(
            [d.get("hoursCheck") for d in days if not d.get("empty")],
            {"skipped": 0, "partially_checked": 1, "executed": 2},
        ) or "executed"

        limitations = []
        if status == "infeasible":
            limitations = ["greedy_segment_selection", "mode_enumeration_limited"]

        return {
            "planId": plan_id,
            "planningStatus": status,
            "dataIntegrity": integrity,
            "hoursCheck": hours,
            "tz": TZ,
            "dayCount": int(req["dayCount"]),
            "acceptedAt": req["acceptedAt"],
            "infeasibilityScope": "policy_search_exhausted" if status == "infeasible" else None,
            "searchLimitations": limitations,
            "provenHardImpossibility": False,
            "days": days,
            "matrices": matrices,
            "matrixSources": sources,
            "matrixUsageNote": MATRIX_USAGE_NOTE,
            "warnings": req.get("_warnings", []),
            "plannedAt": datetime.now(tzinfo()).isoformat(),
            "cancelledAt": None,
            "ownerTokenHash": owner_hash(""),  # 从 state 覆盖
            "requestHash": request_hash({k: v for k, v in req.items() if not k.startswith("_")}),
            "policyVersion": POLICY_VERSION,
            "fatalReason": fatal_reason,
        }

    def _write_timeout(self, plan_id: str, state: dict, code: str, waited_sec: int) -> None:
        req = state.get("request") or {}
        result = {
            "planId": plan_id,
            "planningStatus": "failed",
            "failureCode": code,
            "failureMessage": "排队或等待外部数据超过保护时间，请稍后重试或减少天数后重试。",
            "waitedSec": waited_sec,
            "dataIntegrity": None,
            "hoursCheck": None,
            "tz": TZ,
            "dayCount": int(req.get("dayCount", 1)),
            "acceptedAt": req.get("acceptedAt"),
            "infeasibilityScope": None,
            "searchLimitations": [],
            "provenHardImpossibility": False,
            "days": [],
            "matrices": [],
            "matrixSources": [],
            "matrixUsageNote": MATRIX_USAGE_NOTE,
            "warnings": [],
            "plannedAt": datetime.now(tzinfo()).isoformat(),
            "cancelledAt": None,
            "ownerTokenHash": state.get("ownerTokenHash"),
            "requestHash": request_hash({k: v for k, v in req.items() if not k.startswith("_")}),
            "policyVersion": POLICY_VERSION,
        }
        self.store.write_result(plan_id, result)

        def mark_failed(latest: dict) -> None:
            latest["status"] = "failed"
            latest["stage"] = code.lower()
            latest["error"] = code
            latest["result"] = result

        self.store.update_state(plan_id, mark_failed)

    def _write_cancelled(self, plan_id, days, req, state):
        result = {
            "planId": plan_id,
            "planningStatus": "cancelled",
            "dataIntegrity": None,
            "hoursCheck": None,
            "tz": TZ,
            "dayCount": int(req["dayCount"]),
            "acceptedAt": req["acceptedAt"],
            "infeasibilityScope": None,
            "searchLimitations": [],
            "provenHardImpossibility": False,
            "days": days,
            "matrices": [],
            "matrixSources": [],
            "matrixUsageNote": MATRIX_USAGE_NOTE,
            "warnings": [],
            "plannedAt": datetime.now(tzinfo()).isoformat(),
            "cancelledAt": datetime.now(tzinfo()).isoformat(),
            "ownerTokenHash": state.get("ownerTokenHash"),
            "requestHash": request_hash({k: v for k, v in req.items() if not k.startswith("_")}),
            "policyVersion": POLICY_VERSION,
        }
        self.store.write_result(plan_id, result)

        def mark_cancelled(latest: dict) -> None:
            latest["status"] = "cancelled"
            latest["stage"] = "cancelled"
            latest["result"] = result

        self.store.update_state(plan_id, mark_cancelled)

    def get_progress(self, plan_id: str) -> dict | None:
        state = self.store.read_state(plan_id)
        return None if not state else {
            "stage": state.get("stage"),
            **state.get("progress", {}),
        }

    def get_result(self, plan_id: str) -> dict | None:
        path = self.store.dir_for(plan_id) / "result.json"
        if path.exists():
            import json
            return json.loads(path.read_text(encoding="utf-8"))
        state = self.store.read_state(plan_id)
        return None if not state else state.get("result")

    def cancel(self, plan_id: str) -> bool:
        event = self.cancel_events.get(plan_id)
        if event:
            event.set()
        def mark_cancel(state: dict) -> None:
            if state.get("status") in {"queued", "running"}:
                state["cancelRequested"] = True

        self.store.update_state(plan_id, mark_cancel)
        return True

    @staticmethod
    def _failed_dest_types(state: dict, day_index: int) -> list[list[str]]:
        result = state.get("result") or {}
        days = result.get("days") or []
        if not (0 <= day_index < len(days)):
            return []
        keys: set[tuple[str, str]] = set()
        for leg in days[day_index].get("legs", []):
            if leg.get("status") not in {"failed", "stale"}:
                continue
            mode = leg.get("requested") or leg.get("approved") or "walk"
            if mode not in {"walk", "drive"}:
                mode = "walk"
            keys.add((leg.get("toId"), mode))
        return [[dest, mode] for dest, mode in sorted(keys) if dest]

    def _build_confirmed_must_go_shrink(
        self,
        state: dict,
        old_req: dict,
        old_patch: dict,
        day_index: int,
    ) -> list[dict]:
        result = state.get("result")
        if not result:
            raise ValueError("PLAN_RESULT_NOT_READY")
        days = result.get("days") or []
        matrices = result.get("matrices") or []
        if not (0 <= day_index < len(days)) or day_index >= len(matrices):
            raise ValueError("INVALID_DAY_INDEX")

        day_result = days[day_index]
        matrix = matrices[day_index]
        nodes = matrix.get("nodes") or []
        cells = matrix.get("cells") or []
        edges = {}
        for i, a in enumerate(nodes):
            for j, b in enumerate(nodes):
                if i == j or i >= len(cells) or j >= len(cells[i]):
                    continue
                edges[(a["id"], b["id"])] = cells[i][j]

        assignment = old_req.get("_assignment") or {}
        ids = assignment.get(str(day_index), assignment.get(day_index, []))
        pois = [
            p for p in old_req.get("_mergedPois", [])
            if p.get("poiId") in ids and not p.get("removedByUser")
        ]
        start = dict(old_req["start"])
        start["poiId"] = START_ID
        stay_overrides = {
            x["poiId"]: int(x["stayMin"])
            for x in old_patch.get("stayOverrides", [])
        }
        leg_overrides = {
            (x["fromId"], x["toId"]): x["mode"]
            for x in old_patch.get("legOverrides", [])
        }
        context = {
            "date_str": _add_days(old_req["startDate"], day_index),
            "start": start,
            "pois": pois,
            "edges": edges,
            "taxi_allowed": bool(old_req.get("taxiAllowed", False)),
            "walk_max_m": int(old_req.get("walkMaxM", 3000)),
            "patch": old_patch,
            "leg_overrides": leg_overrides,
        }
        shrink = build_overtime_shrink_patch(
            context,
            day_result.get("poiOrder", []),
            day_result,
            allow_must_go=True,
            existing_overrides=stay_overrides,
        )
        if shrink.get("status") != "ok" or not shrink.get("overrides"):
            raise ValueError("MUST_GO_SHRINK_UNAVAILABLE")
        return shrink["overrides"]

    def revise(
        self,
        plan_id: str,
        new_patch: dict,
        owner_token_value: str,
        *,
        must_go_shrink_day: int | None = None,
        refresh_failed_day: int | None = None,
    ) -> tuple[str, str]:
        state = self.store.read_state(plan_id)
        if not state:
            raise FileNotFoundError(plan_id)
        old_req = state["request"]
        old_patch = old_req.get("patch") or {}
        new_patch = dict(new_patch or {})

        if must_go_shrink_day is not None:
            generated = self._build_confirmed_must_go_shrink(
                state, old_req, old_patch, int(must_go_shrink_day)
            )
            existing = list(new_patch.get("stayOverrides", []))
            new_patch["stayOverrides"] = [*existing, *generated]

        matrix_force = None
        if refresh_failed_day is not None:
            day_index = int(refresh_failed_day)
            keys = self._failed_dest_types(state, day_index)
            if not keys:
                raise ValueError("NO_FAILED_MATRIX_LEG")
            matrix_force = {str(day_index): keys}

        leg_map = {
            (x["fromId"], x["toId"]): x
            for x in old_patch.get("legOverrides", [])
        }
        for x in new_patch.get("legOverrides", []):
            leg_map[(x["fromId"], x["toId"])] = x

        stay_map = {x["poiId"]: x for x in old_patch.get("stayOverrides", [])}
        for x in new_patch.get("stayOverrides", []):
            stay_map[x["poiId"]] = x

        removed = set(old_patch.get("removedPoiIds", []))
        removed.update(new_patch.get("removedPoiIds", []))

        patch = {
            "legOverrides": list(leg_map.values()),
            "stayOverrides": list(stay_map.values()),
            "removedPoiIds": sorted(removed),
        }
        for key in ("segmentOverride", "forceOpenTodayOverride", "supplyHoursOverride"):
            if new_patch.get(key) is not None:
                patch[key] = new_patch[key]
            elif old_patch.get(key) is not None:
                patch[key] = old_patch[key]

        supply_history = list(old_patch.get("supplyHistory", []))
        incoming_supply = new_patch.get("supplyHoursOverride")
        if incoming_supply:
            history_entry = dict(incoming_supply)
            history_entry["submittedAt"] = datetime.now(tzinfo()).isoformat()
            history_poi = next(
                (p for p in old_req.get("_mergedPois", [])
                 if p.get("poiId") == incoming_supply.get("poiId")),
                None,
            )
            if history_poi and incoming_supply.get("date"):
                prior = evaluate_hours(
                    history_poi.get("openWindow"),
                    incoming_supply["date"],
                    DAY_START_SEC,
                    int(history_poi.get("stayMin", 40)),
                )
                history_entry.setdefault(
                    "originalState", prior.get("reason") or prior.get("status")
                )
            supply_history.append(history_entry)
        if supply_history:
            patch["supplyHistory"] = supply_history

        request = {
            k: v for k, v in old_req.items()
            if not k.startswith("_") and k not in {"acceptedAt"}
        }
        request["patch"] = patch
        accepted_at = datetime.fromisoformat(state["acceptedAt"])
        return self.create_plan(
            request,
            accepted_at_override=accepted_at,
            owner_token_value=owner_token_value,
            matrix_force_by_day=matrix_force,
        )

    def replay(self, plan_id: str, snapshot_id: str) -> dict | None:
        snap = self.store.read_snapshot(plan_id, snapshot_id)
        if not snap:
            return None
        if snap.get("policyVersion") != POLICY_VERSION:
            from . import POLICY_VERSION as CURRENT
            raise ValidationError([{"code": "POLICY_VERSION_MISMATCH",
                                    "snapshot": snap.get("policyVersion"),
                                    "current": CURRENT}], 409)
        return snap.get("result")
