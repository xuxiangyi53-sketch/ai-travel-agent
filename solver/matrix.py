"""矩阵缓存键与 walk/drive 唯一决策表。"""
from __future__ import annotations

import hashlib
import json
from typing import Any

from .constants import POLICY_VERSION, CACHE_TTL_SEC, WALK_TYPE, DRIVE_TYPE
from .geo import city_cache_key


def matrix_cache_key(
    *,
    city_adcode: str | None,
    city_name: str | None,
    destination: dict,
    origins: list[dict],
    mode: str,
) -> str:
    city = city_cache_key(city_adcode, city_name)
    dst = f"{destination['lng']:.6f},{destination['lat']:.6f}"
    origin_str = "|".join(f"{o['lng']:.6f},{o['lat']:.6f}" for o in origins)
    type_ = WALK_TYPE if mode == "walk" else DRIVE_TYPE
    raw = (
        f"/v3/distance|type={type_}|dst={dst}|origins={origin_str}"
        f"|city={city}|policyVersion={POLICY_VERSION}"
    )
    return hashlib.sha256(raw.encode()).hexdigest()


def cache_fresh(fetched_at_epoch: float, now_epoch: float) -> bool:
    return now_epoch - fetched_at_epoch <= CACHE_TTL_SEC


def _mode(cell: dict | None, mode: str) -> dict | None:
    if not cell:
        return None
    return cell.get(mode)


def decide_leg(
    edge_cell: dict[str, Any] | None,
    *,
    taxi_allowed: bool,
    override_mode: str | None,
    walk_max_m: int,
) -> dict[str, Any]:
    """严格按 v23 §8.2 顺序。edge_cell = {"walk": {...}, "drive": {...}}。"""
    walk = _mode(edge_cell, "walk")
    drive = _mode(edge_cell, "drive")

    def ok(m: dict | None) -> bool:
        return bool(m and m.get("status") == "ok" and m.get("durationSec") is not None)

    if override_mode:
        chosen = walk if override_mode == "walk" else drive
        if ok(chosen):
            return {
                "requested": override_mode,
                "approved": override_mode,
                "upgraded": False,
                "reason": "user override",
                "overLimit": False,
                "status": "ok",
                "distanceM": chosen.get("distanceM"),
                "durationSec": chosen.get("durationSec"),
            }
        status = (chosen or {}).get("status", "failed")
        return {
            "requested": override_mode,
            "approved": None,
            "upgraded": False,
            "reason": "override_no_result",
            "overLimit": False,
            "status": status if status in ("failed", "stale") else "failed",
            "distanceM": (chosen or {}).get("distanceM"),
            "durationSec": (chosen or {}).get("durationSec"),
        }

    if ok(walk) and int(walk["distanceM"]) <= walk_max_m:
        return {
            "requested": "walk", "approved": "walk", "upgraded": False,
            "reason": None, "overLimit": False, "status": "ok",
            "distanceM": walk["distanceM"], "durationSec": walk["durationSec"],
        }

    walk_over_limit = ok(walk) and int(walk["distanceM"]) > walk_max_m
    walk_unavailable_reason = None
    if not ok(walk):
        walk_unavailable_reason = "walk_no_result"
    elif walk_over_limit:
        walk_unavailable_reason = "walk_over_limit"

    if taxi_allowed and ok(drive):
        return {
            "requested": "drive", "approved": "drive", "upgraded": True,
            "reason": walk_unavailable_reason or "taxi_allowed",
            "overLimit": False, "status": "ok",
            "distanceM": drive["distanceM"], "durationSec": drive["durationSec"],
        }

    if walk_over_limit and not taxi_allowed:
        return {
            "requested": "walk", "approved": "walk", "upgraded": False,
            "reason": "walk_over_limit", "overLimit": True, "status": "ok",
            "distanceM": walk["distanceM"], "durationSec": walk["durationSec"],
        }

    # 无可用方式：保留 stale 语义，便于 U 排序与依据面板。
    if walk and walk.get("status") == "stale":
        status, reason = "stale", "walk_stale"
    elif drive and drive.get("status") == "stale":
        status, reason = "stale", "drive_stale"
    else:
        status, reason = "failed", walk_unavailable_reason or "no_available_mode"

    chosen = walk or drive or {}
    return {
        "requested": None, "approved": None, "upgraded": False,
        "reason": reason, "overLimit": False, "status": status,
        "distanceM": chosen.get("distanceM"), "durationSec": chosen.get("durationSec"),
    }


def request_hash(payload: dict) -> str:
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode()).hexdigest()
