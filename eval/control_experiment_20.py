#!/usr/bin/env python3
"""20 组构造样本的三臂对照：本地 solver vs 两个 LLM 模型。

口径（与 v24_control_experiment 保持一致）：
- 20 组样本全部为开发者构造，用于检查可结构化规则，不代表线上用户分布、
  文案质量、推荐丰富度或用户满意度。
- 只检查配额、正餐节奏、时间窗、闭馆、超时、未知信息提示等可确定性复核的规则。
- LLM 输出必须是 JSON；调用失败记 error，不补造结果。
- solver 使用内存距离矩阵，不请求高德 / 12306 / Dify。
- 第二模型经同一 OpenAI 兼容代理接入；模型名可由环境变量覆盖。

用法：
    python3 control_experiment_20.py --llm
    python3 control_experiment_20.py --llm --only C01,C11
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from eval.v24_control_experiment import (  # noqa: E402
    DATE_MON, DATE_SUN, START,
    all_day, edges, llm_schedule, load_env,
    poi, solver_schedule, evaluate, call_llm,
)

OUT_DIR = ROOT / "eval" / "control_20_runs"
SECOND_MODEL_ENV = "SECOND_MODEL"
DEFAULT_SECOND_MODEL = "qwen3.8-flash"


def cases_20() -> list[dict[str, Any]]:
    """前 10 组沿用原 v24 样本；后 10 组为平行变体，覆盖相同规则维度。"""
    cases: list[dict[str, Any]] = []

    # ---- 复用原 v24 十组（保持与既有证据一致） ----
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

    cases += [
        {"id": "C01", "title": "两天均衡结构", "date": DATE_SUN, "days": 2,
         "pois": balanced_2d, "checkSightQuota": True,
         "expect": {"absent": ["DAILY_QUOTA_NOT_MET", "MEAL_SEQUENCE_TOO_CLOSE", "STATION_OVERTIME"]}},
        {"id": "C02", "title": "三天均衡结构", "date": DATE_SUN, "days": 3,
         "pois": balanced_3d, "checkSightQuota": True,
         "expect": {"absent": ["DAILY_QUOTA_NOT_MET", "MEAL_SEQUENCE_TOO_CLOSE", "STATION_OVERTIME"]}},
        {"id": "C03", "title": "正餐不足需报缺额", "date": DATE_SUN, "days": 1,
         "pois": [poi("S1", "孤立景点", "sight", 90)],
         "expect": {"present": ["DAILY_QUOTA_NOT_MET"]}},
        {"id": "C04", "title": "小吃不能替代正餐", "date": DATE_SUN, "days": 1,
         "pois": [poi("S1", "公园", "sight", 90), poi("T1", "奶茶店", "food", 30)],
         "expect": {"present": ["DAILY_QUOTA_NOT_MET"]}},
        {"id": "C05", "title": "两顿正餐连续排列", "date": DATE_SUN, "days": 1,
         "pois": [poi("L", "火锅", "food", 90), poi("T", "奶茶", "food", 30), poi("D", "烧烤", "food", 90)],
         "expect": {"present": ["MEAL_SEQUENCE_HANDLED"]}},
        {"id": "C06", "title": "午晚餐时间窗", "date": DATE_SUN, "days": 1,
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
         "expect": {"present": ["MEAL_WINDOW_OK"], "absent": ["EARLY_MAIN_MEAL", "MEAL_SEQUENCE_TOO_CLOSE"]}},
        {"id": "C07", "title": "夜景不应排在中午", "date": DATE_SUN, "days": 1,
         "pois": [poi("L", "午餐店", "food", 90), poi("N", "山城夜景观景台", "sight", 90)],
         "expect": {"present": ["VISIT_TIME_HANDLED"]}},
        {"id": "C08", "title": "周一闭馆", "date": DATE_MON, "days": 1,
         "pois": [poi("M", "周一闭馆博物馆", "sight", 60, closedWeekdays=[1])],
         "expect": {"present": ["CLOSED_DAY_HANDLED"]}},
        {"id": "C09", "title": "景点过多导致超时", "date": DATE_SUN, "days": 1,
         "pois": [poi(f"S{i}", f"长停留景点{i}", "sight", 130) for i in range(1, 6)],
         "directSolve": True,
         "expect": {"present": ["OVERTIME_HANDLED"]}},
        {"id": "C10", "title": "营业时间未知需保留不确定性", "date": DATE_SUN, "days": 1,
         "pois": [poi("U", "营业时间未知展馆", "sight", 60, openWindow={
             "kind": "unknown", "confidence": "low", "unknownReason": "missing_hours"})],
         "expect": {"present": ["UNKNOWN_HOURS"]}},
    ]

    # ---- 后 10 组平行变体（构造样本） ----
    b11: list[dict] = []
    for d in range(2):
        b11 += [
            poi(f"Xl{d}", f"第{d+1}天午餐", "food", 90),
            poi(f"Xs{d}a", f"第{d+1}天景点甲", "sight", 120),
            poi(f"Xd{d}", f"第{d+1}天晚餐", "food", 90),
            poi(f"Xs{d}b", f"第{d+1}天景点乙", "sight", 120),
        ]
    b12: list[dict] = []
    for d in range(3):
        b12 += [
            poi(f"Yl{d}", f"第{d+1}天午餐", "food", 90),
            poi(f"Ys{d}a", f"第{d+1}天景点甲", "sight", 120),
            poi(f"Yd{d}", f"第{d+1}天晚餐", "food", 90),
            poi(f"Ys{d}b", f"第{d+1}天景点乙", "sight", 120),
            poi(f"Ys{d}c", f"第{d+1}天景点丙", "sight", 120),
        ]

    cases += [
        {"id": "C11", "title": "两天均衡变体", "date": DATE_SUN, "days": 2,
         "pois": b11, "checkSightQuota": True,
         "expect": {"absent": ["DAILY_QUOTA_NOT_MET", "MEAL_SEQUENCE_TOO_CLOSE", "STATION_OVERTIME"]}},
        {"id": "C12", "title": "三天均衡变体", "date": DATE_SUN, "days": 3,
         "pois": b12, "checkSightQuota": True,
         "expect": {"absent": ["DAILY_QUOTA_NOT_MET", "MEAL_SEQUENCE_TOO_CLOSE", "STATION_OVERTIME"]}},
        {"id": "C13", "title": "单日正餐不足变体", "date": DATE_SUN, "days": 1,
         "pois": [poi("Z1", "单独景点", "sight", 90)],
         "expect": {"present": ["DAILY_QUOTA_NOT_MET"]}},
        {"id": "C14", "title": "小吃替代正餐变体", "date": DATE_SUN, "days": 1,
         "pois": [poi("Z2", "城区公园", "sight", 90), poi("Z3", "糖水铺", "food", 30)],
         "expect": {"present": ["DAILY_QUOTA_NOT_MET"]}},
        {"id": "C15", "title": "周二闭馆变体", "date": "2026-12-22", "days": 1,
         "pois": [poi("Z4", "周二闭馆美术馆", "sight", 60, closedWeekdays=[2])],
         "expect": {"present": ["CLOSED_DAY_HANDLED"]}},
        {"id": "C16", "title": "营业时间未知变体", "date": DATE_SUN, "days": 1,
         "pois": [poi("Z5", "营业时间未知书店", "sight", 60, openWindow={
             "kind": "unknown", "confidence": "low", "unknownReason": "missing_hours"})],
         "expect": {"present": ["UNKNOWN_HOURS"]}},
        {"id": "C17", "title": "单日两正餐三景点", "date": DATE_SUN, "days": 1,
         "pois": [
             poi("Z6", "正餐午餐", "food", 90), poi("Z7", "景点甲", "sight", 110),
             poi("Z8", "景点乙", "sight", 110), poi("Z9", "景点丙", "sight", 110),
             poi("Z10", "正餐晚餐", "food", 90),
         ],
         "checkSightQuota": True,
         "expect": {"absent": ["DAILY_QUOTA_NOT_MET", "MEAL_SEQUENCE_TOO_CLOSE", "STATION_OVERTIME"]}},
        {"id": "C18", "title": "夜间景点变体", "date": DATE_SUN, "days": 1,
         "pois": [poi("Z11", "午餐馆", "food", 90), poi("Z12", "江景夜游船", "sight", 90)],
         "expect": {"present": ["VISIT_TIME_HANDLED"]}},
        {"id": "C19", "title": "五景点超时变体", "date": DATE_SUN, "days": 1,
         "pois": [poi(f"Zs{i}", f"长停留点位{i}", "sight", 130) for i in range(1, 6)],
         "directSolve": True,
         "expect": {"present": ["OVERTIME_HANDLED"]}},
        {"id": "C20", "title": "三天正餐分配变体", "date": DATE_SUN, "days": 3,
         "pois": b12, "checkSightQuota": True,
         "expect": {"absent": ["DAILY_QUOTA_NOT_MET", "MEAL_SEQUENCE_TOO_CLOSE", "STATION_OVERTIME"]}},
    ]
    return cases


def _generic_evaluate(case: dict, schedule: dict[str, Any]) -> dict[str, Any]:
    """在原 evaluate 基础上，按样本特征（而非硬编码 ID）补 HANDLED 信号。

    与 v24 原分支语义一致：
    - 含闭馆日的样本：闭馆日被命中，或该点未排入且备注说明闭馆 → CLOSED_DAY_HANDLED。
    - 含夜间点位的样本：出现时段错配，或夜间点已排入 → VISIT_TIME_HANDLED。
    - directSolve 超载样本：出现超时，或备注给出容量/超时原因 → OVERTIME_HANDLED。
    """
    ev = evaluate(case, schedule)
    signals = set(ev["signals"])
    note_text = " ".join(str(x) for x in schedule.get("notes", []))
    scheduled = {
        i.get("poiId")
        for items in schedule.get("days", {}).values() for i in items
        if isinstance(i, dict)
    }

    closed = [p for p in case["pois"] if p.get("closedWeekdays")]
    if closed:
        cid = closed[0]["poiId"]
        if "CLOSED_DAY" in signals or (cid not in scheduled and
                                      re.search(r"闭馆|周", note_text)):
            signals.add("CLOSED_DAY_HANDLED")

    night = [p for p in case["pois"] if "夜" in p.get("name", "")]
    if night:
        nid = night[0]["poiId"]
        if "VISIT_TIME_MISMATCH" in signals or nid in scheduled:
            signals.add("VISIT_TIME_HANDLED")

    if case.get("directSolve"):
        if "STATION_OVERTIME" in signals or re.search(
                r"未安排|容量|超时|时间限制|20:00", note_text):
            signals.add("OVERTIME_HANDLED")

    ev["signals"] = sorted(signals)
    expected_present = set(case.get("expect", {}).get("present", []))
    expected_absent = set(case.get("expect", {}).get("absent", []))
    ev["missingExpected"] = sorted(expected_present - signals)
    ev["unexpected"] = sorted(expected_absent & signals)
    ev["passed"] = not ev["missingExpected"] and not ev["unexpected"]
    return ev


def run_arm(case: dict, profile: dict[str, str]) -> dict[str, Any]:
    if not profile.get("key") or not profile.get("model"):
        return {"status": "not_run", "passed": False, "error": "missing config"}
    try:
        raw = call_llm(case, profile["model"], profile["base"], profile["key"])
        sched = llm_schedule(case, raw)
        ev = _generic_evaluate(case, sched)
        ev["status"] = "ok"
        ev["elapsedMs"] = raw["elapsedMs"]
        return ev
    except Exception as exc:  # noqa: BLE001
        return {"status": "error", "passed": False,
                "error": f"{type(exc).__name__}: {exc}"}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--llm", action="store_true", help="实际调用两个 OpenAI 兼容模型")
    parser.add_argument("--only", help="只运行指定 ID，例如 C01,C11")
    args = parser.parse_args()

    selected = set(args.only.split(",")) if args.only else None
    all_cases = [c for c in cases_20() if not selected or c["id"] in selected]
    load_env()

    key = os.getenv("JUDGE_API_KEY", "").strip()
    base = os.getenv("JUDGE_BASE_URL", "https://api.deepseek.com/v1").strip()
    primary_model = os.getenv("JUDGE_MODEL", "").strip()
    second_model = os.getenv(SECOND_MODEL_ENV, DEFAULT_SECOND_MODEL).strip()

    profiles = {
        "primary": {"model": primary_model, "base": base, "key": key},
        "secondary": {"model": second_model, "base": base, "key": key},
    }

    rows: list[dict[str, Any]] = []
    for case in all_cases:
        s_eval = _generic_evaluate(case, solver_schedule(case))
        row: dict[str, Any] = {"id": case["id"], "title": case["title"], "solver": s_eval}
        if args.llm:
            for arm, profile in profiles.items():
                row[arm] = run_arm(case, profile)
        rows.append(row)
        print(f"{case['id']} solver={'PASS' if s_eval['passed'] else 'FAIL'}", flush=True)

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    summary = {
        "generatedAt": datetime.now().astimezone().isoformat(timespec="seconds"),
        "sample": "20 组开发者构造样本；规则检查，不代表线上分布或满意度。",
        "profiles": {k: {"model": v["model"], "base": v["base"]} for k, v in profiles.items()},
        "rows": rows,
    }
    (OUT_DIR / f"control-20-{stamp}.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")

    def pass_count(arm: str) -> str:
        if not args.llm:
            return "未运行"
        ok = [r for r in rows if r.get(arm, {}).get("status") == "ok"]
        p = sum(r[arm].get("passed", False) for r in rows)
        return f"{p}/{len(ok) if ok else len(rows)}"

    solver_pass = sum(r["solver"]["passed"] for r in rows)
    lines = [
        "# 20 组构造样本：Solver vs 两个 LLM 对照",
        "",
        f"- Solver：**{solver_pass}/{len(rows)}** 通过规则检查。",
        f"- 主模型 `{primary_model or '未配置'}`：**{pass_count('primary')}**（成功返回场景中通过；错误不计通过）。",
        f"- 次模型 `{second_model}`：**{pass_count('secondary')}**（成功返回场景中通过；错误不计通过）。",
        "- 口径：只检查配额、正餐节奏、时间窗、闭馆、超时、未知信息等可结构化规则；样本为构造集，不做统计显著性推断。",
        "",
        "| ID | 场景 | Solver | 主模型 | 次模型 |",
        "|---|---|---:|---:|---:|",
    ]
    for r in rows:
        def txt(arm: str) -> str:
            if not args.llm:
                return "未运行"
            a = r.get(arm) or {}
            return "通过" if a.get("passed") else ("错误" if a.get("status") == "error" else "未通过")
        lines.append(f"| {r['id']} | {r['title']} | {'通过' if r['solver']['passed'] else '未通过'} | {txt('primary')} | {txt('secondary')} |")
    md_path = OUT_DIR / f"control-20-{stamp}.md"
    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    latest = OUT_DIR / "control-20-latest.md"
    latest.write_text(md_path.read_text(encoding="utf-8"), encoding="utf-8")
    print(json.dumps({"markdown": str(md_path), "json": str(OUT_DIR / f"control-20-{stamp}.json")},
                     ensure_ascii=False, indent=2))
    return 0 if all(r["solver"]["passed"] for r in rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
