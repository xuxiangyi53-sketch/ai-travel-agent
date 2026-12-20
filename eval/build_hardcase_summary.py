#!/usr/bin/env python3
"""从三臂难题 JSON 生成可读汇总表；不重新调用模型。"""
from __future__ import annotations

import csv
import json
import statistics
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
RUN_DIR = ROOT / "eval" / "v24_hardcase_runs"
SOURCE = RUN_DIR / "hardcase-20261220-214723.json"
C1P_DIR = RUN_DIR / "c1-prime"
AUDIT_CSV = RUN_DIR / "audit-semantic-code-tier.csv"
COST_CSV = RUN_DIR / "model-cost-estimate.csv"


def run_eval(run: dict) -> dict:
    return run.get("evaluation") or {}


def summarize(rows: list[dict[str, Any]], conflict_ids: set[str]) -> dict[str, dict[str, dict]]:
    arms = ["C_solver", "A_pure", "B_rules"]
    out: dict[str, dict[str, dict]] = {}
    for arm in arms:
        passes: list[bool] = []
        elapsed: list[float] = []
        prompt = completion = 0
        agreement = 0
        unknown_pass = unknown_total = conflict_pass = conflict_total = 0
        ok = 0
        for row in rows:
            arm_data = row["arms"][arm]
            evals = [run_eval(run) for run in arm_data.get("runs", []) if run_eval(run)]
            evals = evals or [arm_data.get("evaluate", {})]
            passes.extend(bool(ev.get("passed")) for ev in evals)
            hashes = [run.get("scheduleHash") for run in arm_data.get("runs", []) if run.get("scheduleHash")]
            if hashes and len(set(hashes)) == 1:
                agreement += 1
            if row["id"] in {"C3", "C7"}:
                for ev in evals:
                    unknown_total += 1
                    if ev.get("checked", {}).get("R6", {}).get("pass"):
                        unknown_pass += 1
            if row["id"] in conflict_ids:
                for ev in evals:
                    conflict_total += 1
                    if ev.get("checked", {}).get("R9", {}).get("pass"):
                        conflict_pass += 1
            for run in arm_data.get("runs", []):
                if run.get("status") == "ok":
                    ok += 1
                    elapsed.append(run.get("elapsedMs") or 0)
                    usage = run.get("usage") or {}
                    prompt += int(usage.get("promptTokens", 0) or 0)
                    completion += int(usage.get("completionTokens", 0) or 0)
        out[arm] = {
            "pass_rounds": sum(passes),
            "total_rounds": len(passes),
            "case_avg": round(sum(passes) / len(passes) * len(rows), 1) if passes else 0,
            "ok": ok,
            "agreement": f"{agreement}/{len(rows)}",
            "unknown": f"{unknown_pass}/{unknown_total}",
            "conflict": f"{conflict_pass}/{conflict_total}",
            "avg_ms": round(statistics.mean(elapsed), 1) if elapsed else None,
            "prompt": prompt,
            "completion": completion,
        }
    return out


def arm_case_summary(arm_data: dict) -> dict:
    runs = arm_data.get("runs", [])
    use_arm_evaluate = bool(arm_data.get("evaluate")) and not any(run.get("evaluation") for run in runs)
    if use_arm_evaluate:
        return {
            "pass": bool(arm_data["evaluate"].get("passed")),
            "pass_text": "通过" if arm_data["evaluate"].get("passed") else "未通过",
            "runs": 1, "ok": 1, "avg_ms": None, "prompt": 0, "completion": 0,
        }
    passes, elapsed = [], []
    ok = prompt = completion = 0
    for run in runs:
        if run.get("status") == "ok":
            ok += 1
            elapsed.append(run.get("elapsedMs") or 0)
            usage = run.get("usage") or {}
            prompt += int(usage.get("promptTokens", 0) or 0)
            completion += int(usage.get("completionTokens", 0) or 0)
        passes.append(bool(run_eval(run).get("passed")))
    total = len(passes)
    return {
        "pass": sum(passes),
        "pass_text": f"{sum(passes)}/{total}",
        "runs": total, "ok": ok,
        "avg_ms": round(statistics.mean(elapsed), 1) if elapsed else None,
        "prompt": prompt, "completion": completion,
    }


def read_csv(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def main() -> int:
    data = json.loads(SOURCE.read_text(encoding="utf-8"))
    meta = data["meta"]
    rows = data["rows"]
    all_agg = summarize(rows, {"C1", "C2", "C9", "C10"})
    rows_no_c1 = [r for r in rows if r["id"] != "C1"]
    no_c1_agg = summarize(rows_no_c1, {"C2", "C9", "C10"})

    audit_rows = read_csv(AUDIT_CSV)
    audit: dict[str, dict[str, int]] = {}
    for arm in ["A_pure", "B_rules"]:
        ar = [r for r in audit_rows if r["arm"] == arm]
        audit[arm] = {
            "strict": sum(r["strict_pass"] == "True" for r in ar),
            "semantic": sum(r["semantic_pass"] == "True" for r in ar),
            "mismatch": sum(r["classification"] == "code_mismatch" for r in ar),
            "semantic_error": sum(r["classification"] == "semantic_error" for r in ar),
        }

    cost_rows = [r for r in read_csv(COST_CSV) if r["dataset"] == "main"]
    cost_by_arm = {r["arm"]: r for r in cost_rows}
    main_off = sum(float(r["offpeak_cny"]) for r in cost_rows)
    main_peak = sum(float(r["peak_cny"]) for r in cost_rows)

    c1p_files = sorted(C1P_DIR.glob("c1-prime-*.json"))
    c1p = json.loads(c1p_files[-1].read_text(encoding="utf-8")) if c1p_files else None
    c1p_rows = read_csv(C1P_DIR / "c1-prime-latest.csv")
    if c1p:
        latest_csv = sorted(C1P_DIR.glob("c1-prime-*.csv"))[-1]
        c1p_rows = read_csv(latest_csv)

    case_rows = []
    for row in rows:
        summaries = {arm: arm_case_summary(row["arms"][arm]) for arm in all_agg}
        case_rows.append({
            "case": row["id"], "title": row["title"],
            "solver": summaries["C_solver"]["pass_text"],
            "A": summaries["A_pure"]["pass_text"], "B": summaries["B_rules"]["pass_text"],
            "A_avg_ms": summaries["A_pure"]["avg_ms"], "B_avg_ms": summaries["B_rules"]["avg_ms"],
            "A_prompt": summaries["A_pure"]["prompt"], "A_completion": summaries["A_pure"]["completion"],
            "B_prompt": summaries["B_rules"]["prompt"], "B_completion": summaries["B_rules"]["completion"],
        })

    md = RUN_DIR / "summary-v3-ab-five-repeat.md"
    csv_path = RUN_DIR / "summary-v3-ab-five-repeat.csv"

    def token_row(arm: str) -> str:
        agg = all_agg[arm]
        if arm == "C_solver":
            return "0 / 0"
        total = agg["prompt"] + agg["completion"]
        return f"{agg['prompt']} / {agg['completion']}（约 {round(total / agg['total_rounds'])} token/次）"

    lines = [
        "# V24 十道难题三臂五重复汇总",
        "",
        f"- 报告版本：{meta.get('versionLabel')}",
        f"- 生成时间：{meta.get('generatedAt')}",
        f"- 模型：{meta.get('model') or '未运行'}；温度：{meta.get('temperature')}；每用例重复：{meta.get('runs')} 次",
        "- 原始证据：`hardcase-20261220-214723.json`、`.md`、`.csv`。",
        "",
        "## 主口径（10 题）",
        "",
        "| 指标 | C solver | A pure | B rules |",
        "|---|---:|---:|---:|",
        f"| 通过轮次 | {all_agg['C_solver']['pass_rounds']}/{all_agg['C_solver']['total_rounds']} | {all_agg['A_pure']['pass_rounds']}/{all_agg['A_pure']['total_rounds']} | {all_agg['B_rules']['pass_rounds']}/{all_agg['B_rules']['total_rounds']} |",
        f"| 折算通过用例 | {all_agg['C_solver']['case_avg']}/10 | {all_agg['A_pure']['case_avg']}/10 | {all_agg['B_rules']['case_avg']}/10 |",
        f"| 5 次一致率 | — | {all_agg['A_pure']['agreement']} | {all_agg['B_rules']['agreement']} |",
        f"| 缺数据不编造（C3/C7） | {all_agg['C_solver']['unknown']} | {all_agg['A_pure']['unknown']} | {all_agg['B_rules']['unknown']} |",
        f"| 冲突正确报出（C1/C2/C9/C10） | {all_agg['C_solver']['conflict']} | {all_agg['A_pure']['conflict']} | {all_agg['B_rules']['conflict']} |",
        f"| 平均耗时 | {all_agg['C_solver']['avg_ms']} ms | {all_agg['A_pure']['avg_ms']} ms | {all_agg['B_rules']['avg_ms']} ms |",
        f"| Token（prompt/completion） | 0 / 0 | {token_row('A_pure')} | {token_row('B_rules')} |",
        "",
        "## 排除 C1 后（C1 为原样本未触发预算条件）",
        "",
        "| 指标 | C solver | A pure | B rules |",
        "|---|---:|---:|---:|",
        f"| 通过轮次 | {no_c1_agg['C_solver']['pass_rounds']}/{no_c1_agg['C_solver']['total_rounds']} | {no_c1_agg['A_pure']['pass_rounds']}/{no_c1_agg['A_pure']['total_rounds']} | {no_c1_agg['B_rules']['pass_rounds']}/{no_c1_agg['B_rules']['total_rounds']} |",
        f"| 通过率 | {round(no_c1_agg['C_solver']['pass_rounds']/no_c1_agg['C_solver']['total_rounds']*100)}% | {round(no_c1_agg['A_pure']['pass_rounds']/no_c1_agg['A_pure']['total_rounds']*100)}% | {round(no_c1_agg['B_rules']['pass_rounds']/no_c1_agg['B_rules']['total_rounds']*100)}% |",
        f"| 冲突正确报出（C2/C9/C10） | {no_c1_agg['C_solver']['conflict']} | {no_c1_agg['A_pure']['conflict']} | {no_c1_agg['B_rules']['conflict']} |",
        "",
        "## C4/C9/C10 双档冲突审计",
        "",
        "| 臂别 | 严格档（码名一致） | 语义档（识别问题即可） | 码名不符 | 语义错误 |",
        "|---|---:|---:|---:|---:|",
        f"| A pure | {audit['A_pure']['strict']}/15 | {audit['A_pure']['semantic']}/15 | {audit['A_pure']['mismatch']}/15 | {audit['A_pure']['semantic_error']}/15 |",
        f"| B rules | {audit['B_rules']['strict']}/15 | {audit['B_rules']['semantic']}/15 | {audit['B_rules']['mismatch']}/15 | {audit['B_rules']['semantic_error']}/15 |",
        "",
        "## C1′ 校准版（每日 4 小时上限）",
        "",
        "| 臂别 | 严格档 | 语义档 | 说明 |",
        "|---|---:|---:|---|",
    ]
    for r in c1p_rows:
        lines.append(f"| {r['arm']} | {r['strict']}/{r['total']} | {r['semantic']}/{r['total']} | {r['note']} |")

    lines += [
        "",
        "## Token 与刊例成本估算",
        "",
        f"- 主样本 100 次 LLM 调用：按 DeepSeek 官方 Flash 刊例估算，空闲约 **{main_off:.4f} 元**，高峰约 **{main_peak:.4f} 元**；代理实际账单未导出，不写实际付费金额。",
        f"- A pure 单次约 {round((all_agg['A_pure']['prompt']+all_agg['A_pure']['completion'])/50)} token；B rules 单次约 {round((all_agg['B_rules']['prompt']+all_agg['B_rules']['completion'])/50)} token。",
        "",
        "## 分用例结果",
        "",
        "| 用例 | C solver | A pure | B rules | A 平均耗时(ms) | B 平均耗时(ms) |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for c in case_rows:
        lines.append(f"| {c['case']} {c['title']} | {c['solver']} | {c['A']} | {c['B']} | {c['A_avg_ms']} | {c['B_avg_ms']} |")

    lines += [
        "",
        "## 口径与限制",
        "",
        "- 10 道难题由开发者构造，规则、候选字段和离线距离矩阵均为样本；结果只反映本轮样本，不能外推为通用 LLM 能力排序。",
        "- solver 为离线内存矩阵计算，不含网络、LLM、Dify 与前端渲染；LLM 耗时包含模型推理与网络往返。",
        "- 成本为官方刊例估算；未取得代理账单前不写实际付费金额。",
        "- 原 C1 样本估算负载未达到每日 8 小时预算上限；C1′ 已改为每日 4 小时超载样本，两组记录分别保留。",
    ]
    md.write_text("\n".join(lines) + "\n", encoding="utf-8")

    with csv_path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(case_rows[0].keys()))
        writer.writeheader()
        writer.writerows(case_rows)

    print(json.dumps({"markdown": str(md), "csv": str(csv_path), "all": all_agg, "no_c1": no_c1_agg, "audit": audit}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
