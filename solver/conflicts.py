"""把求解结果转换为 v23 冲突卡片选项；本模块不执行重算。"""
from __future__ import annotations

from typing import Any

from .shorten import shrink_stay_min, build_overtime_shrink_patch

PRIORITY = {
    "STATION_OVERTIME": 0,
    "OPEN_HOURS_VIOLATION": 1,
    "CLOSED_DAY": 2,
}

NON_RETRYABLE_MATRIX_REASONS = {
    "no_result", "invalid_params", "invalid_key", "quota_exceeded", "data_missing",
}


def _item(day: dict, poi_id: str) -> dict | None:
    return next((i for i in day.get("items", []) if i.get("poiId") == poi_id), None)


def _incoming_leg(day: dict, poi_id: str) -> dict | None:
    legs = day.get("legs", [])
    for leg in reversed(legs):
        if leg.get("toId") == poi_id and leg.get("status") != "not_computed":
            return leg
    return None


def _delete_option(poi: dict) -> dict:
    return {
        "action": "delete",
        "label": "删除该点",
        "patch": {"removedPoiIds": [poi["poiId"]]},
        "needsConfirm": bool(poi.get("mustGo")),
    }


def _drive_option(leg: dict | None, existing_drive_pairs: set[tuple[str, str]]) -> dict | None:
    if not leg:
        return None
    pair = (leg.get("fromId"), leg.get("toId"))
    if pair in existing_drive_pairs:
        return None
    if leg.get("approved") not in {"walk", None} and leg.get("status") != "failed":
        return None
    return {
        "action": "drive_leg",
        "label": "这一段改为打车",
        "patch": {"legOverrides": [{"fromId": pair[0], "toId": pair[1], "mode": "drive"}]},
        "needsConfirm": False,
    }


def _existing_drive_pairs(patch: dict | None) -> set[tuple[str, str]]:
    return {
        (x["fromId"], x["toId"])
        for x in (patch or {}).get("legOverrides", [])
        if x.get("mode") == "drive"
    }


def _hours_supply_option(poi_id: str) -> dict:
    return {
        "action": "supply_hours",
        "label": "补充当天营业时间",
        "patch": None,
        "form": {
            "kind": "supply_hours",
            "poiId": poi_id,
            "fields": [{"name": "openTime", "type": "time"}, {"name": "closeTime", "type": "time"}],
        },
        "needsConfirm": False,
    }


def build_day_conflicts(
    day: dict,
    *,
    pois: list[dict],
    date_str: str,
    start: dict,
    edges: dict,
    taxi_allowed: bool,
    walk_max_m: int,
    patch: dict | None = None,
) -> list[dict]:
    if day.get("empty"):
        return []

    patch = patch or {}
    pois_by_id = {p["poiId"]: p for p in pois}
    drive_pairs = _existing_drive_pairs(patch)
    conflicts: list[dict] = []

    # 按 POI 合并 OPEN/OVERTIME/CLOSED；数据层 violations 仍保留多条。
    grouped: dict[str, list[dict]] = {}
    for violation in day.get("violations", []):
        pid = violation.get("poiId") or "_route"
        grouped.setdefault(pid, []).append(violation)

    for poi_id, violations in grouped.items():
        poi = pois_by_id.get(poi_id, {"poiId": poi_id, "mustGo": False})
        codes = sorted({v["code"] for v in violations}, key=lambda c: PRIORITY.get(c, 9))
        primary = codes[0]
        slack_values = [v.get("slackSec") for v in violations if v.get("slackSec") is not None]
        slack = min(slack_values) if slack_values else None
        options: list[dict] = []

        if "CLOSED_DAY" in codes:
            options.append(_delete_option(poi))
            force_date = date_str
            options.append({
                "action": "force_open_today",
                "label": "我确认当天开放，按全天安排",
                "patch": {"forceOpenTodayOverride": {"poiId": poi_id, "date": force_date}},
                "needsConfirm": True,
            })

        if "OPEN_HOURS_VIOLATION" in codes:
            item = _item(day, poi_id)
            open_v = next(v for v in violations if v["code"] == "OPEN_HOURS_VIOLATION")
            if item:
                target_stay = shrink_stay_min(item["stayMin"], open_v["slackSec"])
                if target_stay is not None:
                    options.append({
                        "action": "shrink_stay",
                        "label": f"缩短至 {target_stay} 分钟",
                        "patch": {"stayOverrides": [{"poiId": poi_id, "stayMin": target_stay}]},
                        "needsConfirm": bool(poi.get("mustGo")),
                    })

            window = poi.get("openWindow") or {}
            segments = window.get("segments") or []
            if len(segments) > 1:
                options.append({
                    "action": "choose_segment",
                    "label": "尝试其他营业时段",
                    "patch": None,
                    "choices": [
                        {"segmentIndex": i, "label": f"{s.get('openTime')}–{s.get('closeTime')}"}
                        for i, s in enumerate(segments)
                    ],
                })

            drive = _drive_option(_incoming_leg(day, poi_id), drive_pairs)
            if drive:
                options.append(drive)
            options.append(_delete_option(poi))

        if "STATION_OVERTIME" in codes and "CLOSED_DAY" not in codes:
            context = {
                "date_str": date_str,
                "start": start,
                "pois": pois,
                "edges": edges,
                "taxi_allowed": taxi_allowed,
                "walk_max_m": walk_max_m,
                "patch": patch,
                "leg_overrides": {
                    (x["fromId"], x["toId"]): x["mode"]
                    for x in patch.get("legOverrides", [])
                },
            }
            shrink = build_overtime_shrink_patch(
                context, day.get("poiOrder", []), day,
                allow_must_go=False,
            )
            if shrink.get("status") == "ok" and shrink.get("overrides"):
                options.append({
                    "action": "multi_shrink",
                    "label": "按建议缩短停留并重算",
                    "patch": {"stayOverrides": shrink["overrides"]},
                    "needsConfirm": bool(shrink.get("needsConfirm")),
                })
            elif shrink.get("status") == "needs_must_go_confirm":
                options.append({
                    "action": "shrink_must_go",
                    "label": "缩短必去点停留（需确认）",
                    "patch": None,
                    "needsConfirm": True,
                    "confirmHint": "must_go_shrink_requires_confirmation",
                })

            drive = _drive_option(_incoming_leg(day, poi_id), drive_pairs)
            if drive:
                options.append(drive)
            options.append(_delete_option(poi))

        conflicts.append({
            "code": primary,
            "poiIds": [poi_id],
            "constraint": primary,
            "slackSec": slack,
            "options": _dedupe_options(options),
        })

    # 路线失败/stale 导致的 U。
    for unknown in day.get("unknowns", []):
        if unknown.get("scope") != "leg":
            continue
        ref = unknown.get("refId", "")
        if "->" not in ref:
            continue
        from_id, to_id = ref.split("->", 1)
        leg = next((l for l in day.get("legs", [])
                    if l.get("fromId") == from_id and l.get("toId") == to_id), None)
        if not leg or leg.get("status") not in {"failed", "stale"}:
            continue
        options = []
        retryable = (
            leg.get("status") == "stale"
            or leg.get("reason") not in NON_RETRYABLE_MATRIX_REASONS
        )
        if retryable:
            options.append({
                "action": "retry_matrix",
                "label": "重新查询该路段",
                "patch": None,
                "retryMatrix": True,
            })
        drive = _drive_option(leg, drive_pairs)
        if drive:
            options.append(drive)
        if to_id in pois_by_id:
            options.append(_delete_option(pois_by_id[to_id]))
        conflicts.append({
            "code": "MATRIX_FAILED",
            "poiIds": [to_id],
            "constraint": leg.get("reason") or "matrix_unavailable",
            "slackSec": None,
            "options": _dedupe_options(options),
        })

    # 营业 unknown 导致的 U。
    for unknown in day.get("unknowns", []):
        if unknown.get("scope") != "poi":
            continue
        pid = unknown.get("refId")
        if pid not in pois_by_id:
            continue
        conflicts.append({
            "code": "HOURS_UNKNOWN",
            "poiIds": [pid],
            "constraint": "business_hours_unknown",
            "slackSec": None,
            "options": [
                _delete_option(pois_by_id[pid]),
                _hours_supply_option(pid),
            ],
        })

    return _dedupe_conflicts(conflicts)


def _dedupe_options(options: list[dict]) -> list[dict]:
    seen = set()
    out = []
    for opt in options:
        patch_key = repr(opt.get("patch"))
        key = (opt.get("action"), opt.get("label"), patch_key)
        if key in seen:
            continue
        seen.add(key)
        out.append(opt)
    return out


def _dedupe_conflicts(conflicts: list[dict]) -> list[dict]:
    seen = set()
    out = []
    for c in conflicts:
        key = (c["code"], tuple(c["poiIds"]), repr(c.get("slackSec")))
        if key in seen:
            # 合并 options。
            for old in out:
                if (old["code"], tuple(old["poiIds"])) == (c["code"], tuple(c["poiIds"])):
                    old["options"] = _dedupe_options(old["options"] + c["options"])
                    break
            continue
        seen.add(key)
        out.append(c)
    return out
