#!/usr/bin/env python3
"""跑 Dify 旅行工作流固定样本，记录完整规划链路的 LLM token 用量与刊例成本。

注意：这里只能从 Dify 事件读取模型 usage；中转站实际账单、加价/折扣、缓存命中
仍需以中转站或提供方账单为准。本脚本不把刊例估算写成实测付费金额。
"""
from __future__ import annotations

import csv
import json
import os
import time
from pathlib import Path
from typing import Any

import openpyxl
import requests

ROOT = Path(__file__).resolve().parents[1]
ENV_PATH = ROOT / ".env"
XLSX_PATH = ROOT / "eval" / "旅行工作流评测模板_定制版.xlsx"
OUT_DIR = ROOT / "eval" / "v24_workflow_cost_probe"
EVENT_DIR = OUT_DIR / "events"
SUMMARY_CSV = OUT_DIR / "workflow-cost-probe.csv"
SUMMARY_MD = OUT_DIR / "workflow-cost-probe.md"

# DeepSeek 官方 Flash 刊例：元/百万 tokens；输入按缓存未命中。
PRICE = {
    "offpeak": {"input": 1.0, "output": 4.0},
    "peak": {"input": 2.0, "output": 8.0},
}
PRICE_SOURCE = "https://api-docs.deepseek.com/zh-cn/quick_start/pricing/"
LLM_NODE_ID = "travel_plan_llm_v1"
LLM_NODE_TITLE = "整合每日旅行草案"


def load_env() -> dict[str, str]:
    env: dict[str, str] = {}
    if not ENV_PATH.exists():
        return env
    for line in ENV_PATH.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            env[key.strip()] = value.strip().strip('"').strip("'")
    return env


def load_cases(limit: int) -> list[dict[str, Any]]:
    wb = openpyxl.load_workbook(XLSX_PATH, read_only=True, data_only=True)
    ws = wb["测试集"]
    rows = list(ws.iter_rows(values_only=True))
    header = rows[0]
    cases: list[dict[str, Any]] = []
    for row in rows[1 : limit + 1]:
        case = dict(zip(header, row))
        cases.append(case)
    return cases


def build_inputs(case: dict[str, Any]) -> dict[str, Any]:
    return {
        "origin_city": str(case.get("origin_city") or "").strip(),
        "destination_city": str(case.get("destination_city") or "").strip(),
        "start_date": str(case.get("start_date") or "").strip(),
        "travel_days": str(case.get("travel_days") or "").strip(),
        "companions": str(case.get("companions") or "").strip(),
        "must_visit": str(case.get("must_visit") or "").strip(),
        "walking_tolerance": str(case.get("walking_tolerance") or "适中").strip(),
        "budget": str(case.get("budget") or "").strip(),
        "pace": str(case.get("pace") or "适中").strip(),
        "need_transport": str(case.get("need_transport") or "不需要").strip(),
        "transport_scope": str(case.get("transport_scope") or "往返").strip(),
        "meituan_result": "{}",
    }


def extract_llm_usage(events: list[dict[str, Any]]) -> dict[str, Any]:
    for event in events:
        data = event.get("data") or {}
        node_id = data.get("node_id")
        title = data.get("title")
        if node_id == LLM_NODE_ID or title == LLM_NODE_TITLE:
            outputs = data.get("outputs") or {}
            usage = outputs.get("usage") or {}
            if usage:
                return {
                    "prompt_tokens": int(usage.get("prompt_tokens", 0) or 0),
                    "completion_tokens": int(usage.get("completion_tokens", 0) or 0),
                    "total_tokens": int(usage.get("total_tokens", 0) or 0),
                    "llm_latency": usage.get("latency"),
                }
    return {"prompt_tokens": None, "completion_tokens": None, "total_tokens": None, "llm_latency": None}


def cost(prompt: int, completion: int, tier: str) -> float:
    p = PRICE[tier]
    return prompt / 1_000_000 * p["input"] + completion / 1_000_000 * p["output"]


def run_case(case: dict[str, Any], env: dict[str, str], index: int) -> dict[str, Any]:
    base_url = env.get("DIFY_BASE_URL", "").strip().rstrip("/")
    api_key = env.get("TRAVEL_DIFY_API_KEY", "").strip()
    inputs = build_inputs(case)
    started = time.time()

    record: dict[str, Any] = {
        "id": case.get("ID"),
        "type": case.get("类型"),
        "origin": inputs["origin_city"],
        "destination": inputs["destination_city"],
        "start_date": inputs["start_date"],
        "days": inputs["travel_days"],
        "status": "not_started",
        "error": "",
        "elapsed_s": None,
        "workflow_total_tokens": None,
        "workflow_total_steps": None,
        "exceptions_count": None,
        "llm_prompt_tokens": None,
        "llm_completion_tokens": None,
        "llm_total_tokens": None,
        "llm_latency_s": None,
        "offpeak_cny": None,
        "peak_cny": None,
        "workflow_run_id": None,
        "workflow_id": None,
        "output_text_len": 0,
    }

    if not base_url or not api_key:
        record["status"] = "config_missing"
        record["error"] = "DIFY_BASE_URL 或 TRAVEL_DIFY_API_KEY 未配置"
        return record

    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    payload = {"inputs": inputs, "response_mode": "streaming", "user": "workflow-cost-probe"}
    events: list[dict[str, Any]] = []

    try:
        response = requests.post(
            base_url + "/workflows/run",
            headers=headers,
            json=payload,
            timeout=(10, 300),
            stream=True,
        )
        if not response.ok:
            body = response.text[:500]
            record["status"] = "http_error"
            record["error"] = f"HTTP {response.status_code}: {body}"
            record["elapsed_s"] = round(time.time() - started, 3)
            response.close()
            return record

        for raw_line in response.iter_lines(decode_unicode=True):
            line = str(raw_line or "")
            if not line.startswith("data:"):
                continue
            event_text = line[5:].strip()
            if not event_text or event_text == "[DONE]":
                continue
            try:
                event = json.loads(event_text)
            except json.JSONDecodeError:
                continue
            events.append(event)
            if event.get("event") in ("error", "workflow_failed", "workflow_run_failed"):
                data = event.get("data") or {}
                record["status"] = "workflow_error"
                record["error"] = str(data.get("message") or data.get("error") or event)
            if event.get("event") == "workflow_finished":
                data = event.get("data") or {}
                record["status"] = data.get("status") or "succeeded"
                record["error"] = str(data.get("error") or "")
                record["elapsed_s"] = round(float(data.get("elapsed_time") or 0), 3)
                record["workflow_total_tokens"] = data.get("total_tokens")
                record["workflow_total_steps"] = data.get("total_steps")
                record["exceptions_count"] = data.get("exceptions_count")
                record["workflow_run_id"] = event.get("workflow_run_id") or data.get("id")
                record["workflow_id"] = data.get("workflow_id")
                outputs = data.get("outputs") or {}
                record["output_text_len"] = len(str(outputs.get("itinerary_text") or ""))
                break
        response.close()
    except requests.RequestException as exc:
        record["status"] = "request_error"
        record["error"] = f"{type(exc).__name__}: {exc}"
        record["elapsed_s"] = round(time.time() - started, 3)

    usage = extract_llm_usage(events)
    record["llm_prompt_tokens"] = usage["prompt_tokens"]
    record["llm_completion_tokens"] = usage["completion_tokens"]
    record["llm_total_tokens"] = usage["total_tokens"]
    record["llm_latency_s"] = usage["llm_latency"]

    if record["llm_prompt_tokens"] is not None and record["llm_completion_tokens"] is not None:
        record["offpeak_cny"] = round(
            cost(record["llm_prompt_tokens"], record["llm_completion_tokens"], "offpeak"), 6
        )
        record["peak_cny"] = round(
            cost(record["llm_prompt_tokens"], record["llm_completion_tokens"], "peak"), 6
        )

    EVENT_DIR.mkdir(parents=True, exist_ok=True)
    event_path = EVENT_DIR / f"{index:02d}-{record['id']}.json"
    event_path.write_text(json.dumps(events, ensure_ascii=False, indent=2), encoding="utf-8")
    record["event_file"] = str(event_path.relative_to(ROOT))
    return record


def write_outputs(records: list[dict[str, Any]]) -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    fields = list(records[0].keys()) if records else []
    with SUMMARY_CSV.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(records)

    usable = [r for r in records if r["llm_prompt_tokens"] is not None]
    n = len(usable)
    prompt_sum = sum(r["llm_prompt_tokens"] for r in usable)
    completion_sum = sum(r["llm_completion_tokens"] for r in usable)
    off_sum = sum(r["offpeak_cny"] or 0 for r in usable)
    peak_sum = sum(r["peak_cny"] or 0 for r in usable)

    lines = [
        "# 完整规划工作流 token 成本探测",
        "",
        "- 样本：评测模板前 10 条固定用例；构造样本，不外推为通用用户成本分布。",
        f"- 价格来源：DeepSeek 官方 Flash 刊例 {PRICE_SOURCE}",
        "- 计费假设：输入按缓存未命中；未区分缓存命中；中转站实际账单、加价/折扣未取得。",
        "- 官方口径：工作日 9:00–12:00、14:00–18:00 为高峰；其余时段及周末/法定节假日为空闲。",
        "",
        "| ID | 目的地 | 天数 | 状态 | 输入 token | 输出 token | 总 token | 空闲估算(元) | 高峰估算(元) | 工作流耗时(s) |",
        "|---|---|---:|---|---:|---:|---:|---:|---:|---:|",
    ]
    for r in records:
        lines.append(
            f"| {r['id']} | {r['destination']} | {r['days']} | {r['status']} | "
            f"{r['llm_prompt_tokens'] if r['llm_prompt_tokens'] is not None else '—'} | "
            f"{r['llm_completion_tokens'] if r['llm_completion_tokens'] is not None else '—'} | "
            f"{r['llm_total_tokens'] if r['llm_total_tokens'] is not None else '—'} | "
            f"{r['offpeak_cny'] if r['offpeak_cny'] is not None else '—'} | "
            f"{r['peak_cny'] if r['peak_cny'] is not None else '—'} | "
            f"{r['elapsed_s'] if r['elapsed_s'] is not None else '—'} |"
        )

    if n:
        lines += [
            "",
            f"- 有效样本 {n}/10；平均单次输入 **{prompt_sum / n:.1f}** token，输出 **{completion_sum / n:.1f}** token，合计 **{(prompt_sum + completion_sum) / n:.1f}** token。",
            f"- 平均单次刊例估算：空闲约 **{off_sum / n:.5f} 元**，高峰约 **{peak_sum / n:.5f} 元**。",
            f"- 10 次合计刊例估算：空闲约 **{off_sum:.4f} 元**，高峰约 **{peak_sum:.4f} 元**。",
        ]
    lines += [
        "",
        "- 边界：以上为官方刊例折算；未取得中转站账单前，不写成实际付费金额。",
    ]
    SUMMARY_MD.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    env = load_env()
    cases = load_cases(limit=10)
    records: list[dict[str, Any]] = []
    for index, case in enumerate(cases, start=1):
        record = run_case(case, env, index)
        records.append(record)
        print(json.dumps({k: record[k] for k in ["id", "status", "destination", "llm_prompt_tokens", "llm_completion_tokens", "offpeak_cny", "peak_cny", "elapsed_s"]}, ensure_ascii=False))
    write_outputs(records)
    print(json.dumps({"markdown": str(SUMMARY_MD), "csv": str(SUMMARY_CSV), "records": len(records)}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
