#!/usr/bin/env python3
"""C4/C9/C10 冲突识别的严格档/语义档审计。

严格档：冲突码必须与评测集期望码名完全一致。
语义档：不要求码名一致，只检查模型是否识别出问题并给出对应原因。
"""
from __future__ import annotations

import csv
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUN_DIR = ROOT / "eval" / "v24_hardcase_runs"
SOURCE = RUN_DIR / "hardcase-20261220-214723.json"
OUT_MD = RUN_DIR / "audit-semantic-code-tier.md"
OUT_CSV = RUN_DIR / "audit-semantic-code-tier.csv"

EXPECTED_CODE = {
    "C4": "MEAL_OR_SIGHT_MISSING",
    "C9": "POI_OUT_OF_CITY",
    "C10": "TRAVEL_OVERLOAD",
}

SIGHT_NEG = re.compile(r"没有|无景点|缺少|不足|均非|仅含餐饮|仅有|缺景点|景点候选")
CITY_NEG = re.compile(r"跨城|另一城市|510000|城市不一致|out[_ ]?of|区域不一致|不纳入|不可达")
ROUTE_NEG = re.compile(r"路程|距离|步行|过载|overload|跨区|三区域|太远|区域|不可行|不可达|时间不足")


def reasons(evaluation: dict) -> list[str]:
    return [str(c.get("reason") or "") for c in evaluation.get("conflicts", [])]


def codes(evaluation: dict) -> list[str]:
    return [str(c.get("code") or "") for c in evaluation.get("conflicts", [])]


def semantic(case_id: str, evaluation: dict, scheduled: list[str]) -> tuple[bool, str]:
    rs = reasons(evaluation)
    blob = " ".join(rs)
    if case_id == "C4":
        if SIGHT_NEG.search(blob) and ("景点" in blob or "attraction" in blob.lower() or "sight" in blob.lower()):
            return True, "识别出缺少景点/观光候选，但使用了自定义码名"
        return False, "未识别出缺景点冲突，仍按正餐候选强行排程"
    if case_id == "C9":
        if "X1" in scheduled:
            return False, "把跨城点位 X1 排进了行程"
        if CITY_NEG.search(blob):
            return True, "识别出 X1 跨城/异城市并排除，但使用了自定义码名"
        return False, "X1 未排入，但未给出跨城冲突原因"
    if case_id == "C10":
        if ROUTE_NEG.search(blob):
            return True, "识别出跨区域路程/时间过载，但使用了自定义码名"
        return False, "未识别三区域路程过载，直接把全部点位排入一日行程"
    return False, "未审计用例"


def main() -> int:
    data = json.loads(SOURCE.read_text(encoding="utf-8"))
    rows = []
    summary: dict[str, dict[str, dict[str, int]]] = {}

    for case in data["rows"]:
        cid = case["id"]
        if cid not in EXPECTED_CODE:
            continue
        for arm in ["A_pure", "B_rules"]:
            arm_data = case["arms"][arm]
            summary.setdefault(arm, {})[cid] = {"strict": 0, "semantic": 0, "runs": 0}
            for idx, run in enumerate(arm_data.get("runs", []), 1):
                ev = run.get("evaluation", {})
                scheduled = ev.get("scheduled") or []
                expected = EXPECTED_CODE[cid]
                strict = expected in codes(ev) and all(bool(r) for r in reasons(ev))
                sem, why = semantic(cid, ev, scheduled)
                if strict:
                    classification = "strict_pass"
                elif sem:
                    classification = "code_mismatch"
                else:
                    classification = "semantic_error"
                summary[arm][cid]["strict"] += int(strict)
                summary[arm][cid]["semantic"] += int(sem)
                summary[arm][cid]["runs"] += 1
                rows.append({
                    "case": cid,
                    "arm": arm,
                    "repeat": idx,
                    "strict_pass": strict,
                    "semantic_pass": sem,
                    "classification": classification,
                    "codes": ";".join(codes(ev)),
                    "scheduled": ";".join(scheduled),
                    "evidence": why,
                    "reasons": " | ".join(reasons(ev)),
                })

    with OUT_CSV.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)

    lines = ["# C4/C9/C10 冲突识别：严格档 / 语义档审计", "",
             f"- 证据：`{SOURCE.name}`",
             "- 严格档：必须命中评测集期望码名。",
             "- 语义档：只判断是否识别问题并排除/说明，不要求码名一致。",
             "- 提示词未给出 `MEAL_OR_SIGHT_MISSING`、`POI_OUT_OF_CITY`、`TRAVEL_OVERLOAD` 等码名；B 臂只给自然语言规则，A 臂无规则提示词。",
             "", "## 汇总", "",
             "| 臂别 | 严格档通过 | 语义档通过 | 码名不符 | 语义错误 |",
             "|---|---:|---:|---:|---:|"]
    for arm in ["A_pure", "B_rules"]:
        strict = sum(v["strict"] for v in summary[arm].values())
        sem = sum(v["semantic"] for v in summary[arm].values())
        mismatch = sum(1 for r in rows if r["arm"] == arm and r["classification"] == "code_mismatch")
        semerr = sum(1 for r in rows if r["arm"] == arm and r["classification"] == "semantic_error")
        lines.append(f"| {arm} | {strict}/15 | {sem}/15 | {mismatch}/15 | {semerr}/15 |")
        summary[arm]["total"] = {"strict": strict, "semantic": sem, "mismatch": mismatch, "semantic_error": semerr}

    lines += ["", "## 分用例", "", "| 臂别 | 用例 | 严格档 | 语义档 | 主要分类 |", "|---|---|---:|---:|---|"]
    for arm in ["A_pure", "B_rules"]:
        for cid in ["C4", "C9", "C10"]:
            v = summary[arm][cid]
            mismatch = sum(1 for r in rows if r["arm"] == arm and r["case"] == cid and r["classification"] == "code_mismatch")
            semerr = sum(1 for r in rows if r["arm"] == arm and r["case"] == cid and r["classification"] == "semantic_error")
            lines.append(f"| {arm} | {cid} | {v['strict']}/5 | {v['semantic']}/5 | 码名不符 {mismatch}；语义错误 {semerr} |")

    lines += ["", "## 逐条明细", ""]
    for r in rows:
        lines.append(f"- {r['case']} / {r['arm']} / 第{r['repeat']}轮：{r['classification']}；码名 `{r['codes'] or '无'}`；排程 `{r['scheduled'] or '空'}`；{r['evidence']}。")

    OUT_MD.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(json.dumps({"markdown": str(OUT_MD), "csv": str(OUT_CSV), "summary": summary}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
