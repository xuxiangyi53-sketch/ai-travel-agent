#!/usr/bin/env python3
"""按官方 Flash 刊例估算 token 成本；中转站实际账单仍以提供方账单为准。"""
from __future__ import annotations

import csv
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUN_DIR = ROOT / "eval" / "v24_hardcase_runs"
MAIN = RUN_DIR / "hardcase-20261220-214723.json"
C1P = RUN_DIR / "c1-prime" / "c1-prime-20261220-220750.json"
OUT_MD = RUN_DIR / "model-cost-estimate.md"
OUT_CSV = RUN_DIR / "model-cost-estimate.csv"

# DeepSeek 官方 Flash 刊例：元/百万 tokens；缓存未命中。
PRICE = {
    "offpeak": {"input": 1.0, "output": 4.0},
    "peak": {"input": 2.0, "output": 8.0},
}
SOURCE = "https://api-docs.deepseek.com/zh-cn/quick_start/pricing/"


def totals(path: Path) -> dict[str, dict[str, int]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    rows = data["rows"] if "rows" in data else [data]
    out: dict[str, dict[str, int]] = {}
    for row in rows:
        for arm, arm_data in row["arms"].items():
            prompt = completion = 0
            for run in arm_data.get("runs", []):
                usage = run.get("usage") or {}
                prompt += int(usage.get("promptTokens", 0) or 0)
                completion += int(usage.get("completionTokens", 0) or 0)
            out.setdefault(arm, {"prompt": 0, "completion": 0})
            out[arm]["prompt"] += prompt
            out[arm]["completion"] += completion
    return out


def cost(prompt: int, completion: int, tier: str) -> float:
    p = PRICE[tier]
    return prompt / 1_000_000 * p["input"] + completion / 1_000_000 * p["output"]


def main() -> None:
    main_totals = totals(MAIN)
    c1p_totals = totals(C1P)
    rows = []
    for label, source in [("main", main_totals), ("c1_prime", c1p_totals)]:
        for arm, tok in source.items():
            runs = 50 if label == "main" and arm != "C_solver" else (1 if arm == "C_solver" else 5)
            off = cost(tok["prompt"], tok["completion"], "offpeak")
            peak = cost(tok["prompt"], tok["completion"], "peak")
            rows.append({
                "dataset": label,
                "arm": arm,
                "prompt": tok["prompt"],
                "completion": tok["completion"],
                "prompt_per_call": round(tok["prompt"] / runs, 1),
                "completion_per_call": round(tok["completion"] / runs, 1),
                "offpeak_cny": round(off, 4),
                "peak_cny": round(peak, 4),
                "offpeak_per_call": round(off / runs, 5),
                "peak_per_call": round(peak / runs, 5),
            })

    with OUT_CSV.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)

    main_off = sum(r["offpeak_cny"] for r in rows if r["dataset"] == "main")
    main_peak = sum(r["peak_cny"] for r in rows if r["dataset"] == "main")
    c1_off = sum(r["offpeak_cny"] for r in rows if r["dataset"] == "c1_prime")
    c1_peak = sum(r["peak_cny"] for r in rows if r["dataset"] == "c1_prime")

    lines = [
        "# 模型 token 成本估算",
        "",
        f"- 价格来源：DeepSeek 官方 Flash 刊例 {SOURCE}",
        "- 计费假设：输入按缓存未命中；未区分缓存命中；中转站端点实际账单可能含加价或折扣，需以提供方账单为准。",
        "- 官方口径：工作日 9:00–12:00、14:00–18:00 为高峰；其余时段及周末/法定节假日为空闲。",
        "",
        "| 数据集 | 臂别 | 输入 token | 输出 token | 空闲估算(元) | 高峰估算(元) | 空闲单次(元) | 高峰单次(元) |",
        "|---|---|---:|---:|---:|---:|---:|---:|",
    ]
    for r in rows:
        lines.append(f"| {r['dataset']} | {r['arm']} | {r['prompt']:,} | {r['completion']:,} | {r['offpeak_cny']:.4f} | {r['peak_cny']:.4f} | {r['offpeak_per_call']:.5f} | {r['peak_per_call']:.5f} |")
    lines += [
        "",
        f"- 主样本 100 次 LLM 调用估算：空闲约 **{main_off:.4f} 元**，高峰约 **{main_peak:.4f} 元**。",
        f"- C1′ 10 次 LLM 调用估算：空闲约 **{c1_off:.4f} 元**，高峰约 **{c1_peak:.4f} 元**。",
        "- 本页只做刊例估算；未取得中转站账单前，PPT 不写实际付费金额。",
    ]
    OUT_MD.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(json.dumps({"markdown": str(OUT_MD), "csv": str(OUT_CSV), "main_off": main_off, "main_peak": main_peak}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
