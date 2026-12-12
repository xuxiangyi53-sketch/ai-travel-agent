#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
跑完 run_batch.py 之后：
  checks.csv       机器能自动判的几项（有正文/天数标记数/含交通/住宿/价格/是否拒答）
  judge_inputs.csv 给裁判的精简输入（ID + 需求 + AI 方案正文）

用法：python3 check_outputs.py
"""
import csv
import os
import re
from pathlib import Path

RESULTS = "results.csv"
TEMPLATE = os.environ.get("EVAL_XLSX", "旅行工作流评测模板_定制版.xlsx")
CHECKS = "checks.csv"
JUDGE = "judge_inputs.csv"

DAY_PAT = re.compile(r"(?:^|\n)\s*(?:#+\s*)?(?:\*{0,2})(?:Day\s*\d+|第\s*[0-9一二三四五六七八九十]+\s*天|D\s*\d+)", re.I)
TRAFFIC_PAT = re.compile(r"高铁|动车|航班|机票|车次|火车|飞机|动车组")
STAY_PAT = re.compile(r"酒店|民宿|客栈|青旅|宾馆|住宿")
PRICE_PAT = re.compile(r"[¥￥]\s*\d|\d+\s*元")
GIVEUP_PAT = re.compile(r"查不到|没有找到|不存在|无法满足|预算不足|建议|替代|不确定")


def load_prompts():
    try:
        import openpyxl
        wb = openpyxl.load_workbook(TEMPLATE, read_only=True, data_only=True)
        try:
            rows = list(wb["测试集"].iter_rows(values_only=True))
        finally:
            wb.close()
    except Exception:  # noqa: BLE001
        return {}
    if not rows:
        return {}
    header = [str(c).strip() if c is not None else "" for c in rows[0]]
    if "ID" not in header or "用户输入" not in header:
        return {}
    i_id, i_p = header.index("ID"), header.index("用户输入")
    return {str(r[i_id]).strip(): (r[i_p] or "") for r in rows[1:] if r and r[i_id]}


def latest_rows():
    if not Path(RESULTS).exists():
        raise SystemExit(f"没找到 {RESULTS}，先跑 run_batch.py")
    rows = {}
    with open(RESULTS, newline="", encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            rows[row["id"]] = row          # 同一 ID 取最后一次
    return rows


def main():
    rows = latest_rows()
    prompts = load_prompts()
    checks, judges = [], []

    for cid in sorted(rows):
        row = rows[cid]
        path = Path(row.get("output_file") or f"runs/{cid}.txt")
        text = path.read_text(encoding="utf-8") if path.exists() else ""
        days = len(set(DAY_PAT.findall(text)))
        checks.append({
            "ID": cid,
            "状态": row.get("status", ""),
            "耗时(s)": row.get("seconds", ""),
            "正文字数": len(text),
            "有正文": "是" if len(text.strip()) >= 200 else "否",
            "天数标记数": days,
            "含交通": "是" if TRAFFIC_PAT.search(text) else "否",
            "含住宿": "是" if STAY_PAT.search(text) else "否",
            "含价格": "是" if PRICE_PAT.search(text) else "否",
            "有拒答/说明": "是" if GIVEUP_PAT.search(text) else "否",
            "备注": "" if row.get("status") == "succeeded" else row.get("error", "")[:120],
        })
        judges.append({"ID": cid, "需求": prompts.get(cid, ""), "AI方案": text})

    with open(CHECKS, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=list(checks[0].keys()))
        w.writeheader()
        w.writerows(checks)
    with open(JUDGE, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=["ID", "需求", "AI方案"])
        w.writeheader()
        w.writerows(judges)

    bad = [c for c in checks if c["有正文"] == "否"]
    print(f"共 {len(checks)} 条；异常 {len(bad)} 条" + (f"：{'、'.join(c['ID'] for c in bad)}" if bad else ""))
    print(f"已生成 {CHECKS} 与 {JUDGE}")


if __name__ == "__main__":
    main()