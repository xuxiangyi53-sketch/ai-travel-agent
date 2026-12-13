#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
批量跑 Dify 旅行工作流，结果逐条落盘，支持断点续跑。

用法：
    python3 run_batch.py                # 跑全部（已成功的自动跳过）
    python3 run_batch.py T01 T14 T16    # 只跑指定几条
    python3 run_batch.py T01 --dry-run  # 只打印入参，不真调用

Key 来源（按优先级）：环境变量 DIFY_API_KEY → 同目录上一级 .env 里的 DIFY_API_KEY
产出：results.csv、runs/T01.txt
"""
import csv
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

import openpyxl
import requests

BASE_URL = os.environ.get("DIFY_BASE_URL", "https://api.dify.ai/v1").rstrip("/")
TEMPLATE = os.environ.get("EVAL_XLSX", "旅行工作流评测模板_定制版.xlsx")
RESULTS = os.environ.get("EVAL_RESULTS", "results.csv")
RUNS_DIR = Path(os.environ.get("EVAL_RUNS_DIR", "runs"))   # 重跑时用 EVAL_RUNS_DIR=runs_v2，避免覆盖首轮正文
OUTPUTS_DIR = Path(os.environ.get("EVAL_OUTPUTS_DIR", "outputs"))   # 每条用例的完整 outputs（含 cards_json），供 R1–R11 检查用
TIMEOUT = int(os.environ.get("EVAL_TIMEOUT", "900"))
MAX_RETRY = int(os.environ.get("EVAL_MAX_RETRY", "3"))

INPUT_COLUMNS = [
    "origin_city", "destination_city", "start_date", "travel_days",
    "companions", "must_visit", "walking_tolerance", "budget",
    "pace", "need_transport", "transport_scope", "meituan_result",
]

FIELDS = ["id", "status", "seconds", "started_at", "output_chars", "output_file", "error", "need_transport"]


def api_key():
    key = os.environ.get("DIFY_API_KEY", "").strip()
    if key:
        return key
    for p in (Path(".env"), Path("../.env"), Path(os.path.expanduser("~/dev/food_web/.env"))):
        if p.exists():
            for line in p.read_text(encoding="utf-8").splitlines():
                if line.strip().startswith("DIFY_API_KEY="):
                    return line.split("=", 1)[1].strip().strip('"').strip("'")
    return ""


def load_cases():
    wb = openpyxl.load_workbook(TEMPLATE, read_only=True, data_only=True)
    try:
        rows = list(wb["测试集"].iter_rows(values_only=True))
    finally:
        wb.close()
    if not rows:
        sys.exit("模板『测试集』是空的")

    header = [str(c).strip() if c is not None else "" for c in rows[0]]
    idx = {n: i for i, n in enumerate(header)}
    missing = [c for c in ["ID"] + INPUT_COLUMNS if c not in idx]
    if missing:
        sys.exit(f"模板『测试集』缺列：{missing}\n实际表头：{header}")

    cases = []
    for r in rows[1:]:
        if not r or r[idx["ID"]] in (None, ""):
            continue
        case = {"id": str(r[idx["ID"]]).strip()}
        for col in INPUT_COLUMNS:
            v = r[idx[col]] if idx[col] < len(r) else None
            if v is None:
                v = ""
            elif isinstance(v, datetime):
                v = v.strftime("%Y-%m-%d")
            elif isinstance(v, float) and v.is_integer():
                v = int(v)
            case[col] = str(v).strip().replace("\n", " ")      # 全部转字符串
        cases.append(case)
    return cases


def read_done():
    if not Path(RESULTS).exists():
        return set()
    done = set()
    with open(RESULTS, newline="", encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            if row.get("status") == "succeeded":
                done.add(row["id"])
    return done


def append_result(row):
    new = not Path(RESULTS).exists()
    with open(RESULTS, "a", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        if new:
            w.writeheader()
        w.writerow(row)


PREFER_KEYS = ("itinerary_text", "itinerary", "answer", "text", "output", "result")


def pick_output(outputs):
    """优先取行程正文；本工作流正文在 outputs.itinerary_text，cards 只是结构化卡片。"""
    if not outputs:
        return ""
    if isinstance(outputs, str):
        try:
            outputs = json.loads(outputs)
        except json.JSONDecodeError:
            return outputs
    for k in PREFER_KEYS:
        v = outputs.get(k)
        if isinstance(v, str) and len(v.strip()) > 200:
            return v
    best, best_len = "", -1
    for k, v in outputs.items():
        if isinstance(v, str) and len(v) > best_len:
            best, best_len = v, len(v)
    return best or json.dumps(outputs, ensure_ascii=False, indent=2)


def run_stream(headers, payload):
    """流式调用：云版网关对/阻塞模式有 100s 上限，长工作流会 504，流式没有这个问题。"""
    outputs, err = None, ""
    with requests.post(f"{BASE_URL}/workflows/run", headers=headers, json=payload,
                       timeout=TIMEOUT, stream=True) as resp:
        if resp.status_code != 200:
            return resp.status_code, None, resp.text[:400]
        for raw in resp.iter_lines(decode_unicode=True):
            if not raw or not raw.startswith("data:"):
                continue
            chunk = raw[5:].strip()
            if not chunk or chunk == "[DONE]":
                continue
            try:
                evt = json.loads(chunk)
            except json.JSONDecodeError:
                continue
            kind = evt.get("event")
            if kind == "workflow_finished":
                data = evt.get("data") or {}
                if data.get("status") == "failed":
                    err = data.get("error") or "workflow_failed"
                else:
                    outputs = data.get("outputs")
            elif kind in ("workflow_failed", "error"):
                data = evt.get("data") or evt
                err = data.get("error") or data.get("message") or kind
    return 200, outputs, err


def call(case, key, dry_run=False):
    payload = {
        "inputs": {c: case[c] for c in INPUT_COLUMNS},
        "response_mode": "streaming",
        "user": "eval-bot",
    }
    if dry_run:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return "dry-run", 0.0, "", None

    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    last = ""
    for attempt in range(1, MAX_RETRY + 1):
        t0 = time.time()
        try:
            code, outputs, err = run_stream(headers, payload)
            cost = time.time() - t0
            if code == 200:
                if err and not outputs:
                    return "failed", cost, f"工作流失败：{err}", None
                print(f"  outputs 字段：{list((outputs or {}).keys())}")
                body = pick_output(outputs)
                if not body.strip():
                    return "empty", cost, "接口 200 但 outputs 为空", outputs
                return "succeeded", cost, body, outputs
            if code in (429, 500, 502, 503, 504) and attempt < MAX_RETRY:
                wait = 30 * attempt if code == 429 else 10 * attempt
                print(f"  HTTP {code}，{wait}s 后重试（{attempt}/{MAX_RETRY}）")
                time.sleep(wait)
                continue
            return "failed", cost, f"HTTP {code}: {err}", None
        except requests.Timeout:
            last = f"超时（>{TIMEOUT}s）"
            if attempt < MAX_RETRY:
                print(f"  超时，60s 后重试（{attempt}/{MAX_RETRY}）")
                time.sleep(60)
                continue
        except Exception as e:  # noqa: BLE001
            last = f"{type(e).__name__}: {e}"
            if attempt < MAX_RETRY:
                time.sleep(10 * attempt)
                continue
    return "failed", 0.0, last, None


def main():
    ids = [a for a in sys.argv[1:] if not a.startswith("-")]
    dry_run = "--dry-run" in sys.argv
    no_transport = "--no-transport" in sys.argv      # 外部票务接口挂了时临时绕过城际交通

    key = "" if dry_run else api_key()
    if not dry_run and not key:
        sys.exit("没拿到 API Key：export DIFY_API_KEY=app-xxx，或确认 ../.env 里有 DIFY_API_KEY")

    cases = load_cases()
    if ids:
        want = {i.upper() for i in ids}
        cases = [c for c in cases if c["id"].upper() in want]
        if not cases:
            sys.exit(f"模板里没有：{sorted(want)}")

    rerun = "--rerun" in sys.argv
    done = set() if (dry_run or rerun) else read_done()
    todo = [c for c in cases if c["id"] not in done]
    print(f"共 {len(cases)} 条，已完成 {len(cases) - len(todo)}，本轮跑 {len(todo)}\n")

    RUNS_DIR.mkdir(exist_ok=True)
    if no_transport:
        print("（--no-transport：本轮强制 need_transport=不需要）\n")
    for n, case in enumerate(todo, 1):
        print(f"[{n}/{len(todo)}] {case['id']} {case['origin_city']}→{case['destination_city']} "
              f"{case['travel_days']}天", flush=True)
        if no_transport:
            case = {**case, "need_transport": "不需要"}
        status, cost, body, outputs = call(case, key, dry_run)
        if dry_run:
            continue
        out = RUNS_DIR / f"{case['id']}.txt"
        out.write_text(body if status == "succeeded" else f"[{status}] {body}", encoding="utf-8")
        if outputs:
            OUTPUTS_DIR.mkdir(exist_ok=True)
            (OUTPUTS_DIR / f"{case['id']}.json").write_text(
                json.dumps({"outputs": outputs}, ensure_ascii=False), encoding="utf-8")
        append_result({
            "id": case["id"], "status": status, "seconds": round(cost, 1),
            "started_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "output_chars": len(body), "output_file": str(out),
            "error": "" if status == "succeeded" else body[:300].replace("\n", " "),
            "need_transport": case["need_transport"],
        })
        print(f"  {case['id']} {status} {cost:.0f}s {len(body)}字\n", flush=True)

    if not dry_run:
        print(f"完成。{RESULTS} + {RUNS_DIR}/")


if __name__ == "__main__":
    main()