#!/usr/bin/env python3
"""离线 solver 性能与冲突样例基准。

只使用固定 POI、内存距离矩阵和确定性营业时间，不请求高德、12306、Dify 或大模型。
因此结果反映本机 CPU 上的 solver 排程耗时，不包含外部 API 延迟。
"""
from __future__ import annotations

import argparse
import json
import platform
import statistics
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from solver.constants import MAX_POIS_TOTAL  # noqa: E402
from solver.enumerate import solve_day  # noqa: E402
from solver.meals import meal_sequence_penalty  # noqa: E402
from solver.planning import assign_days_first_fit, validate_request  # noqa: E402
from solver.timeutil import tzinfo  # noqa: E402
from solver.timeline import START_ID, propagate  # noqa: E402

DATE = "2026-12-21"  # Monday
START = {"poiId": START_ID, "name": "基准起点", "lat": 22.77, "lng": 100.96}


def all_day() -> dict[str, Any]:
    return {
        "kind": "all_day",
        "segments": [],
        "weekCoverageComplete": True,
        "confidence": "high",
    }


def make_poi(
    index: int,
    *,
    name: str | None = None,
    kind: str = "sight",
    stay_min: int | None = None,
) -> dict[str, Any]:
    default_stay = 120 if kind == "sight" else 90
    return {
        "poiId": f"P{index:02d}",
        "name": name or f"{'景点' if kind == 'sight' else '正餐'}{index:02d}",
        "lat": 22.77 + (index % 5) * 0.0001,
        "lng": 100.96 + (index % 5) * 0.0001,
        "kind": kind,
        "stayMin": stay_min or default_stay,
        "openWindow": all_day(),
    }


def complete_edges(ids: list[str], duration_sec: int = 600) -> dict[tuple[str, str], dict]:
    cell = {
        "walk": {
            "status": "ok",
            "distanceM": 800,
            "durationSec": duration_sec,
        },
        "drive": None,
    }
    nodes = [START_ID, *ids]
    return {(a, b): cell for a in nodes for b in nodes if a != b}


def percentile(values: list[float], q: float) -> float:
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, int((q / 100) * len(ordered) + 0.999999) - 1))
    return ordered[index]


def build_realistic_pois(poi_count: int) -> tuple[list[dict], int]:
    """按每天 3 景点 + 2 正餐的可容纳结构生成；最后一天允许不满。"""
    day_count = 2 if poi_count <= 10 else 3
    pois: list[dict] = []
    sight_target = round(poi_count * 0.6)
    food_target = poi_count - sight_target
    for i in range(sight_target):
        pois.append(make_poi(i, kind="sight"))
    for j in range(food_target):
        pois.append(make_poi(sight_target + j, kind="food"))
    return pois, day_count


def run_solve_once(pois: list[dict], day_count: int, quotas: dict | None) -> dict[str, Any]:
    assignment, unplaced = assign_days_first_fit(
        pois,
        day_count,
        START,
        taxi_allowed=False,
        balance_across_days=True,
        daily_quotas=quotas,
    )
    if unplaced:
        raise RuntimeError(f"基准样本存在未分配 POI: {unplaced}")

    by_id = {p["poiId"]: p for p in pois}
    arrangements = 0
    statuses: list[str] = []
    for day_index in range(day_count):
        ids = assignment.get(day_index, [])
        if not ids:
            continue
        day = solve_day(
            day_index=day_index,
            date_str=DATE,
            start=START,
            pois=[by_id[pid] for pid in ids],
            edges=complete_edges(ids),
        )
        arrangements += sum(day.get("classCounts", {}).values())
        statuses.append(day["planningStatus"])
    return {"arrangements": arrangements, "statuses": statuses}


def benchmark_size(poi_count: int, iterations: int) -> dict[str, Any]:
    if poi_count > MAX_POIS_TOTAL:
        request = {
            "city": "基准市",
            "startDate": DATE,
            "dayCount": 3,
            "start": {"name": "起点", "lat": 22.77, "lng": 100.96, "adcode": "530800"},
            "pois": [
                {
                    "poiId": f"X{i}",
                    "name": f"X{i}",
                    "lat": 22.77,
                    "lng": 100.96,
                    "kind": "sight",
                    "stayMin": 60,
                }
                for i in range(poi_count)
            ],
        }
        errors, _, _ = validate_request(
            request, datetime(2026, 12, 20, 8, tzinfo=tzinfo())
        )
        codes = [e.get("code") for e in errors]
        return {
            "poiCount": poi_count,
            "solved": False,
            "rejectedBeforeSolve": True,
            "errorCodes": codes,
            "reason": f"solver 单次最多 {MAX_POIS_TOTAL} 个 POI，未进入排列求解。",
        }

    if poi_count >= 18:
        # 18 个点使用短停留样本压满 3 天和每日 6 点枚举上限；不是默认景点时长。
        pois = [make_poi(i, kind="sight", stay_min=60) for i in range(poi_count)]
        day_count = 3
        quotas = None
        sample_kind = "synthetic_short_stops"
    else:
        pois, day_count = build_realistic_pois(poi_count)
        quotas = {
            "meals": 2,
            "mainMeals": 2,
            "lunch": 1,
            "dinner": 1,
            "minSights": 2,
            "maxSights": 3,
        }
        sample_kind = "realistic_mix_default_stay"

    # 预热一次，避免首次 import/缓存初始化影响统计。
    first = run_solve_once(pois, day_count, quotas)
    durations_ms: list[float] = []
    last_result = first
    for _ in range(iterations):
        started = datetime.now().timestamp()
        last_result = run_solve_once(pois, day_count, quotas)
        durations_ms.append((datetime.now().timestamp() - started) * 1000)

    return {
        "poiCount": poi_count,
        "dayCount": day_count,
        "sampleKind": sample_kind,
        "iterations": iterations,
        "solved": True,
        "meanMs": round(statistics.mean(durations_ms), 3),
        "medianMs": round(statistics.median(durations_ms), 3),
        "p95Ms": round(percentile(durations_ms, 95), 3),
        "minMs": round(min(durations_ms), 3),
        "maxMs": round(max(durations_ms), 3),
        "arrangementsEvaluated": last_result["arrangements"],
        "planningStatuses": last_result["statuses"],
    }


def conflict_cases() -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = []

    closed_window = {
        "kind": "closed_day",
        "segments": [{
            "openTime": "00:00",
            "closeTime": "23:59",
            "weekdays": [2, 3, 4, 5, 6, 7],
        }],
        "weekCoverageComplete": True,
        "confidence": "high",
    }
    closed = [make_poi(1, name="周一闭馆博物馆", stay_min=60) | {"openWindow": closed_window}]
    closed_day = solve_day(
        day_index=0, date_str=DATE, start=START, pois=closed, edges=complete_edges(["P01"])
    )
    codes = [v["code"] for v in closed_day.get("violations", [])]
    cases.append({
        "id": "CONF-01",
        "scenario": "完整星期覆盖显示当日闭馆",
        "expectedSignal": "CLOSED_DAY",
        "observedSignals": codes,
        "detected": "CLOSED_DAY" in codes,
    })

    overtime = [make_poi(i, name=f"超时景点{i}", stay_min=130) for i in range(1, 6)]
    ids = [p["poiId"] for p in overtime]
    overtime_day = solve_day(
        day_index=0, date_str=DATE, start=START, pois=overtime, edges=complete_edges(ids)
    )
    codes = [v["code"] for v in overtime_day.get("violations", [])]
    cases.append({
        "id": "CONF-02",
        "scenario": "5 个长停留景点超过 20:00 时间上限",
        "expectedSignal": "STATION_OVERTIME",
        "observedSignals": sorted(set(codes)),
        "detected": "STATION_OVERTIME" in codes,
    })

    unknown = [make_poi(1, name="营业时间未知展馆", stay_min=60) | {
        "openWindow": {
            "kind": "unknown",
            "confidence": "low",
            "unknownReason": "missing_hours",
        }
    }]
    unknown_day = solve_day(
        day_index=0, date_str=DATE, start=START, pois=unknown, edges=complete_edges(["P01"])
    )
    cases.append({
        "id": "MISS-01",
        "scenario": "低可信营业时间缺失",
        "expectedSignal": "indeterminate / skipped",
        "observedSignals": [unknown_day.get("planningStatus"), unknown_day.get("hoursCheck")],
        "detected": (
            unknown_day.get("planningStatus") == "indeterminate"
            and unknown_day.get("hoursCheck") == "skipped"
        ),
    })

    lunch = make_poi(1, name="火锅", kind="food")
    dinner = make_poi(2, name="烧烤", kind="food")
    penalty, warnings = meal_sequence_penalty(["P01", "P02"], {"P01": lunch, "P02": dinner}, [])
    meal_codes = [w["code"] for w in warnings]
    cases.append({
        "id": "MEAL-01",
        "scenario": "两顿正餐连续排列且中间无景点",
        "expectedSignal": "MEAL_SEQUENCE_TOO_CLOSE",
        "observedSignals": meal_codes,
        "penaltyMin": penalty,
        "detected": "MEAL_SEQUENCE_TOO_CLOSE" in meal_codes,
    })

    cross_city_request = {
        "city": "普洱市",
        "startDate": DATE,
        "dayCount": 1,
        "start": {"name": "普洱学院", "lat": 22.77, "lng": 100.96, "adcode": "530800"},
        "pois": [{
            "poiId": "OTHER",
            "name": "西双版纳景点",
            "lat": 22.0,
            "lng": 100.8,
            "adcode": "532800",
            "kind": "sight",
            "stayMin": 90,
        }],
    }
    errors, _, _ = validate_request(
        cross_city_request, datetime(2026, 12, 20, 8, tzinfo=tzinfo())
    )
    validation_codes = [e.get("code") for e in errors]
    cases.append({
        "id": "CITY-01",
        "scenario": "POI 与出发城市 adcode 不一致",
        "expectedSignal": "POI_OUT_OF_CITY",
        "observedSignals": validation_codes,
        "detected": "POI_OUT_OF_CITY" in validation_codes,
    })

    return cases


def render_markdown(report: dict[str, Any]) -> str:
    lines = [
        "# Solver 离线 Benchmark 结果",
        "",
        f"生成时间：{report['generatedAt']}",
        "",
        "## 口径",
        "",
        "- 仅测量本机确定性 solver：固定 POI、内存距离矩阵、无网络请求、无大模型调用。",
        "- 耗时包含分天与每日排列求解，不包含高德矩阵、12306、同程、Dify 或前端渲染。",
        f"- solver 硬上限为单次最多 {MAX_POIS_TOTAL} 个 POI、最多 3 天、每天最多 6 个 POI；20/30 个点用于验证超限拦截，不代表可生成行程。",
        "- 样本量小，结果只作为当前实现的本机性能基线，不能外推为线上 P95。",
        "",
        "## 求解耗时",
        "",
        "| POI 数 | 天数 | 样本类型 | 迭代次数 | 平均 ms | 中位 ms | P95 ms | 最小 ms | 最大 ms | 评估排列数 |",
        "|---:|---:|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for item in report["timings"]:
        if not item.get("solved"):
            lines.append(
                f"| {item['poiCount']} | - | 超限拦截 | - | - | - | - | - | - | - |"
            )
            continue
        lines.append(
            "| {poiCount} | {dayCount} | {sampleKind} | {iterations} | {meanMs} | "
            "{medianMs} | {p95Ms} | {minMs} | {maxMs} | {arrangementsEvaluated} |".format(**item)
        )

    lines.extend([
        "",
        "## 超限样本",
        "",
        "| POI 数 | 拦截错误 | 说明 |",
        "|---:|---|---|",
    ])
    for item in report["timings"]:
        if item.get("rejectedBeforeSolve"):
            lines.append(
                f"| {item['poiCount']} | {', '.join(item['errorCodes'])} | {item['reason']} |"
            )

    detected = sum(1 for c in report["conflictSamples"] if c["detected"])
    total = len(report["conflictSamples"])
    lines.extend([
        "",
        "## 已知异常/冲突样本",
        "",
        f"构造样本：**{detected}/{total}** 个出现预期规则信号。该数字是小样本验收结果，不是冲突检出率。",
        "",
        "| ID | 场景 | 期望信号 | 实际信号 | 结果 |",
        "|---|---|---|---|---|",
    ])
    for case in report["conflictSamples"]:
        observed = case.get("observedSignals")
        if isinstance(observed, list):
            observed_text = ", ".join(str(x) for x in observed)
        else:
            observed_text = str(observed)
        status = "通过" if case["detected"] else "未检出"
        lines.append(
            f"| {case['id']} | {case['scenario']} | `{case['expectedSignal']}` | "
            f"`{observed_text}` | {status} |"
        )

    lines.extend([
        "",
        "## 复现",
        "",
        "```bash",
        ".venv/bin/python scripts/benchmark_solver.py --iterations 30",
        "```",
        "",
    ])
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--iterations", type=int, default=30)
    parser.add_argument("--out-dir", default="docs/benchmarks")
    args = parser.parse_args()

    timings = [benchmark_size(n, args.iterations) for n in (10, 15, 18, 20, 30)]
    conflicts = conflict_cases()
    report = {
        "generatedAt": datetime.now().astimezone().isoformat(timespec="seconds"),
        "scope": "offline deterministic solver benchmark; no external HTTP or LLM",
        "environment": {
            "python": platform.python_version(),
            "platform": platform.platform(),
        },
        "constants": {
            "maxPoisTotal": MAX_POIS_TOTAL,
            "maxDayCount": 3,
            "maxPoisPerDay": 6,
        },
        "timings": timings,
        "conflictSamples": conflicts,
        "summary": {
            "conflictDetected": sum(1 for c in conflicts if c["detected"]),
            "conflictTotal": len(conflicts),
        },
    }

    out_dir = ROOT / args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / "v24-solver-benchmark.json"
    md_path = out_dir / "v24-solver-benchmark.md"
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    md_path.write_text(render_markdown(report), encoding="utf-8")

    print(json.dumps({
        "json": str(json_path),
        "markdown": str(md_path),
        "timings": timings,
        "conflicts": report["summary"],
    }, ensure_ascii=False, indent=2))
    return 0 if report["summary"]["conflictDetected"] == report["summary"]["conflictTotal"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
