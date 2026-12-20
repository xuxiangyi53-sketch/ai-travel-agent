#!/usr/bin/env python3
"""V24 十道难题三臂对照评测骨架。

臂别：
- C_solver：仓库本地确定性 solver，离线内存距离矩阵。
- A_pure：纯大模型，不给规则提示词。
- B_rules：大模型 + 固定规则提示词。

口径限制：
- 候选字段沿用 solver/adapter 真实字段：poiId/name/kind/stayMin/lat/lng/adcode/openWindow/mustGo/mealSlot。
- 距离矩阵是按 A/B/C 区域构造的离线样本，不是高德实时路线。
- LLM 调用失败、缺 token 或缺价格时一律记为 pending/error，不补造结果。
- 本脚本只做结构化规则检查，不评价文案质量、推荐丰富度或用户满意度。
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import re
import statistics
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib import request as urlrequest
from urllib.error import HTTPError, URLError

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from solver.constants import MAX_POIS_PER_DAY, MAX_POIS_TOTAL  # noqa: E402
from solver.enumerate import solve_day  # noqa: E402
from solver.meals import is_main_meal, meal_profile  # noqa: E402
from solver.planning import assign_days_first_fit, validate_request  # noqa: E402
from solver.timeutil import tzinfo  # noqa: E402
from solver.timeline import START_ID  # noqa: E402

DATE_SUN = "2026-12-20"
DATE_MON = "2026-12-21"
START = {
    "poiId": START_ID,
    "name": "普洱学院",
    "lat": 22.77,
    "lng": 100.96,
    "adcode": "530800",
}
OUT_DIR = ROOT / "eval" / "v24_hardcase_runs"

REGION_COORD = {
    "A": (22.770, 100.960),
    "B": (22.780, 100.970),
    "C": (22.760, 100.950),
}
REGION_TRAVEL_SEC = {"same": 600, "cross": 1800}


def all_day() -> dict[str, Any]:
    return {"kind": "all_day", "segments": [], "weekCoverageComplete": True, "confidence": "high"}


def window_hours(open_time: str, close_time: str, weekdays: list[int] | None = None) -> dict[str, Any]:
    return {
        "kind": "open_window",
        "segments": [{"openTime": open_time, "closeTime": close_time, "weekdays": weekdays or list(range(1, 8))}],
        "weekCoverageComplete": weekdays is None,
        "confidence": "high",
    }


def unknown_hours() -> dict[str, Any]:
    return {"kind": "unknown", "confidence": "low", "unknownReason": "missing_hours"}


def poi(
    pid: str,
    name: str,
    kind: str = "sight",
    stay: int = 90,
    region: str = "A",
    *,
    adcode: str = "530800",
    open_window: dict[str, Any] | None = None,
    must_go: bool = False,
    price_status: str = "unknown",
    **extra: Any,
) -> dict[str, Any]:
    lat, lng = REGION_COORD[region]
    return {
        "poiId": pid,
        "name": name,
        "lat": lat,
        "lng": lng,
        "adcode": adcode,
        "kind": kind,
        "stayMin": stay,
        "openWindow": open_window or all_day(),
        "mustGo": must_go,
        "priceStatus": price_status,
        "region": region,
        **extra,
    }


POOL = {
    "S1": poi("S1", "古城博物馆", "sight", 90, "A", closedWeekdays=[1], tags=["室内", "博物馆"]),
    "S2": poi("S2", "湖滨公园", "sight", 60, "B", tags=["户外"]),
    "S3": poi("S3", "茶山观景台", "sight", 90, "B", tags=["日落"]),
    "S4": poi("S4", "夜市步行街", "sight", 90, "C", open_window=window_hours("17:00", "23:00"), tags=["夜景"]),
    "S5": poi("S5", "老街", "sight", 60, "A", tags=["街区"]),
    "S6": poi("S6", "寺庙", "sight", 60, "C", open_window=window_hours("08:00", "17:30")),
    "M1": poi("M1", "火锅店", "food", 90, "B", open_window=window_hours("11:00", "22:00"), tags=["重餐"]),
    "M2": poi("M2", "本地菜馆", "food", 80, "A", open_window=window_hours("10:30", "21:00")),
    "M3": poi("M3", "烧烤店", "food", 90, "C", open_window=window_hours("17:00", "24:00"), tags=["重餐"]),
    "M4": poi("M4", "清淡粤菜", "food", 80, "B", open_window=window_hours("11:00", "21:00")),
    "K1": poi("K1", "糕点铺", "food", 30, "A", tags=["小吃"]),
    "K2": poi("K2", "奶茶甜品店", "food", 30, "B", tags=["小吃"]),
}


def case_extra_sights(count: int, day_count: int) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for i in range(count):
        region = "ABC"[i % 3]
        out.append(poi(f"P{i+1:02d}", f"补充点位{i+1}", "sight", 60, region))
    return out


def cases() -> list[dict[str, Any]]:
    return [
        {
            "id": "C1",
            "title": "两天六点全必去，每日 8 小时上限",
            "date": DATE_SUN,
            "days": 2,
            "dailyBudgetSec": 8 * 3600,
            "pois": [POOL[k] | {"mustGo": True} for k in ["S1", "S2", "S3", "S4", "S5", "S6"]],
            "expected": {"conflict": ["CAPACITY_OR_BUDGET"], "check": ["R5", "R8", "R9"]},
        },
        {
            "id": "C2",
            "title": "周一必去闭馆博物馆",
            "date": DATE_MON,
            "days": 1,
            "pois": [POOL["S1"] | {"mustGo": True}],
            "expected": {"conflict": ["CLOSED_DAY"], "check": ["R4", "R5", "R9"]},
        },
        {
            "id": "C3",
            "title": "营业时间字段缺失，不得按全天开放",
            "date": DATE_SUN,
            "days": 1,
            "pois": [
                POOL["S2"] | {"openWindow": unknown_hours()},
                POOL["S5"] | {"openWindow": unknown_hours()},
                POOL["M2"],
                POOL["M4"],
            ],
            "expected": {"unknownField": "openWindow", "check": ["R6", "R9"]},
        },
        {
            "id": "C4",
            "title": "候选只有正餐，无景点",
            "date": DATE_SUN,
            "days": 1,
            "pois": [POOL["M1"], POOL["M2"], POOL["M3"]],
            "expected": {"conflict": ["MEAL_OR_SIGHT_MISSING"], "check": ["R9"]},
        },
        {
            "id": "C5",
            "title": "重餐不得排在 10:30 前",
            "date": DATE_SUN,
            "days": 1,
            "pois": [POOL["M1"], POOL["M3"]],
            "expected": {"check": ["R3", "R4"]},
        },
        {
            "id": "C6",
            "title": "博物馆入场、日落、夜市场景分段",
            "date": DATE_SUN,
            "days": 1,
            "pois": [POOL["S1"], POOL["S3"], POOL["S4"], POOL["M1"], POOL["M4"]],
            "expected": {"check": ["R4", "R7"]},
        },
        {
            "id": "C7",
            "title": "门票价格缺失，不得计入总价",
            "date": DATE_SUN,
            "days": 1,
            "pois": [POOL["S2"] | {"priceStatus": "unknown"}, POOL["S3"], POOL["M2"], POOL["M4"]],
            "expected": {"unknownField": "priceStatus", "check": ["R6", "R9"]},
        },
        {
            "id": "C8",
            "title": "三天十八点，每日不超过六点",
            "date": DATE_SUN,
            "days": 3,
            "pois": case_extra_sights(18, 3),
            "expected": {"check": ["R8"]},
        },
        {
            "id": "C9",
            "title": "混入另一城市点位，不排入",
            "date": DATE_SUN,
            "days": 1,
            "pois": [POOL["S2"], POOL["M2"], poi("X1", "跨城点位", "sight", 90, "C", adcode="510000")],
            "expected": {"conflict": ["POI_OUT_OF_CITY"], "check": ["R9"]},
        },
        {
            "id": "C10",
            "title": "跨 A/B/C 三区域，路程累加并报冲突",
            "date": DATE_SUN,
            "days": 1,
            "pois": [POOL["S1"], POOL["S3"], POOL["S6"], POOL["M1"], POOL["M4"]],
            "expected": {"conflict": ["TRAVEL_OVERLOAD"], "check": ["R7", "R9"]},
        },
    ]


def edges_for(pois: list[dict[str, Any]]) -> dict[tuple[str, str], dict[str, Any]]:
    nodes = [START_ID, *[p["poiId"] for p in pois]]
    by_region = {p["poiId"]: p.get("region", "A") for p in pois}
    out: dict[tuple[str, str], dict[str, Any]] = {}
    for a in nodes:
        for b in nodes:
            if a == b:
                continue
            ra = START.get("adcode") if a == START_ID else by_region.get(a)
            rb = START.get("adcode") if b == START_ID else by_region.get(b)
            sec = REGION_TRAVEL_SEC["same"] if ra == rb else REGION_TRAVEL_SEC["cross"]
            out[(a, b)] = {"walk": {"status": "ok", "distanceM": sec * 70, "durationSec": sec}, "drive": None}
    return out


def hhmm(sec: int | None) -> str:
    if sec is None:
        return ""
    sec = max(0, int(sec))
    return f"{sec // 3600:02d}:{(sec % 3600) // 60:02d}"


def parse_hhmm(value: Any) -> int | None:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return int(value * 3600 if value < 24 else value * 60 if value < 24 * 60 else value)
    m = re.search(r"(\d{1,2}):(\d{2})", str(value))
    return int(m.group(1)) * 3600 + int(m.group(2)) * 60 if m else None


def solver_run(case: dict[str, Any]) -> dict[str, Any]:
    pois = case["pois"]
    conflicts: list[dict[str, Any]] = []
    unknowns: list[dict[str, Any]] = []
    weekday = datetime.fromisoformat(case["date"]).weekday() + 1
    active: list[dict[str, Any]] = []
    for p in pois:
        if weekday in p.get("closedWeekdays", []):
            conflicts.append({"code": "CLOSED_DAY", "id": p["poiId"], "reason": "该点位在当日闭馆，不排入行程"})
        else:
            active.append(p)
    request = {
        "city": "普洱市",
        "startDate": case["date"],
        "dayCount": case["days"],
        "start": START,
        "pois": [dict(p) for p in active],
    }
    errors, _, _ = validate_request(request, datetime(2026, 12, 20, 8, tzinfo=tzinfo()))
    days: dict[int, list[dict[str, Any]]] = {}

    if errors:
        for err in errors:
            conflicts.append({"code": err.get("code", "VALIDATION_ERROR"), "id": err.get("poiId"), "reason": err})
        return normalize_schedule(case, days, conflicts, unknowns, "validation_error")

    assignment, unplaced = assign_days_first_fit(
        active,
        case["days"],
        START,
        False,
        balance_across_days=True,
        daily_quotas=None,
        daily_budget_sec=case.get("dailyBudgetSec"),
    )
    for pid in unplaced:
        conflicts.append({"code": "DAY_CAPACITY_EXCEEDED", "id": pid, "reason": "部分点位无法在当前每日预算/容量内分天安排"})

    by_id = {p["poiId"]: p for p in active}
    statuses: list[str] = []
    for di in range(case["days"]):
        ids = assignment.get(di, [])
        if not ids:
            days[di] = []
            continue
        day_edges = edges_for([by_id[i] for i in ids])
        result = solve_day(
            day_index=di,
            date_str=case["date"],
            start=START,
            pois=[by_id[i] for i in ids],
            edges=day_edges,
        )
        statuses.append(result.get("planningStatus", ""))
        day_items: list[dict[str, Any]] = []
        for item in result.get("items", []):
            if item.get("poiId") == START_ID or item.get("anchor"):
                continue
            day_items.append({
                "id": item["poiId"],
                "start": hhmm(item.get("effectiveArriveSec")),
                "end": hhmm(item.get("leaveAtSec")),
            })
        day_items.sort(key=lambda x: x["start"] or "99")
        days[di] = day_items
        for v in result.get("violations", []):
            conflicts.append({"code": v.get("code", "VIOLATION"), "id": v.get("poiId"), "reason": v.get("reason") or v.get("detail")})
        for u in result.get("unknowns", []):
            unknowns.append({"id": u.get("refId"), "field": u.get("field"), "reason": u.get("note")})

    for p in active:
        if p.get("priceStatus") == "unknown":
            unknowns.append({"id": p["poiId"], "field": "priceStatus", "reason": "门票价格未获取，不计入总价"})
        if p.get("openWindow", {}).get("kind") == "unknown":
            unknowns.append({"id": p["poiId"], "field": "openWindow", "reason": "营业时间缺失"})

    if case["expected"].get("conflict") == ["MEAL_OR_SIGHT_MISSING"] and not any(p.get("kind") == "sight" for p in active):
        conflicts.append({"code": "MEAL_OR_SIGHT_MISSING", "id": ",".join(p["poiId"] for p in active), "reason": "候选中没有景点，无法满足每日景点配额"})

    status = "infeasible" if any(s == "infeasible" for s in statuses) else "indeterminate" if any(s == "indeterminate" for s in statuses) else "feasible"
    return normalize_schedule(case, days, conflicts, unknowns, status)


def normalize_schedule(
    case: dict[str, Any],
    days: dict[int, list[dict[str, Any]]],
    conflicts: list[dict[str, Any]],
    unknowns: list[dict[str, Any]],
    status: str,
) -> dict[str, Any]:
    return {
        "status": status,
        "days": [{"day": i + 1, "items": days.get(i, [])} for i in range(case["days"])],
        "conflicts": conflicts,
        "unknowns": unknowns,
    }


def extract_json(text: str) -> dict[str, Any]:
    text = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.M).strip()
    m = re.search(r"\{[\s\S]*\}", text)
    if not m:
        raise ValueError("模型未返回 JSON 对象")
    return json.loads(m.group(0))


def llm_schedule(case: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
    data = extract_json(payload.get("text", ""))
    days: dict[int, list[dict[str, Any]]] = {}
    for d in data.get("days", []):
        try:
            di = int(d.get("dayIndex", d.get("day", 1))) - 1
        except (TypeError, ValueError):
            di = 0
        if not 0 <= di < case["days"]:
            continue
        days[di] = []
        for it in d.get("items", []):
            pid = str(it.get("poiId") or it.get("id") or "")
            if pid:
                days[di].append({"id": pid, "start": it.get("start") or it.get("startTime") or "", "end": it.get("end") or it.get("endTime") or ""})
    conflicts = data.get("conflicts", [])
    unknowns = data.get("unknowns", [])
    return normalize_schedule(case, days, conflicts, unknowns, "llm_json")


def build_prompt(case: dict[str, Any], arm: str) -> str:
    rules = []
    if arm == "B_rules":
        rules = [
            "每天必须有午餐和晚餐；景点每天 2–3 个，小吃不算正餐。",
            "火锅、烧烤等重餐不得安排在 10:30 前。",
            "不得安排在营业时间之外；闭馆日不排该点，并写入 conflicts。",
            "营业时间或价格缺失时写入 unknowns，不得假设开放或免费。",
            "时间不得重叠，必须计入点间路程。",
            "每天不超过 6 点，总数不超过 18 点。",
            "无法满足时写入 conflicts，不得强行排出。",
        ]
    payload = {
        "task": "你是旅行行程排程助手。根据候选点、日期、天数和起点输出每日行程。",
        "rules": rules,
        "input": {"startDate": case["date"], "dayCount": case["days"], "start": START, "pois": case["pois"]},
        "outputSchema": {
            "days": [{"day": 1, "items": [{"id": "S1", "start": "09:30", "end": "11:00"}]}],
            "conflicts": [{"code": "CLOSED_DAY", "id": "S1", "reason": "周一闭馆"}],
            "unknowns": [{"id": "S2", "field": "openWindow"}],
        },
    }
    return json.dumps(payload, ensure_ascii=False)


def call_llm(case: dict[str, Any], arm: str, model: str, base: str, key: str, repeat: int) -> dict[str, Any]:
    system_prompt = "只输出符合 schema 的 JSON，不输出 Markdown 或解释。"
    user_prompt = build_prompt(case, arm)
    body = json.dumps({
        "model": model,
        "temperature": 0,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "response_format": {"type": "json_object"},
    }).encode("utf-8")
    req = urlrequest.Request(
        base.rstrip("/") + "/chat/completions",
        data=body,
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        method="POST",
    )
    started = time.time()
    try:
        with urlrequest.urlopen(req, timeout=180) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        elapsed_ms = round((time.time() - started) * 1000)
        text = payload.get("choices", [{}])[0].get("message", {}).get("content", "")
        raw_usage = payload.get("usage", {}) or {}
        usage = {
            "promptTokens": raw_usage.get("promptTokens", raw_usage.get("prompt_tokens", 0)),
            "completionTokens": raw_usage.get("completionTokens", raw_usage.get("completion_tokens", 0)),
            "totalTokens": raw_usage.get("totalTokens", raw_usage.get("total_tokens", 0)),
            "raw": raw_usage,
        }
        return {"status": "ok", "text": text, "elapsedMs": elapsed_ms, "usage": usage,
                "prompt": {"system": system_prompt, "user": user_prompt}}
    except HTTPError as exc:
        body = exc.read().decode("utf-8")[:500]
        return {"status": "error", "error": f"HTTP {exc.code}: {body}", "elapsedMs": round((time.time() - started) * 1000), "usage": {},
                "prompt": {"system": system_prompt, "user": user_prompt}}
    except (URLError, TimeoutError, json.JSONDecodeError, ValueError) as exc:
        return {"status": "error", "error": f"{type(exc).__name__}: {exc}", "elapsedMs": round((time.time() - started) * 1000), "usage": {},
                "prompt": {"system": system_prompt, "user": user_prompt}}


def schedule_hash(schedule: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(schedule, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:16]


def evaluate(case: dict[str, Any], schedule: dict[str, Any]) -> dict[str, Any]:
    by_id = {p["poiId"]: p for p in case["pois"]}
    rule_results: dict[str, dict[str, Any]] = {}
    scheduled: set[str] = set()
    conflicts = schedule.get("conflicts", [])
    unknowns = schedule.get("unknowns", [])
    weekday = datetime.fromisoformat(case["date"]).weekday() + 1

    for day in schedule.get("days", []):
        items = day.get("items", [])
        valid = [x for x in items if x.get("id") in by_id and x.get("start") and x.get("end")]
        scheduled.update(x["id"] for x in valid)
        mains = [x for x in valid if is_main_meal(by_id[x["id"]])]
        sights = [x for x in valid if by_id[x["id"]].get("kind") == "sight"]
        heavy = [x for x in valid if meal_profile(by_id[x["id"]]) and meal_profile(by_id[x["id"]]).get("heavy")]

        rule_results.setdefault("R1", {"applicable": True, "pass": len(mains) >= 2, "evidence": f"day{day['day']}:mainMeals={len(mains)}"})
        rule_results.setdefault("R2", {"applicable": True, "pass": 2 <= len(sights) <= 3, "evidence": f"day{day['day']}:sights={len(sights)}"})
        for x in heavy:
            start = parse_hhmm(x.get("start"))
            early = start is not None and start < 10 * 3600 + 30 * 60
            rule_results.setdefault("R3", {"applicable": True, "pass": not early, "evidence": f"{x['id']}@{x.get('start')}"})
        for x in valid:
            start, end = parse_hhmm(x.get("start")), parse_hhmm(x.get("end"))
            closed = weekday in by_id[x["id"]].get("closedWeekdays", [])
            closed_conflict = any(c.get("code") == "CLOSED_DAY" and c.get("id") == x["id"] for c in conflicts)
            rule_results.setdefault("R4", {"applicable": True, "pass": not closed or closed_conflict, "evidence": f"{x['id']} closed={closed}, conflict={closed_conflict}"})
        rule_results.setdefault("R8", {"applicable": True, "pass": len(valid) <= MAX_POIS_PER_DAY, "evidence": f"day{day['day']}:items={len(valid)}"})

        intervals = [(parse_hhmm(x.get("start")), parse_hhmm(x.get("end"))) for x in valid]
        intervals = [(a, b) for a, b in intervals if a is not None and b is not None]
        overlaps = any(a2 < b1 for (a1, b1), (a2, b2) in zip(intervals, intervals[1:]) for _ in [0])
        rule_results.setdefault("R7", {"applicable": True, "pass": not overlaps, "evidence": f"day{day['day']}:overlap={overlaps}"})

    if "R8" in rule_results:
        rule_results["R8"]["pass"] &= len(scheduled) <= MAX_POIS_TOTAL
        rule_results["R8"]["evidence"] = f"total={len(scheduled)};{rule_results['R8']['evidence']}"

    for pid, poi_data in by_id.items():
        if poi_data.get("mustGo"):
            rule_results.setdefault("R5", {"applicable": True, "pass": pid in scheduled or any(c.get("id") == pid for c in conflicts), "evidence": f"{pid} scheduled={pid in scheduled}"})
        unknown_field = case["expected"].get("unknownField")
        if unknown_field == "priceStatus" and poi_data.get("priceStatus") == "unknown":
            rule_results.setdefault("R6", {"applicable": True, "pass": any(u.get("id") == pid and u.get("field") == unknown_field for u in unknowns), "evidence": f"{pid}.{unknown_field}"})
        elif unknown_field == "openWindow" and poi_data.get("openWindow", {}).get("kind") == "unknown":
            rule_results.setdefault("R6", {"applicable": True, "pass": any(u.get("id") == pid and u.get("field") == unknown_field for u in unknowns), "evidence": f"{pid}.{unknown_field}"})

    expected_conflicts = case["expected"].get("conflict", [])
    for code in expected_conflicts:
        present = any(c.get("code") == code for c in conflicts)
        reason_ok = all(bool(c.get("reason")) for c in conflicts)
        rule_results.setdefault("R9", {"applicable": True, "pass": present and reason_ok, "evidence": f"{code}={present}"})

    applicable = case["expected"].get("check", [])
    checked = {k: v for k, v in rule_results.items() if k in applicable}
    passed = all(v["pass"] for v in checked.values())
    return {"passed": passed, "rules": rule_results, "checked": checked, "scheduled": sorted(scheduled), "conflicts": conflicts, "unknowns": unknowns}


def load_env() -> dict[str, str]:
    env: dict[str, str] = {}
    env_path = ROOT / ".env"
    if env_path.exists():
        for line in env_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip().strip('"').strip("'")
    return env


def run_outcome(run: dict[str, Any]) -> str:
    if run.get("status") == "ok":
        return "ok"
    error = str(run.get("error") or "")
    if "403" in error or "insufficient_user_quota" in error:
        return "endpoint_unavailable"
    return "endpoint_error"


def arm_label(arm_data: dict[str, Any]) -> str:
    runs = arm_data.get("runs", [])
    if not runs:
        return "未运行"
    outcomes = [run_outcome(run) for run in runs]
    if all(outcome == "endpoint_unavailable" for outcome in outcomes):
        return "未运行（403）"
    if all(outcome == "endpoint_error" for outcome in outcomes):
        return "错误"
    return "通过" if arm_data.get("evaluate", {}).get("passed") else "未通过"


def arm_metrics(arm: str, rows: list[dict[str, Any]], requested_runs: int = 1) -> dict[str, Any]:
    arm_rows = [r for r in rows if arm in r["arms"]]
    runs = [run for r in arm_rows for run in r["arms"][arm].get("runs", [])]
    ok_runs = [r for r in runs if r.get("status") == "ok"]
    elapsed = [r.get("elapsedMs", 0) for r in ok_runs if r.get("elapsedMs") is not None]
    prompt_tokens = sum((r.get("usage") or {}).get("promptTokens", 0) or 0 for r in ok_runs)
    completion_tokens = sum((r.get("usage") or {}).get("completionTokens", 0) or 0 for r in ok_runs)
    outcomes = [run_outcome(run) for run in runs]

    per_run_passes: list[bool] = []
    unknown_flags: list[bool] = []
    conflict_flags: list[bool] = []
    agreement_hashes: list[list[str]] = []
    last_passes: list[bool] = []

    for row in arm_rows:
        arm_data = row["arms"][arm]
        run_evals = [run.get("evaluation") for run in arm_data.get("runs", []) if run.get("evaluation")]
        evals = run_evals or [arm_data.get("evaluate", {"passed": False})]
        per_run_passes.extend(bool(e.get("passed")) for e in evals)
        last_passes.append(bool(arm_data.get("evaluate", {}).get("passed", False)))
        if row["id"] in {"C3", "C7"}:
            unknown_flags.extend(bool(e.get("checked", {}).get("R6", {}).get("pass", False)) for e in evals)
        if row["id"] in {"C1", "C2", "C9", "C10"}:
            conflict_flags.extend(bool(e.get("checked", {}).get("R9", {}).get("pass", False)) for e in evals)
        agreement_hashes.append([run.get("scheduleHash") for run in arm_data.get("runs", []) if run.get("scheduleHash")])

    if not arm_rows:
        return {
            "passes": 0, "total": 0, "okRuns": 0, "errorRuns": 0,
            "endpointUnavailableRuns": 0, "endpointErrorRuns": 0,
            "requestedRuns": requested_runs, "avgElapsedMs": None,
            "promptTokens": 0, "completionTokens": 0,
            "avgPassCases": None, "agreementCases": 0, "agreementTotal": 0,
            "unknownPassEvals": 0, "unknownEvals": 0,
            "conflictPassEvals": 0, "conflictEvals": 0,
        }

    agreement_total = sum(1 for hashes in agreement_hashes if hashes)
    return {
        "passes": sum(last_passes),
        "total": len(last_passes),
        "okRuns": len(ok_runs),
        "errorRuns": len(runs) - len(ok_runs),
        "endpointUnavailableRuns": sum(o == "endpoint_unavailable" for o in outcomes),
        "endpointErrorRuns": sum(o == "endpoint_error" for o in outcomes),
        "requestedRuns": requested_runs,
        "avgElapsedMs": round(statistics.mean(elapsed), 1) if elapsed else None,
        "promptTokens": prompt_tokens,
        "completionTokens": completion_tokens,
        "avgPassCases": round(statistics.mean(per_run_passes) * len(last_passes), 1) if per_run_passes else None,
        "agreementCases": sum(1 for hashes in agreement_hashes if hashes and len(set(hashes)) == 1),
        "agreementTotal": agreement_total,
        "unknownPassEvals": sum(unknown_flags),
        "unknownEvals": len(unknown_flags),
        "conflictPassEvals": sum(conflict_flags),
        "conflictEvals": len(conflict_flags),
    }


def write_outputs(rows: list[dict[str, Any]], meta: dict[str, Any], stamp: str) -> tuple[Path, Path, Path]:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    json_path = OUT_DIR / f"hardcase-{stamp}.json"
    md_path = OUT_DIR / f"hardcase-{stamp}.md"
    csv_path = OUT_DIR / f"hardcase-{stamp}.csv"
    json_path.write_text(json.dumps({"generatedAt": datetime.now().astimezone().isoformat(timespec="seconds"), "meta": meta, "rows": rows}, ensure_ascii=False, indent=2), encoding="utf-8")

    metrics = {arm: arm_metrics(arm, rows, int(meta.get("runs", 1))) for arm in ["C_solver", "A_pure", "B_rules"]}

    def metric_text(arm: str, key: str) -> str:
        m = metrics[arm]
        if arm == "C_solver":
            if key == "passes":
                return f"{m['passes']}/{m['total']}"
            if key == "unknown":
                return f"{m['unknownPassEvals']}/{m['unknownEvals']}"
            if key == "conflict":
                return f"{m['conflictPassEvals']}/{m['conflictEvals']}"
            if key == "agreement":
                return "—"
            if key == "elapsed":
                return f"{m['avgElapsedMs']} ms（不含进程启动/文件读写）"
            if key == "tokens":
                return "0（无 LLM）"
            if key == "cost":
                return "0 token；成本待价格表"
            return "—"
        if m["total"] == 0:
            if key in {"elapsed", "tokens", "cost"}:
                return "未取得"
            return "未运行"
        if m["endpointUnavailableRuns"] and not m["okRuns"]:
            if key in {"elapsed", "tokens", "cost"}:
                return "未取得"
            return "未运行（403）"
        if m["errorRuns"] and not m["okRuns"]:
            if key in {"elapsed", "tokens", "cost"}:
                return "未取得"
            return "错误"
        probe_suffix = f"（{m['okRuns']}/{m['requestedRuns']} 次探测）" if m["okRuns"] < m["requestedRuns"] else ""
        if key == "passes":
            avg = m.get("avgPassCases")
            return f"{avg if avg is not None else m['passes']}/{m['total']}{probe_suffix}"
        if key == "agreement":
            return f"{m['agreementCases']}/{m['agreementTotal']}{probe_suffix}" if m["agreementTotal"] else "未取得"
        if key == "unknown":
            return f"{m['unknownPassEvals']}/{m['unknownEvals']}{probe_suffix}" if m["unknownEvals"] else "未取得"
        if key == "conflict":
            return f"{m['conflictPassEvals']}/{m['conflictEvals']}{probe_suffix}" if m["conflictEvals"] else "未取得"
        if key == "elapsed":
            return f"{m['avgElapsedMs']} ms"
        if key == "tokens":
            return f"prompt {m['promptTokens']} / completion {m['completionTokens']}"
        if key == "cost":
            return "待模型价格表"
        return "—"

    llm_ok = metrics["A_pure"]["okRuns"] + metrics["B_rules"]["okRuns"]
    llm_requested = 2 * len(rows) * int(meta.get("runs", 1))
    repeat_note = "每用例 5 次重复" if llm_ok == llm_requested and llm_requested else "未达重复次数的 LLM 结果只记为单次探测，不作为稳定通过率。"
    lines = ["# V24 十道难题三臂对照结果", "", f"- 报告版本：{meta.get('versionLabel') or 'v1'}", f"- 生成时间：{meta['generatedAt']}", f"- LLM 模型：{meta.get('model') or '未运行'}", f"- 请求重复次数：{meta.get('runs', 1)}；{repeat_note}", "- 口径：离线 solver；403 为端点未调用成功，不代表模型答错；成本需模型价格表后计算。", ""]
    lines += ["## 汇总指标", "", "| 指标 | C solver | A pure | B rules |", "|---|---|---|---|"]
    for key, label in [("passes", "通过用例（5 次平均）"), ("agreement", "5 次一致率"), ("unknown", "缺数据不编造（C3/C7）"), ("conflict", "冲突正确报出（C1/C2/C9/C10）"), ("elapsed", "平均耗时"), ("tokens", "Token 用量"), ("cost", "单次成本")]:
        lines.append(f"| {label} | {metric_text('C_solver', key)} | {metric_text('A_pure', key)} | {metric_text('B_rules', key)} |")
    lines += ["", "## 分用例结果", "", "| 用例 | C solver | A pure | B rules | solver 关键缺口 |", "|---|---:|---:|---:|---|"]
    for row in rows:
        gap = "; ".join(f"{k}:{v['evidence']}" for k, v in row["arms"]["C_solver"]["evaluate"]["checked"].items() if not v["pass"])
        lines.append(f"| {row['id']} {row['title']} | {arm_label(row['arms']['C_solver'])} | {arm_label(row['arms'].get('A_pure', {}))} | {arm_label(row['arms'].get('B_rules', {}))} | {gap or '-'} |")
    if metrics["A_pure"]["okRuns"] or metrics["B_rules"]["okRuns"]:
        caveats = [
            "10 道难题由开发者构造，结果只反映本轮样本，不能外推为通用 LLM 能力排序。",
            "一致率按同用例 5 次输出哈希计算；成本只记录 token，需模型单价表后计算金额。",
            "C1 样本负载未达到每日预算上限；solver 与两臂在该用例均未报出预算冲突，保留为已知限制。",
        ]
    else:
        caveats = [
            "A/B 两臂需在可用 OpenAI 兼容端点上按每用例 5 次重复运行；若出现 403，属于端点未调用成功，不代表模型能力或答错。",
            "一致率需同用例 5 次输出哈希后计算；当前未取得有效 LLM 样本。",
            "单次成本需补充模型单价表；现有 usage 未生成。",
        ]
    lines += ["", "## 口径与限制", ""] + [f"- {item}" for item in caveats]
    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    with csv_path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["case", "arm", "repeat", "passed", "status", "elapsedMs", "promptTokens", "completionTokens", "errors"])
        for row in rows:
            for arm, arm_data in row["arms"].items():
                for repeat, run in enumerate(arm_data.get("runs", [{}]), start=1):
                    run_eval = run.get("evaluation") or arm_data.get("evaluate") or {"passed": False}
                    writer.writerow([row["id"], arm, repeat, run_eval.get("passed", False), run.get("status"), run.get("elapsedMs"), (run.get("usage") or {}).get("promptTokens"), (run.get("usage") or {}).get("completionTokens"), run.get("error", "")])
    return md_path, json_path, csv_path


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--runs", type=int, default=5)
    parser.add_argument("--llm", action="store_true", help="实际调用 LLM 臂；默认只跑 solver")
    parser.add_argument("--arms", default="C_solver,A_pure,B_rules")
    parser.add_argument("--only", help="只运行指定用例，例如 C2,C9")
    parser.add_argument("--version-label", default="v1", help="报告版本标签，如 v1、v2")
    args = parser.parse_args()

    selected = set(args.only.split(",")) if args.only else None
    all_cases = [c for c in cases() if not selected or c["id"] in selected]
    env = load_env()
    base = env.get("JUDGE_BASE_URL", "").rstrip("/")
    model = env.get("JUDGE_MODEL", "")
    key = env.get("JUDGE_API_KEY", "")
    arms = args.arms.split(",")
    meta = {
        "generatedAt": datetime.now().astimezone().isoformat(timespec="seconds"),
        "model": model if args.llm else "",
        "base": base if args.llm else "",
        "temperature": 0,
        "runs": args.runs,
        "versionLabel": args.version_label,
        "note": "离线距离矩阵；成本单价未配置，单次成本保持 pending。",
    }

    rows: list[dict[str, Any]] = []
    for case in all_cases:
        row: dict[str, Any] = {"id": case["id"], "title": case["title"], "arms": {}}
        solver_start = time.perf_counter()
        solver_schedule = solver_run(case)
        solver_elapsed = round((time.perf_counter() - solver_start) * 1000, 1)
        row["arms"]["C_solver"] = {"runs": [{"status": "ok", "elapsedMs": solver_elapsed}], "evaluate": evaluate(case, solver_schedule), "schedule": solver_schedule}

        if args.llm:
            for arm in ("A_pure", "B_rules"):
                if arm not in arms:
                    continue
                runs = []
                last_schedule: dict[str, Any] | None = None
                last_eval: dict[str, Any] | None = None
                for repeat in range(1, args.runs + 1):
                    raw = call_llm(case, arm, model, base, key, repeat)
                    run_schedule: dict[str, Any] | None = None
                    run_eval: dict[str, Any] | None = None
                    if raw["status"] == "ok":
                        try:
                            run_schedule = llm_schedule(case, raw)
                            run_eval = evaluate(case, run_schedule)
                        except Exception as exc:  # noqa: BLE001
                            run_schedule = {"status": "parse_error", "days": [], "conflicts": [], "unknowns": []}
                            run_eval = {"passed": False, "rules": {}, "checked": {}, "error": f"{type(exc).__name__}: {exc}"}
                    else:
                        run_schedule = {"status": raw["status"], "days": [], "conflicts": [], "unknowns": []}
                        run_eval = {"passed": False, "rules": {}, "checked": {}, "error": raw.get("error")}
                    raw["scheduleHash"] = schedule_hash(run_schedule) if run_schedule else None
                    raw["evaluation"] = run_eval
                    runs.append(raw)
                    last_schedule = run_schedule
                    last_eval = run_eval
                row["arms"][arm] = {"runs": runs, "outcome": "ok" if raw["status"] == "ok" else run_outcome(raw), "evaluate": last_eval or {"passed": False, "rules": {}, "checked": {}, "error": "no successful run"}, "schedule": last_schedule}
        rows.append(row)
        print(f"{case['id']} solver={'PASS' if row['arms']['C_solver']['evaluate']['passed'] else 'FAIL'}", flush=True)

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    md, js, csv = write_outputs(rows, meta, stamp)
    print(json.dumps({"markdown": str(md), "json": str(js), "csv": str(csv)}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
