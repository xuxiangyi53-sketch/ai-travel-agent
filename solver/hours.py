"""营业时间解析、周覆盖门槛、选段与用户审计 patch。"""
from __future__ import annotations

import copy
import re
from typing import Any

from .timeutil import iso_weekday, hhmm_to_sec


def _valid_segment(seg: dict) -> bool:
    try:
        o = hhmm_to_sec(seg["openTime"])
        c = hhmm_to_sec(seg["closeTime"])
    except (KeyError, TypeError, ValueError, IndexError):
        return False
    if o >= c:  # P0 不支持跨午夜
        return False
    days = seg.get("weekdays", [])
    if days == []:
        return True
    return isinstance(days, list) and all(isinstance(d, int) and 1 <= d <= 7 for d in days)


def week_coverage_complete(segments: list[dict]) -> bool:
    covered: set[int] = set()
    for seg in segments:
        days = seg.get("weekdays", [])
        if days == []:
            return True
        covered.update(days)
    return covered == set(range(1, 8))


def _segments_for_weekday(window: dict, weekday: int) -> list[tuple[int, dict]]:
    result = []
    for idx, seg in enumerate(window.get("segments", [])):
        days = seg.get("weekdays", [])
        if days == [] or weekday in days:
            result.append((idx, seg))
    return result


def unknown_result(reason: str, *, selected_index: int | None = None) -> dict:
    return {
        "status": "unknown",
        "reason": reason,
        "selectedSegmentIndex": selected_index,
        "effectiveArriveSec": None,
        "leaveAtSec": None,
        "waitSec": 0,
        "slackSec": None,
        "openTimeSec": None,
        "closeTimeSec": None,
    }


def evaluate_hours(
    window: dict | None,
    date_str: str,
    arrive_sec: int,
    stay_min: int,
    forced_segment_index: int | None = None,
) -> dict[str, Any]:
    """返回营业判定。unknown/low/覆盖不完整不会产生确定违规。"""
    weekday = iso_weekday(date_str)

    if not window:
        return unknown_result("missing_hours")

    kind = window.get("kind")
    confidence = window.get("confidence")

    if window.get("declaredByUser") and kind == "all_day":
        return _all_day(arrive_sec, stay_min, None)

    if kind == "unknown" or confidence == "low":
        return unknown_result(window.get("unknownReason") or "low_confidence")

    segments = window.get("segments", [])
    if kind in ("open_window", "open_window_multi"):
        if any(not _valid_segment(s) for s in segments):
            return unknown_result("invalid_or_cross_midnight")
        coverage_complete = window.get(
            "weekCoverageComplete", week_coverage_complete(segments)
        )
        is_reference = bool(window.get("referenceOnly"))
        if not coverage_complete and not window.get("declaredByUser") and not is_reference:
            # 未经完整星期覆盖校验、也没有显式参考标记的第三方时段只能保守降级。
            return unknown_result("week_coverage_incomplete")

        todays = _segments_for_weekday(window, weekday)
        if coverage_complete and not todays:
            return {
                "status": "closed_day",
                "reason": "closed_day",
                "selectedSegmentIndex": None,
                "effectiveArriveSec": None,
                "leaveAtSec": None,
                "waitSec": 0,
                "slackSec": None,
                "openTimeSec": None,
                "closeTimeSec": None,
            }

        candidates = []
        for idx, seg in todays:
            open_sec = hhmm_to_sec(seg["openTime"])
            close_sec = hhmm_to_sec(seg["closeTime"])
            effective = max(arrive_sec, open_sec)
            leave = effective + stay_min * 60
            slack = close_sec - leave
            candidates.append({
                "idx": idx,
                "open": open_sec,
                "close": close_sec,
                "effective": effective,
                "leave": leave,
                "slack": slack,
            })

        def _reference_result(c: dict, reason: str | None) -> dict:
            return {
                "status": "open_reference",
                "reason": reason,
                "referenceOnly": True,
                "selectedSegmentIndex": c["idx"],
                "effectiveArriveSec": c["effective"],
                "leaveAtSec": c["leave"],
                "waitSec": c["effective"] - arrive_sec,
                "slackSec": c["slack"],
                "openTimeSec": c["open"],
                "closeTimeSec": c["close"],
            }

        if forced_segment_index is not None:
            forced = next((c for c in candidates if c["idx"] == forced_segment_index), None)
            if forced is None:
                return unknown_result("invalid_segment_override")
            if forced["slack"] >= 0:
                if is_reference:
                    return _reference_result(forced, None)
                return {
                    "status": "open", "reason": None,
                    "selectedSegmentIndex": forced["idx"],
                    "effectiveArriveSec": forced["effective"],
                    "leaveAtSec": forced["leave"],
                    "waitSec": forced["effective"] - arrive_sec,
                    "slackSec": forced["slack"],
                    "openTimeSec": forced["open"], "closeTimeSec": forced["close"],
                }
            if is_reference:
                return _reference_result(forced, "reference_close_risk")
            return {
                "status": "open_violation", "reason": "OPEN_HOURS_VIOLATION",
                "selectedSegmentIndex": forced["idx"],
                "effectiveArriveSec": forced["effective"],
                "leaveAtSec": forced["leave"],
                "waitSec": forced["effective"] - arrive_sec,
                "slackSec": forced["slack"],
                "openTimeSec": forced["open"], "closeTimeSec": forced["close"],
            }

        feasible = [c for c in candidates if c["slack"] >= 0]
        if feasible:
            chosen = min(feasible, key=lambda c: (c["effective"], c["close"], c["idx"]))
            if is_reference:
                return _reference_result(chosen, None)
            return {
                "status": "open",
                "reason": None,
                "selectedSegmentIndex": chosen["idx"],
                "effectiveArriveSec": chosen["effective"],
                "leaveAtSec": chosen["leave"],
                "waitSec": chosen["effective"] - arrive_sec,
                "slackSec": chosen["slack"],
                "openTimeSec": chosen["open"],
                "closeTimeSec": chosen["close"],
            }

        # 无可行段：参考值只提示关门风险，不产出确定性违规。
        chosen = max(candidates, key=lambda c: (c["slack"], -c["idx"]))
        if is_reference:
            return _reference_result(chosen, "reference_close_risk")
        return {
            "status": "open_violation",
            "reason": "OPEN_HOURS_VIOLATION",
            "selectedSegmentIndex": chosen["idx"],
            "effectiveArriveSec": chosen["effective"],
            "leaveAtSec": chosen["leave"],
            "waitSec": chosen["effective"] - arrive_sec,
            "slackSec": chosen["slack"],
            "openTimeSec": chosen["open"],
            "closeTimeSec": chosen["close"],
        }

    if kind == "all_day":
        return _all_day(arrive_sec, stay_min, None)

    if kind == "closed_day":
        if window.get("weekCoverageComplete") is False:
            return unknown_result("incomplete_coverage")
        # 若 segments 明确覆盖其他星期且今天不在内，也属于完整闭馆。
        return {
            "status": "closed_day",
            "reason": "CLOSED_DAY",
            "selectedSegmentIndex": None,
            "effectiveArriveSec": None,
            "leaveAtSec": None,
            "waitSec": 0,
            "slackSec": None,
            "openTimeSec": None,
            "closeTimeSec": None,
        }

    return unknown_result("unrecognized_hours")


def _all_day(arrive_sec: int, stay_min: int, idx: int | None) -> dict:
    leave = arrive_sec + stay_min * 60
    return {
        "status": "open",
        "reason": None,
        "selectedSegmentIndex": idx,
        "effectiveArriveSec": arrive_sec,
        "leaveAtSec": leave,
        "waitSec": 0,
        "slackSec": None,
        "openTimeSec": None,
        "closeTimeSec": None,
    }


def apply_force_open_today(window: dict | None, patch: dict, date_str: str) -> dict:
    if patch.get("date") != date_str:
        raise ValueError("force_open_today date mismatch")
    original = copy.deepcopy(window) if window else None
    return {
        "kind": "all_day",
        "segments": [],
        "weekCoverageComplete": True,
        "rawText": (window or {}).get("rawText"),
        "source": (window or {}).get("source"),
        "confidence": "user",
        "declaredByUser": True,
        "overrideKind": "force_open_today",
        "originalConflict": {
            "code": "CLOSED_DAY",
            "window": original,
        },
    }


def apply_supply_hours(window: dict | None, patch: dict, date_str: str) -> dict:
    if patch.get("date") != date_str:
        raise ValueError("supply_hours date mismatch")
    segments = patch.get("segments", [])
    if len(segments) != 1 or not _valid_segment({**segments[0], "weekdays": []}):
        raise ValueError("INVALID_HOURS_INPUT")
    weekday = iso_weekday(date_str)
    seg = {
        "openTime": segments[0]["openTime"],
        "closeTime": segments[0]["closeTime"],
        "weekdays": [weekday],
    }
    original_state = patch.get("originalState") or "unknown"
    return {
        "kind": "open_window",
        "segments": [seg],
        "weekCoverageComplete": False,
        "rawText": (window or {}).get("rawText"),
        "source": (window or {}).get("source"),
        "confidence": "user",
        "declaredByUser": True,
        "overrideKind": "supply_hours",
        "originalConflict": {
            "originalState": original_state,
            "window": copy.deepcopy(window) if window else None,
        },
    }


_REFERENCE_RANGE_RE = re.compile(
    r"(\d{1,2}:\d{2})\s*[-~～–—]\s*(\d{1,2}:\d{2})"
)
_WEEKDAY_TEXT_RE = re.compile(r"周|星期|礼拜")
_MULTI_SCHEDULE_RE = re.compile(r"[;；]")


def parse_reference_hours(raw_text: Any, *, source: str = "amap_biz_ext") -> dict | None:
    """把第三方简单每日营业时间解析为“仅参考”窗口；无法确认覆盖时不参与硬判定。"""
    text = " ".join(str(raw_text or "").split())
    if not text:
        return None

    base = {
        "source": source,
        "rawText": text,
        "confidence": "medium",
        "weekCoverageComplete": False,
        "referenceOnly": True,
    }
    matches = list(_REFERENCE_RANGE_RE.finditer(text))
    if (
        _WEEKDAY_TEXT_RE.search(text)
        or _MULTI_SCHEDULE_RE.search(text)
        or len(matches) != 1
    ):
        return {**base, "kind": "unknown", "unknownReason": "schedule_needs_confirmation"}

    open_time, close_time = matches[0].groups()
    segment = {"openTime": open_time, "closeTime": close_time, "weekdays": []}
    if not _valid_segment(segment):
        return {**base, "kind": "unknown", "unknownReason": "invalid_or_cross_midnight"}

    return {**base, "kind": "open_window", "segments": [segment]}
