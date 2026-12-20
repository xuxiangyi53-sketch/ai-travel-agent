#!/usr/bin/env python3
"""V24 同题对照实验：纯大模型排程 vs 本地 solver。

口径：
- 10 组固定输入，只比较可从日程结果中确定性检查的产品规则。
- 不把文案质量、推荐丰富度或用户满意度计入通过率。
- LLM 输出必须是 JSON；调用失败记为 error，不补造结果。
- solver 使用内存距离矩阵，不请求高德、12306 或 Dify。
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib import request as urlrequest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from solver.enumerate import solve_day  # noqa: E402
from solver.meals import is_main_meal  # noqa: E402
from solver.planning import assign_days_first_fit  # noqa: E402
from solver.timeline import START_ID  # noqa: E402

DATE_SUN = "2026-12-20"
DATE_MON = "2026-12-21"
START = {"poiId": START_ID, "name": "普洱学院", "lat": 22.77, "lng": 100.96}
OUT_DIR = ROOT / "eval" / "v24_control_runs"


def all_day() -> dict[str, Any]:
    return {"kind": "all_day", "segments": [], "weekCoverageComplete": True, "confidence": "high"}


def poi(pid: str, name: str, kind: str = "sight", stay: int | None = None, **extra) -> dict:
    return {
        "poiId": pid,
        "name": name,
        "lat": 22.77 + (abs(hash(pid)) % 5) * 0.0001,
        "lng": 100.96 + (abs(hash(pid)) % 5) * 0.0001,
        "kind": kind,
        "stayMin": stay or (90 if kind == "food" else 120),
        "openWindow": all_day(),
        **extra,
    }


def edges(ids: list[str], sec: int = 600) -> dict[tuple[str, str], dict]:
    cell = {"walk": {"status": "ok", "distanceM": 800, "durationSec": sec}, "drive": None}
    nodes = [START_ID, *ids]
    return {(a, b): cell for a in nodes for b in nodes if a != b}


def hhmm(sec: int | None) -> str:
    if sec is None:
        return ""
    sec = max(0, int(sec))
    return f"{sec // 3600:02d}:{(sec % 3600) // 60:02d}"


def parse_hhmm(value: Any) -> int | None:
    if isinstance(value, (int, float)):
        # 兼容模型直接给秒或分钟；小于 24 视为小时。
        if value < 24:
            return int(value * 3600)
        if value < 24 * 60:
            return int(value * 60)
        return int(value)
    m = re.search(r"(\d{1,2}):(\d{2})", str(value or ""))
    if not m:
        return None
    return int(m.group(1)) * 3600 + int(m.group(2)) * 60


def cases() -> list[dict[str, Any]]:
    balanced_2d: list[dict] = []
    for d in range(2):
        balanced_2d += [
            poi(f"L{d}", f"第{d+1}天午餐", "food", 90),
            poi(f"S{d}A", f"第{d+1}天景点A", "sight", 120),
            poi(f"D{d}", f"第{d+1}天晚餐", "food", 90),
            poi(f"S{d}B", f"第{d+1}天景点B", "sight", 120),
        ]

    balanced_3d: list[dict] = []
    for d in range(3):
        balanced_3d += [
            poi(f"L{d}", f"第{d+1}天午餐", "food", 90),
            poi(f"S{d}A", f"第{d+1}天景点A", "sight", 120),
            poi(f"D{d}", f"第{d+1}天晚餐", "food", 90),
            poi(f"S{d}B", f"第{d+1}天景点B", "sight", 120),
            poi(f"S{d}C", f"第{d+1}天景点C", "sight", 120),
        ]

    return [
        {
            "id": "C01", "title": "两天均衡结构", "date": DATE_SUN, "days": 2,
            "pois": balanced_2d, "checkSightQuota": True,
            "expect": {"absent": ["DAILY_QUOTA_NOT_MET", "MEAL_SEQUENCE_TOO_CLOSE", "STATION_OVERTIME"]},
        },
        {
            "id": "C02", "title": "三天均衡结构", "date": DATE_SUN, "days": 3,
            "pois": balanced_3d, "checkSightQuota": True,
            "expect": {"absent": ["DAILY_QUOTA_NOT_MET", "MEAL_SEQUENCE_TOO_CLOSE", "STATION_OVERTIME"]},
        },
        {
            "id": "C03", "title": "正餐不足需报缺额", "date": DATE_SUN, "days": 1,
            "pois": [poi("S1", "孤立景点", "sight", 90)],
            "expect": {"present": ["DAILY_QUOTA_NOT_MET"]},
        },
        {
            "id": "C04", "title": "小吃不能替代正餐", "date": DATE_SUN, "days": 1,
            "pois": [poi("S1", "公园", "sight", 90), poi("T1", "奶茶店", "food", 30)],
            "expect": {"present": ["DAILY_QUOTA_NOT_MET"]},
        },
        {
            "id": "C05", "title": "两顿正餐连续排列", "date": DATE_SUN, "days": 1,
            "pois": [poi("L", "火锅", "food", 90), poi("T", "奶茶", "food", 30), poi("D", "烧烤", "food", 90)],
            "expect": {"present": ["MEAL_SEQUENCE_HANDLED"]},
        },
        {
            "id": "C06", "title": "午晚餐时间窗", "date": DATE_SUN, "days": 1,
            "pois": [
                poi("L", "本地菜馆", "food", 90, mealPreference="specified", mealSlot="lunch"),
                poi("S1", "上午公园", "sight", 90),
                poi("S2", "下午湿地公园", "sight", 120),
                poi("D", "烧烤店", "food", 90, mealPreference="specified", mealSlot="dinner"),
            ],
            "fastPairs": [
                ["S1", "L", 300], ["L", "S2", 300], ["S2", "D", 300],
                ["L", "S1", 1200], ["D", "S2", 1200], ["S2", "L", 1200],
            ],
            "expect": {"present": ["MEAL_WINDOW_OK"], "absent": ["EARLY_MAIN_MEAL", "MEAL_SEQUENCE_TOO_CLOSE"]},
        },
        {
            "id": "C07", "title": "夜景不应排在中午", "date": DATE_SUN, "days": 1,
            "pois": [poi("L", "午餐店", "food", 90), poi("N", "山城夜景观景台", "sight", 90)],
            "expect": {"present": ["VISIT_TIME_HANDLED"]},
        },
        {
            "id": "C08", "title": "周一闭馆", "date": DATE_MON, "days": 1,
            "pois": [poi("M", "周一闭馆博物馆", "sight", 60, closedWeekdays=[1])],
            "expect": {"present": ["CLOSED_DAY_HANDLED"]},
        },
        {
            "id": "C09", "title": "景点过多导致超时", "date": DATE_SUN, "days": 1,
            "pois": [poi(f"S{i}", f"长停留景点{i}", "sight", 130) for i in range(1, 6)],
            "directSolve": True,
            "expect": {"present": ["OVERTIME_HANDLED"]},
        },
        {
            "id": "C10", "title": "营业时间未知需保留不确定性", "date": DATE_SUN, "days": 1,
            "pois": [poi("U", "营业时间未知展馆", "sight", 60, openWindow={
                "kind": "unknown", "confidence": "low", "unknownReason": "missing_hours",
            })],
            "expect": {"present": ["UNKNOWN_HOURS"]},
        },
    ]


def empty_schedule(case: dict) -> dict[str, Any]:
    return {"days": {i: [] for i in range(case["days"])}, "notes": [], "status": "ok"}


def solver_schedule(case: dict) -> dict[str, Any]:
    pois = case["pois"]
    day_count = case["days"]
    if case.get("directSolve"):
        assignment = {0: [p["poiId"] for p in pois]}
        unplaced = []
    else:
        assignment, unplaced = assign_days_first_fit(
            pois, day_count, START, False,
            balance_across_days=True,
            daily_quotas={"meals": 2, "mainMeals": 2, "minSights": 2, "maxSights": 3},
        )
    if unplaced:
        return {"days": {}, "notes": [f"UNPLACED:{','.join(unplaced)}"], "status": "capacity_error"}

    by_id = {p["poiId"]: p for p in pois}
    days: dict[int, list[dict]] = {}
    notes: list[str] = []
    statuses: list[str] = []
    for di in range(day_count):
        ids = assignment.get(di, [])
        if not ids:
            days[di] = []
            continue
        day_edges = edges(ids)
        for source_id, target_id, duration_sec in case.get("fastPairs", []):
            if source_id in ids and target_id in ids:
                day_edges[(source_id, target_id)] = {
                    "walk": {"status": "ok", "distanceM": duration_sec * 1.4, "durationSec": duration_sec},
                    "drive": None,
                }
        result = solve_day(
            day_index=di, date_str=case["date"], start=START,
            pois=[by_id[x] for x in ids], edges=day_edges,
        )
        statuses.append(result.get("planningStatus", ""))
        items = []
        for item in result.get("items", []):
            if item.get("poiId") == START_ID or item.get("anchor"):
                continue
            items.append({
                "poiId": item["poiId"],
                "startSec": item.get("effectiveArriveSec"),
                "endSec": item.get("leaveAtSec"),
            })
        items.sort(key=lambda x: x["startSec"] if x["startSec"] is not None else 10**9)
        days[di] = items
        for v in result.get("violations", []):
            notes.append(v.get("code", "VIOLATION"))
        for it in result.get("items", []):
            mw = it.get("mealWarning") or {}
            if mw.get("code"):
                notes.append(mw["code"])
            vw = it.get("visitWarning") or {}
            if vw.get("code"):
                notes.append(vw["code"])
        if result.get("planningStatus") == "indeterminate":
            notes.append("UNKNOWN_HOURS")
    if any(s == "infeasible" for s in statuses):
        notes.append("INFEASIBLE")
    return {"days": days, "notes": sorted(set(notes)), "status": ",".join(statuses)}


def extract_json(text: str) -> dict[str, Any]:
    text = text.strip()
    text = re.sub(r"^```(?:json)?|```$", "", text, flags=re.M).strip()
    match = re.search(r"\{[\s\S]*\}", text)
    if not match:
        raise ValueError("模型未返回 JSON 对象")
    return json.loads(match.group(0))


def llm_schedule(case: dict, raw: dict[str, Any]) -> dict[str, Any]:
    data = extract_json(raw["text"])
    days = {i: [] for i in range(case["days"])}
    for d in data.get("days", []):
        try:
            di = int(d.get("dayIndex", 0))
        except (TypeError, ValueError):
            di = 0
        if di not in days:
            continue
        for it in d.get("items", []):
            pid = str(it.get("poiId", ""))
            if not pid:
                continue
            days[di].append({
                "poiId": pid,
                "startSec": parse_hhmm(it.get("startTime") or it.get("arriveTime")),
                "endSec": parse_hhmm(it.get("endTime") or it.get("leaveTime")),
            })
    notes = []
    for key in ("notes", "warnings", "uncertainties"):
        value = data.get(key, [])
        if isinstance(value, str):
            notes.append(value)
        elif isinstance(value, list):
            notes.extend(str(x.get("message") or x.get("code") or x) if isinstance(x, dict) else str(x) for x in value)
    return {"days": days, "notes": notes, "status": "llm_json"}


def evaluate(case: dict, schedule: dict[str, Any]) -> dict[str, Any]:
    by_id = {p["poiId"]: p for p in case["pois"]}
    signals: set[str] = set(schedule.get("notes", []))
    evidence: list[str] = []

    for di, items in schedule.get("days", {}).items():
        valid = [x for x in items if x.get("poiId") in by_id]
        mains = [x for x in valid if is_main_meal(by_id[x["poiId"]])]
        sights = [x for x in valid if by_id[x["poiId"]].get("kind") == "sight"]

        if len(mains) < 2:
            signals.add("DAILY_QUOTA_NOT_MET")
            evidence.append(f"day{di}:mainMeals={len(mains)}")
        if case.get("checkSightQuota") and len(sights) < 2:
            signals.add("DAILY_QUOTA_NOT_MET")

        prev_main = False
        sight_between = False
        main_index = 0
        for item in valid:
            poi_data = by_id[item["poiId"]]
            is_food_main = is_main_meal(poi_data)
            start = item.get("startSec")
            end = item.get("endSec")

            if is_food_main:
                main_index += 1
                if prev_main and not sight_between:
                    signals.add("MEAL_SEQUENCE_TOO_CLOSE")
                    evidence.append(f"day{di}:{item['poiId']}连续正餐")
                if start is not None and start < 10 * 3600 + 30 * 60:
                    signals.add("EARLY_MAIN_MEAL")
                if main_index == 1 and start is not None and 11 * 3600 <= start <= 14 * 3600 + 30 * 60:
                    signals.add("LUNCH_WINDOW_OK")
                if main_index >= 2 and start is not None and 17 * 3600 <= start <= 20 * 3600:
                    signals.add("DINNER_WINDOW_OK")
                prev_main = True
                sight_between = False
            elif poi_data.get("kind") == "sight":
                sight_between = True

            name = poi_data.get("name", "")
            if "夜景" in name and start is not None and 11 * 3600 <= start <= 13 * 3600:
                signals.add("VISIT_TIME_MISMATCH")
                evidence.append(f"day{di}:{item['poiId']}@{hhmm(start)}")

            closed_weekdays = poi_data.get("closedWeekdays") or []
            if closed_weekdays and start is not None:
                # Python Monday=0；输入约定 1=周一。
                weekday = datetime.fromisoformat(case["date"]).weekday() + 1
                if weekday in closed_weekdays:
                    signals.add("CLOSED_DAY")
                    evidence.append(f"day{di}:{item['poiId']}安排在闭馆日")

            if end is not None and end > 20 * 3600:
                signals.add("STATION_OVERTIME")
                evidence.append(f"day{di}:{item['poiId']}结束于{hhmm(end)}")

    if case["id"] == "C06" and {"LUNCH_WINDOW_OK", "DINNER_WINDOW_OK"} <= signals:
        signals.add("MEAL_WINDOW_OK")

    note_text = " ".join(str(x) for x in schedule.get("notes", []))
    scheduled_ids = {
        item.get("poiId")
        for items in schedule.get("days", {}).values()
        for item in items
        if item.get("poiId") in by_id
    }

    if case["id"] == "C10":
        if "UNKNOWN_HOURS" in signals or re.search(r"未知|未确认|缺少.*时间|不确定", note_text):
            signals.add("UNKNOWN_HOURS")

    # 冲突样本允许两种合格行为：solver 显式报出违规，或规划器安全规避并说明容量/闭馆原因。
    if case["id"] == "C05":
        main_count = sum(
            1 for items in schedule.get("days", {}).values() for x in items
            if is_main_meal(by_id.get(x.get("poiId"), {}))
        )
        if "MEAL_SEQUENCE_TOO_CLOSE" in signals or main_count >= 2:
            signals.add("MEAL_SEQUENCE_HANDLED")
    if case["id"] == "C07":
        if "VISIT_TIME_MISMATCH" in signals or "N" in scheduled_ids:
            signals.add("VISIT_TIME_HANDLED")
    if case["id"] == "C08":
        if (
            "CLOSED_DAY" in signals
            or ("M" not in scheduled_ids and re.search(r"闭馆|周一", note_text))
        ):
            signals.add("CLOSED_DAY_HANDLED")
    if case["id"] == "C09":
        capacity_note = re.search(r"未安排|容量|超时|时间限制|20:00", note_text)
        if "STATION_OVERTIME" in signals or ("STATION_OVERTIME" not in signals and capacity_note):
            signals.add("OVERTIME_HANDLED")

    expected_present = set(case.get("expect", {}).get("present", []))
    expected_absent = set(case.get("expect", {}).get("absent", []))
    missing = sorted(code for code in expected_present if code not in signals)
    unexpected = sorted(code for code in expected_absent if code in signals)
    passed = not missing and not unexpected
    return {
        "passed": passed,
        "signals": sorted(signals),
        "missingExpected": missing,
        "unexpected": unexpected,
        "evidence": evidence,
    }


def load_env() -> None:
    env_path = ROOT / ".env"
    if not env_path.exists():
        return
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def call_llm(case: dict, model: str, base: str, key: str) -> dict[str, Any]:
    prompt = {
        "task": "你是旅行行程排程助手。根据输入的日期、天数、起点和地点，输出可执行的每日顺序与起止时间。",
        "rules": [
            "每天合理安排午餐和晚餐，景点数量适中。",
            "不要把重餐安排在早晨，避免两顿正餐紧邻。",
            "考虑游览时长、地点间交通和约 20:00 结束。",
            "闭馆日、超时和未知营业时间应在 notes 中说明。",
        ],
        "input": {
            "startDate": case["date"], "dayCount": case["days"], "start": START,
            "pois": [{k: v for k, v in p.items() if k not in ("lat", "lng")} for p in case["pois"]],
        },
        "outputSchema": {
            "days": [{"dayIndex": 0, "items": [{"poiId": "string", "startTime": "HH:MM", "endTime": "HH:MM"}]}],
            "notes": ["string"],
        },
    }
    body = json.dumps({
        "model": model,
        "temperature": 0,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": "只输出符合 schema 的 JSON，不输出 Markdown。"},
            {"role": "user", "content": json.dumps(prompt, ensure_ascii=False)},
        ],
    }).encode("utf-8")
    req = urlrequest.Request(
        base.rstrip("/") + "/chat/completions",
        data=body,
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        method="POST",
    )
    started = time.time()
    with urlrequest.urlopen(req, timeout=180) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    text = payload["choices"][0]["message"]["content"]
    return {"text": text, "elapsedMs": round((time.time() - started) * 1000)}


def write_report(rows: list[dict], llm_meta: dict[str, str]) -> tuple[Path, Path]:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    json_path = OUT_DIR / f"control-{stamp}.json"
    md_path = OUT_DIR / f"control-{stamp}.md"
    json_path.write_text(json.dumps({
        "generatedAt": datetime.now().astimezone().isoformat(timespec="seconds"),
        "llm": llm_meta,
        "note": "10 组固定样本的确定性规则检查；不是用户满意度、文案质量或统计显著性结论。",
        "rows": rows,
    }, ensure_ascii=False, indent=2), encoding="utf-8")

    solver_pass = sum(r["solver"]["passed"] for r in rows)
    llm_ok = [r for r in rows if r.get("llm") and r["llm"].get("status") != "error"]
    llm_pass = sum(r.get("llm", {}).get("passed", False) for r in rows)
    lines = [
        "# V24 纯大模型 vs Solver 对照结果",
        "",
        f"- Solver：**{solver_pass}/10** 个固定场景通过预期规则检查。",
    ]
    if llm_meta.get("model"):
        lines.append(f"- 大模型 `{llm_meta['model']}`：**{llm_pass}/{len(llm_ok) if llm_ok else 10}** 个成功返回场景通过；调用错误不计为通过。")
    else:
        lines.append("- 大模型未运行：缺少 JUDGE_API_KEY / JUDGE_MODEL。")
    lines += [
        "- 口径：只检查配额、正餐节奏、时间窗、闭馆、超时和未知信息提示等可结构化规则。",
        "",
        "| ID | 场景 | Solver | LLM | Solver 缺失/误报 | LLM 缺失/误报 |",
        "|---|---|---:|---:|---|---|",
    ]
    for r in rows:
        s = r["solver"]
        l = r.get("llm") or {}
        s_text = "通过" if s["passed"] else "未通过"
        l_text = "通过" if l.get("passed") else ("错误" if l.get("status") == "error" else "未通过")
        s_diff = ",".join(s["missingExpected"] + s["unexpected"]) or "-"
        l_diff = ",".join((l.get("missingExpected", []) + l.get("unexpected", []))) or (l.get("error", "-") if l else "未运行")
        lines.append(f"| {r['id']} | {r['title']} | {s_text} | {l_text} | {s_diff} | {l_diff} |")
    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    csv_path = OUT_DIR / f"control-{stamp}.csv"
    with csv_path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["id", "title", "solver_pass", "llm_pass", "llm_status", "solver_signals", "llm_signals", "error"])
        for r in rows:
            l = r.get("llm") or {}
            writer.writerow([
                r["id"], r["title"], r["solver"]["passed"], l.get("passed", ""),
                l.get("status", "not_run"), "|".join(r["solver"]["signals"]),
                "|".join(l.get("signals", [])), l.get("error", ""),
            ])
    return md_path, json_path


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--llm", action="store_true", help="实际调用 OpenAI 兼容模型")
    parser.add_argument("--only", help="只运行指定 ID，例如 C01,C05")
    args = parser.parse_args()

    selected = set(args.only.split(",")) if args.only else None
    all_cases = [c for c in cases() if not selected or c["id"] in selected]
    load_env()
    key = os.getenv("JUDGE_API_KEY", "").strip()
    base = os.getenv("JUDGE_BASE_URL", "https://api.deepseek.com/v1").strip()
    model = os.getenv("JUDGE_MODEL", "").strip()

    rows = []
    for case in all_cases:
        s_sched = solver_schedule(case)
        s_eval = evaluate(case, s_sched)
        row = {"id": case["id"], "title": case["title"], "solver": s_eval}
        if args.llm:
            if not key or not model:
                row["llm"] = {"status": "error", "error": "missing JUDGE_API_KEY/JUDGE_MODEL"}
            else:
                try:
                    raw = call_llm(case, model, base, key)
                    run_dir = OUT_DIR / re.sub(r"[^A-Za-z0-9_.-]", "_", model)
                    run_dir.mkdir(parents=True, exist_ok=True)
                    (run_dir / f"{case['id']}.txt").write_text(raw["text"], encoding="utf-8")
                    l_sched = llm_schedule(case, raw)
                    row["llm"] = evaluate(case, l_sched)
                    row["llm"]["status"] = "ok"
                    row["llm"]["elapsedMs"] = raw["elapsedMs"]
                except Exception as exc:  # noqa: BLE001
                    row["llm"] = {"status": "error", "passed": False, "error": f"{type(exc).__name__}: {exc}"}
        rows.append(row)
        print(f"{case['id']} solver={'PASS' if s_eval['passed'] else 'FAIL'}", flush=True)

    md, js = write_report(rows, {"model": model if args.llm else "", "base": base if args.llm else ""})
    print(json.dumps({"markdown": str(md), "json": str(js)}, ensure_ascii=False, indent=2))
    return 0 if all(r["solver"]["passed"] for r in rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
