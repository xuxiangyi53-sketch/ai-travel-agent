#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""裁判 v2：带「取回数据」的复评，算与人工的一致率，并按开发集/验证集分开报。

与 judge.py 的区别：
- 输入是 judge_inputs_v2.csv（多一列「取回数据」，由 build_judge_inputs_v2.py 生成）
- 提示词读 dify_prompt/judge_prompt_v2.txt（口径改动只有一条：与取回数据一致即视为已核实）
- 结果分 T01–T20（开发集，用来改裁判）与 T21–T30（验证集，只测一次）两组报一致率

用法：
    export JUDGE_API_KEY=sk-xxx JUDGE_BASE_URL=https://api.deepseek.com/v1 JUDGE_MODEL=deepseek-chat
    python3 judge_v2.py            # 全量
    python3 judge_v2.py --limit 3  # 试跑
"""
import csv
import json
import os
import re
import sys
from pathlib import Path

import openpyxl
import requests

HERE = Path(__file__).resolve().parent
INPUTS = HERE / "judge_inputs_v2.csv"
PROMPT_V2 = HERE / "dify_prompt" / "judge_prompt_v2.txt"
PROMPT_V1 = HERE / "dify_prompt" / "judge_prompt_v1.txt"
TEMPLATE = Path(os.environ.get("EVAL_XLSX", HERE / "旅行工作流评测模板_定制版.xlsx"))
OUT = HERE / "judge_results_v2.csv"
VERSION = "v2"
DIMS = ["事实准确", "约束遵守", "可执行性", "信息完整", "表达与格式"]
DEBUG = [f"T{i:02d}" for i in range(1, 21)]
VAL = [f"T{i:02d}" for i in range(21, 31)]


def cfg():
    key = os.environ.get("JUDGE_API_KEY", "").strip()
    base = os.environ.get("JUDGE_BASE_URL", "").strip().rstrip("/")
    model = os.environ.get("JUDGE_MODEL", "").strip()
    if not key or not base or not model:
        for p in (HERE / ".env", HERE.parent / ".env", Path.home() / "dev/food_web/.env"):
            if not p.exists():
                continue
            for line in p.read_text(encoding="utf-8").splitlines():
                if "=" not in line or line.strip().startswith("#"):
                    continue
                k, v = line.split("=", 1)
                k, v = k.strip(), v.strip().strip('"').strip("'")
                if k == "JUDGE_API_KEY" and not key:
                    key = v
                elif k == "JUDGE_BASE_URL" and not base:
                    base = v.rstrip("/")
                elif k == "JUDGE_MODEL" and not model:
                    model = v
    if not (key and base and model):
        sys.exit("缺少裁判模型配置：需要 JUDGE_API_KEY / JUDGE_BASE_URL / JUDGE_MODEL"
                 "（任意 OpenAI 兼容接口；写在 .env 或环境变量里）")
    return key, base, model


def call(key, base, model, row, retry=3, version="v2"):
    prompt = (PROMPT_V2 if version == "v2" else PROMPT_V1).read_text(encoding="utf-8")
    user = (prompt.replace("{{需求}}", row.get("需求") or "（空）")
                  .replace("{{AI方案}}", row.get("AI方案") or "（空）")
                  .replace("{{取回数据}}", row.get("取回数据") or "（空）"))
    body = {"model": model, "messages": [{"role": "user", "content": user}],
            "temperature": 0.1, "max_tokens": 5000}
    for i in range(retry):
        try:
            r = requests.post(base + "/chat/completions", json=body, timeout=120,
                              headers={"Authorization": f"Bearer {key}"})
            if r.status_code == 200:
                return r.json()["choices"][0]["message"]["content"]
            if r.status_code in (429, 500, 502, 503):
                __import__("time").sleep(5 * (i + 1))
                continue
            raise RuntimeError(f"HTTP {r.status_code}: {r.text[:200]}")
        except requests.RequestException as e:
            if i == retry - 1:
                raise
            __import__("time").sleep(3 * (i + 1))
    raise RuntimeError("重试耗尽")


def parse(text):
    text = text or ""
    # v1 模板的输出是 [{理由, 分数} × 5]，按维度顺序映射
    for blk in re.findall(r"\[\s*\{.*?\}\s*\]", text, re.S):
        try:
            arr = json.loads(blk)
        except Exception:
            continue
        if isinstance(arr, list) and len(arr) == len(DIMS) and all(
                isinstance(x, dict) and "分数" in x for x in arr):
            d = {k: int(arr[i]["分数"]) for i, k in enumerate(DIMS)}
            d["通过"] = sum(d.values()) >= 11
            d["主要问题"] = (arr[0].get("理由") or "")[:40]
            return d
    # 模型可能把 JSON 写在推理后面，优先取最后一个花括号块
    blocks = re.findall(r"\{[^{}]*\}", text, re.S)
    for blk in reversed(blocks):
        try:
            d = json.loads(blk)
        except Exception:
            continue
        if all(k in d for k in DIMS):
            return d
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return None
    try:
        d = json.loads(m.group(0))
    except Exception:
        return None
    if not all(k in d for k in DIMS):
        return None
    return d


def manual():
    wb = openpyxl.load_workbook(TEMPLATE, read_only=True, data_only=True)
    try:
        rows = list(wb["人工打分"].iter_rows(values_only=True))
    finally:
        wb.close()
    head = [str(c).strip() if c is not None else "" for c in rows[0]]
    idx = {name: head.index(name) for name in DIMS if name in head}
    out = {}
    for r in rows[1:]:
        if not r or not r[0]:
            continue
        tid = str(r[0]).strip()
        if not re.match(r"^T\d+$", tid):
            continue
        scores = {k: r[i] for k, i in idx.items() if r[i] is not None}
        if len(scores) < len(DIMS):
            continue
        total = sum(scores.values())
        out[tid] = {"dims": scores, "total": total, "pass": total >= 11}
    return out


def kappa(a_pass, b_pass):
    n = len(a_pass)
    if not n:
        return float("nan")
    agree = sum(1 for x, y in zip(a_pass, b_pass) if x == y) / n
    pa = sum(a_pass) / n
    pb = sum(b_pass) / n
    pe = pa * pb + (1 - pa) * (1 - pb)
    return (agree - pe) / (1 - pe) if pe < 1 else float("nan")


def stats(ids, judged, human):
    pairs = [i for i in ids if i in judged and i in human]
    if not pairs:
        return None
    cells = agree = within1 = 0
    for i in pairs:
        for d in DIMS:
            a, b = judged[i]["dims"].get(d), human[i]["dims"].get(d)
            if a is None or b is None:
                continue
            cells += 1
            agree += a == b
            within1 += abs(int(a) - int(b)) <= 1
    jp = [bool(judged[i].get("pass")) for i in pairs]
    hp = [bool(human[i]["pass"]) for i in pairs]
    verdict = sum(1 for x, y in zip(jp, hp) if x == y)
    return {"n": len(pairs), "cells": cells,
            "exact": agree / cells if cells else 0,
            "within1": within1 / cells if cells else 0,
            "verdict": verdict / len(pairs),
            "judge_pass": sum(jp), "human_pass": sum(hp),
            "kappa": kappa(hp, jp)}


def main():
    key, base, model = cfg()
    version = "v1" if "--v1" in sys.argv else "v2"
    inputs = INPUTS if version == "v2" else HERE / "judge_inputs.csv"
    out_path = OUT if version == "v2" else HERE / "judge_results_v1_same.csv"
    rows = list(csv.DictReader(inputs.open(encoding="utf-8-sig")))
    limit = None
    if "--limit" in sys.argv:
        limit = int(sys.argv[sys.argv.index("--limit") + 1])
    if limit:
        rows = rows[:limit]
    if "--ids" in sys.argv:
        want = {x.strip() for x in sys.argv[sys.argv.index("--ids") + 1].split(",") if x.strip()}
        rows = [r for r in rows if r["ID"].strip() in want]

    judged, out_rows = {}, []
    FIELDS = ["ID", *DIMS, "通过", "主要问题", "error"]
    done = set()
    if out_path.exists():
        with out_path.open(encoding="utf-8-sig") as f:
            for row in csv.DictReader(f):
                if row.get("error"):
                    continue
                done.add(row["ID"].strip())
                judged[row["ID"].strip()] = {
                    "dims": {k: int(row[k]) for k in DIMS if row.get(k) not in (None, "")},
                    "pass": str(row.get("通过")).lower() in ("true", "1")}
    if done:
        print(f"续跑：已有 {len(done)} 条")
        rows = [r for r in rows if r["ID"].strip() not in done]
    if not out_path.exists():
        with out_path.open("w", encoding="utf-8-sig", newline="") as f:
            csv.DictWriter(f, fieldnames=FIELDS).writeheader()

    def flush():
        with out_path.open("a", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=FIELDS)
            for row in out_rows:
                w.writerow({k: row.get(k, "") for k in FIELDS})

    for r in rows:
        tid = r["ID"].strip()
        print(f"[{tid}] 评判中…", flush=True)
        try:
            d = parse(call(key, base, model, r, version=version))
        except Exception as e:
            print(f"  ✗ {e}")
            out_rows.append({"ID": tid, "error": str(e)})
            continue
        if not d:
            print("  ✗ 输出无法解析")
            out_rows.append({"ID": tid, "error": "unparsable"})
            continue
        judged[tid] = {"dims": {k: d[k] for k in DIMS},
                       "pass": bool(d.get("通过")) or d.get("通过") is True,
                       "issue": d.get("主要问题", "")}
        out_rows.append({"ID": tid, **{k: d[k] for k in DIMS},
                         "通过": d.get("通过"), "主要问题": d.get("主要问题", "")})
        print(f"  {[d[k] for k in DIMS]} 通过={d.get('通过')}", flush=True)
        flush()
        out_rows = []

    print(f"\n写出 {out_path}")

    human = manual()
    for name, ids in (("开发集 T01–T20", DEBUG), ("验证集 T21–T30", VAL)):
        s = stats(ids, judged, human)
        if not s:
            continue
        print(f"\n{name}（{s['n']} 条）")
        print(f"  单维完全一致 {s['exact']*100:.1f}%   ±1 一致 {s['within1']*100:.1f}%")
        print(f"  通过判定一致 {s['verdict']*100:.1f}%（裁判 {s['judge_pass']} / 人工 {s['human_pass']}）  κ={s['kappa']:.2f}")


if __name__ == "__main__":
    main()