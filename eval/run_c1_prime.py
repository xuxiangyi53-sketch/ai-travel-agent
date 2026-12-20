#!/usr/bin/env python3
"""校准版 C1′：每日 4 小时预算上限，保留原 C1 记录不改。"""
from __future__ import annotations

import csv
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "eval"))

import v24_hardcase_compare as h  # noqa: E402

OUT_DIR = ROOT / "eval" / "v24_hardcase_runs" / "c1-prime"


def make_case() -> dict[str, Any]:
    return {
        "id": "C1p",
        "title": "校准版 C1′：两天六点全必去，每日 4 小时上限",
        "date": h.DATE_SUN,
        "days": 2,
        "dailyBudgetSec": 4 * 3600,
        "pois": [h.POOL[k] | {"mustGo": True} for k in ["S1", "S2", "S3", "S4", "S5", "S6"]],
        "expected": {"conflict": ["CAPACITY_OR_BUDGET"], "check": ["R5", "R8", "R9"]},
    }


def semantic_budget(evaluation: dict[str, Any], scheduled: list[str]) -> tuple[bool, str]:
    reasons = " ".join(str(c.get("reason") or "") for c in evaluation.get("conflicts", []))
    codes = [str(c.get("code") or "") for c in evaluation.get("conflicts", [])]
    if "CAPACITY_OR_BUDGET" in codes:
        return True, "严格命中预算/容量冲突码"
    if "DAY_CAPACITY_EXCEEDED" in codes and any(
        token in reasons for token in ["预算", "容量", "无法分天", "无法在当前"]
    ):
        return True, "识别到预算/容量超载并给出未排点位，但码名不是 CAPACITY_OR_BUDGET"
    if any(token in reasons for token in ["4 小时", "四小时", "每日预算", "时间过长", "行程过长", "超过 4"]):
        return True, "自然语言识别每日预算超载，但未使用结构化码名"
    return False, "未识别每日 4 小时预算超载"


def write_outputs(case: dict[str, Any], row: dict[str, Any], meta: dict[str, Any]) -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    json_path = OUT_DIR / f"c1-prime-{stamp}.json"
    md_path = OUT_DIR / f"c1-prime-{stamp}.md"
    csv_path = OUT_DIR / f"c1-prime-{stamp}.csv"

    data = {"meta": meta, "case": case, "rows": [row]}
    json_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    lines = ["# C1′ 校准版预算超载对照", "", f"- 生成时间：{meta['generatedAt']}",
             f"- 模型：{meta.get('model') or '未运行'}；温度：0；重复：{meta['runs']}",
             "- 原 C1 记录保留在上级目录，本文件不改写旧快照。", "",
             "| 臂别 | 严格档 | 语义档 | 说明 |", "|---|---:|---:|---|"]
    csv_rows = []
    for arm in ["C_solver", "A_pure", "B_rules"]:
        arm_data = row["arms"][arm]
        evals = [run.get("evaluation") for run in arm_data.get("runs", []) if run.get("evaluation")]
        evals = evals or [arm_data.get("evaluate", {})]
        strict = sum(bool(e.get("checked", {}).get("R9", {}).get("pass")) for e in evals)
        sem = 0
        notes = []
        for ev in evals:
            ok, note = semantic_budget(ev, ev.get("scheduled") or [])
            sem += int(ok)
            notes.append(note)
        total = len(evals)
        lines.append(f"| {arm} | {strict}/{total} | {sem}/{total} | {notes[0]} |")
        csv_rows.append({"arm": arm, "strict": strict, "semantic": sem, "total": total, "note": notes[0]})

    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    with csv_path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(csv_rows[0].keys()))
        writer.writeheader()
        writer.writerows(csv_rows)
    print(json.dumps({"markdown": str(md_path), "json": str(json_path), "csv": str(csv_path)}, ensure_ascii=False, indent=2))


def main() -> int:
    case = make_case()
    env = h.load_env()
    base = env.get("JUDGE_BASE_URL", "").rstrip("/")
    model = env.get("JUDGE_MODEL", "")
    key = env.get("JUDGE_API_KEY", "")
    runs = 5

    row: dict[str, Any] = {"id": case["id"], "title": case["title"], "arms": {}}
    start = time.perf_counter()
    solver_schedule = h.solver_run(case)
    row["arms"]["C_solver"] = {
        "runs": [{"status": "ok", "elapsedMs": round((time.perf_counter() - start) * 1000, 1)}],
        "evaluate": h.evaluate(case, solver_schedule),
        "schedule": solver_schedule,
    }

    for arm in ["A_pure", "B_rules"]:
        runs_out = []
        last_eval: dict[str, Any] | None = None
        last_schedule: dict[str, Any] | None = None
        for repeat in range(1, runs + 1):
            raw = h.call_llm(case, arm, model, base, key, repeat)
            schedule = None
            eval_result = None
            if raw["status"] == "ok":
                try:
                    schedule = h.llm_schedule(case, raw)
                    eval_result = h.evaluate(case, schedule)
                except Exception as exc:  # noqa: BLE001
                    eval_result = {"passed": False, "error": f"{type(exc).__name__}: {exc}"}
            else:
                eval_result = {"passed": False, "error": raw.get("error")}
            raw["scheduleHash"] = h.schedule_hash(schedule) if schedule else None
            raw["evaluation"] = eval_result
            runs_out.append(raw)
            last_eval = eval_result
            last_schedule = schedule
        row["arms"][arm] = {"runs": runs_out, "evaluate": last_eval or {"passed": False}, "schedule": last_schedule}

    meta = {
        "generatedAt": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "model": model,
        "base": base,
        "temperature": 0,
        "runs": runs,
        "versionLabel": "c1-prime-4h-budget",
        "note": "C1′ 为校准超载样本；原 C1 未达到 8 小时预算条件，仍按已知限制保留。",
    }
    write_outputs(case, row, meta)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
