#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""比较两次裁判结果与人工分的一致率，按开发集/验证集分开报。

读 judge_results_v1_same.csv（v1 提示词，不给取回数据）与 judge_results_v2.csv（v2 提示词，给取回数据），
人工分从评测模板的「人工打分」表读。
"""
import ast
import csv
import json
import re
from pathlib import Path

import openpyxl

HERE = Path(__file__).resolve().parent
TEMPLATE = HERE / "旅行工作流评测模板_定制版.xlsx"
DIMS = ["事实准确", "约束遵守", "可执行性", "信息完整", "表达与格式"]
DEBUG = [f"T{i:02d}" for i in range(1, 21)]
VAL = [f"T{i:02d}" for i in range(21, 31)]


def score(v):
    """把 '2' / {'分数': 2} / '{"分数": 2}' 统一成 int，失败返回 None。"""
    if v is None or v == "":
        return None
    if isinstance(v, (int, float)):
        return int(v)
    s = str(v).strip()
    if re.fullmatch(r"\d", s):
        return int(s)
    for parse in (json.loads, ast.literal_eval):
        try:
            d = parse(s)
        except Exception:
            continue
        if isinstance(d, dict) and "分数" in d:
            return int(d["分数"])
    m = re.search(r"['\"]分数['\"]\s*:\s*(\d)", s)
    return int(m.group(1)) if m else None


def load(path):
    out = {}
    with open(path, encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            dims = {}
            for d in DIMS:
                s = score(r.get(d))
                if s is not None:
                    dims[d] = s
            if len(dims) < len(DIMS):
                continue
            out[r["ID"].strip()] = {"dims": dims, "pass": sum(dims.values()) >= 11}
    return out


def human():
    wb = openpyxl.load_workbook(TEMPLATE, read_only=True, data_only=True)
    try:
        rows = list(wb["人工打分"].iter_rows(values_only=True))
    finally:
        wb.close()
    head = [str(c).strip() if c is not None else "" for c in rows[0]]
    idx = {n: head.index(n) for n in DIMS if n in head}
    out = {}
    for r in rows[1:]:
        if not r or not r[0]:
            continue
        tid = str(r[0]).strip()
        if tid not in DEBUG + VAL:
            continue
        # 人工打分表可能是两个评分人各一组列，取第一组
        dims = {}
        for d, i in idx.items():
            if i < len(r) and r[i] is not None:
                dims[d] = int(r[i])
        if len(dims) == len(DIMS):
            out[tid] = {"dims": dims, "pass": sum(dims.values()) >= 11}
    return out


def kappa(a, b):
    n = len(a)
    if not n:
        return float("nan")
    po = sum(1 for x, y in zip(a, b) if x == y) / n
    pa, pb = sum(a) / n, sum(b) / n
    pe = pa * pb + (1 - pa) * (1 - pb)
    return (po - pe) / (1 - pe) if pe < 1 else float("nan")


def report(name, judged, hum, ids):
    pairs = [i for i in ids if i in judged and i in hum]
    if not pairs:
        return f"{name}: 无重叠样本"
    cells = ex = w1 = 0
    fact = 0
    for i in pairs:
        for d in DIMS:
            a, b = judged[i]["dims"][d], hum[i]["dims"][d]
            cells += 1
            ex += a == b
            w1 += abs(a - b) <= 1
            if d == "事实准确":
                fact += a == b
    jp = [judged[i]["pass"] for i in pairs]
    hp = [hum[i]["pass"] for i in pairs]
    verd = sum(1 for x, y in zip(jp, hp) if x == y) / len(pairs)
    return (f"{name}（{len(pairs)} 条）完全一致 {ex/cells*100:.1f}%  "
            f"±1 {w1/cells*100:.1f}%  事实准确完全一致 {fact}/{len(pairs)}  "
            f"通过判定一致 {verd*100:.1f}%（裁判 {sum(jp)} / 人工 {sum(hp)}）  κ={kappa(hp, jp):.2f}")


def main():
    hum = human()
    for tag, path in (("v1 无取回数据", "judge_results_v1_same.csv"),
                      ("v2 带取回数据", "judge_results_v2.csv")):
        p = HERE / path
        if not p.exists():
            continue
        judged = load(p)
        print(f"\n== {tag}（已评 {len(judged)}/30）")
        print("  " + report("开发集 T01–T20", judged, hum, DEBUG))
        print("  " + report("验证集 T21–T30", judged, hum, VAL))


if __name__ == "__main__":
    main()