#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""LLM 裁判：读 judge_inputs.csv，按模板『裁判Prompt』打分，算与人工的一致率。

用法：
    export JUDGE_API_KEY=sk-xxx
    export JUDGE_BASE_URL=https://api.deepseek.com/v1     # 任意 OpenAI 兼容地址
    export JUDGE_MODEL=deepseek-chat
    python3 judge.py                 # 跑完 judge_results.csv + 一致率
    python3 judge.py --limit 3       # 先试 3 条

也认方舟：不设 JUDGE_* 时回落到 DOUBAO_API_KEY + https://ark.cn-beijing.volces.com/api/v3，
此时必须再给 JUDGE_MODEL（方舟的 endpoint 或模型名）。
"""
import csv
import json
import os
import re
import sys
import time
from pathlib import Path

import openpyxl
import requests

INPUTS = "judge_inputs.csv"
TEMPLATE = os.environ.get("EVAL_XLSX", "旅行工作流评测模板_定制版.xlsx")
OUT = "judge_results.csv"
DIMS = [("事实准确", "事实准确"), ("约束遵守", "约束遵守"), ("可执行性", "可执行性"),
        ("信息完整", "信息完整"), ("表达与格式", "表达与格式")]
MAX_RETRY = 3


def cfg():
    key = os.environ.get("JUDGE_API_KEY", "").strip()
    base = os.environ.get("JUDGE_BASE_URL", "").strip().rstrip("/")
    model = os.environ.get("JUDGE_MODEL", "").strip()
    if not key:
        for p in (Path("../.env"), Path(".env"), Path(os.path.expanduser("~/dev/food_web/.env"))):
            if p.exists():
                for line in p.read_text(encoding="utf-8").splitlines():
                    if line.startswith("DOUBAO_API_KEY="):
                        key = line.split("=", 1)[1].strip().strip('"').strip("'")
                if key:
                    break
        base = base or os.environ.get("DOUBAO_BASE_URL", "https://ark.cn-beijing.volces.com/api/v3")
    base = base or "https://api.deepseek.com/v1"
    if not model:
        sys.exit("缺 JUDGE_MODEL：export JUDGE_MODEL=<模型名或方舟 endpoint id>")
    return key, base, model


def judge_prompt():
    wb = openpyxl.load_workbook(TEMPLATE, read_only=True, data_only=True)
    try:
        txt = wb["裁判Prompt"]["A1"].value or ""
    finally:
        wb.close()
    if not txt.strip():
        sys.exit("模板『裁判Prompt』A1 是空的")
    return txt


PROMPT = judge_prompt()


def build_messages(req, ans):
    user = (PROMPT.replace("{{需求}}", req or "（空）")
                  .replace("{{AI方案}}", ans or "（空）")
                  .replace("{{需求}}", req or "（空）"))
    return [{"role": "user", "content": user}]


def parse(text):
    m = re.search(r"\{[\s\S]*\}", text)
    if not m:
        return None
    raw = m.group(0)
    for candidate in (raw, raw.replace("，", ",").replace("：", ":")):
        try:
            data = json.loads(candidate)
        except json.JSONDecodeError:
            continue
        scores = {}
        for name, _ in DIMS:
            v = (data.get(name) or {}).get("分数")
            if isinstance(v, str) and v.isdigit():
                v = int(v)
            if not isinstance(v, int) or not 1 <= v <= 3:
                return None
            scores[name] = v
        return scores, data
    return None


def call(key, base, model, req, ans):
    payload = {"model": model, "messages": build_messages(req, ans), "temperature": 0}
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    last = ""
    for attempt in range(1, MAX_RETRY + 1):
        try:
            r = requests.post(f"{base}/chat/completions", headers=headers, json=payload, timeout=180)
            if r.status_code == 200:
                txt = r.json()["choices"][0]["message"]["content"]
                got = parse(txt)
                if got:
                    return got
                last = "返回不是合法 JSON：" + txt[:200]
            elif r.status_code in (429, 500, 502, 503) and attempt < MAX_RETRY:
                time.sleep(20 * attempt)
                continue
            else:
                last = f"HTTP {r.status_code}: {r.text[:200]}"
        except Exception as e:  # noqa: BLE001
            last = f"{type(e).__name__}: {e}"
            time.sleep(5 * attempt)
    print(f"    裁判失败：{last}")
    return None


def manual_scores():
    wb = openpyxl.load_workbook(TEMPLATE, read_only=True, data_only=True)
    try:
        rows = list(wb["人工打分"].iter_rows(values_only=True))
    finally:
        wb.close()
    out = {}
    for r in rows[1:]:
        if not r or not r[0]:
            continue
        cid = str(r[0]).strip()
        if re.fullmatch(r"T\d{2}", cid):
            out[cid] = {"事实准确": r[1], "约束遵守": r[2], "可执行性": r[3],
                        "信息完整": r[4], "表达与格式": r[5]}
    return out


def main():
    limit = None
    if "--limit" in sys.argv:
        limit = int(sys.argv[sys.argv.index("--limit") + 1])
    key, base, model = cfg()
    rows = list(csv.DictReader(open(INPUTS, encoding="utf-8-sig")))
    if limit:
        rows = rows[:limit]
    print(f"裁判模型 {model} @ {base}，共 {len(rows)} 条\n")

    out_rows = []
    for n, row in enumerate(rows, 1):
        cid = row["ID"]
        got = call(key, base, model, row["需求"], row["AI方案"])
        if not got:
            out_rows.append({"ID": cid, "状态": "失败", **{d: "" for d, _ in DIMS}, "总分": "", "理由": ""})
            continue
        scores, data = got
        reasons = "；".join(f"{d}:{(data.get(d) or {}).get('理由','')}" for d, _ in DIMS)
        out_rows.append({"ID": cid, "状态": "ok", **scores,
                         "总分": sum(scores.values()), "理由": reasons})
        print(f"[{n}/{len(rows)}] {cid} {sum(scores.values())}/15", flush=True)

    fields = ["ID", "状态"] + [d for d, _ in DIMS] + ["总分", "理由"]
    with open(OUT, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(out_rows)

    man = manual_scores()
    pairs = [(r, man[r["ID"]]) for r in out_rows if r["状态"] == "ok" and r["ID"] in man]
    if not pairs:
        print("没有可对比的人工分")
        return
    print(f"\n—— 与人工打分对比（{len(pairs)} 条）——")
    agree_all = 0
    within_all = 0
    high_agree = 0
    for d, _ in DIMS:
        exact = sum(1 for j, m in pairs if j[d] == m[d])
        within = sum(1 for j, m in pairs if abs(j[d] - m[d]) <= 1)
        print(f"{d}: 完全一致 {exact}/{len(pairs)}（{exact/len(pairs)*100:.0f}%）, ±1 一致 {within}/{len(pairs)}")
        agree_all += exact
        within_all += within
    for j, m in pairs:
        jp = sum(j[d] for d, _ in DIMS) >= 11
        mp = sum(m[d] for d, _ in DIMS) >= 11
        high_agree += (jp == mp)
    total = len(pairs) * len(DIMS)
    print(f"\n单维度合计：完全一致 {agree_all}/{total}（{agree_all/total*100:.1f}%），±1 一致 {within_all/total}（{within_all/total*100:.1f}%）")
    print(f"通过/不通过判定一致：{high_agree}/{len(pairs)}（{high_agree/len(pairs)*100:.1f}%）")
    print(f"\n已生成 {OUT}")


if __name__ == "__main__":
    main()