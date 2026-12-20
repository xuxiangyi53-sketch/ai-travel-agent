#!/usr/bin/env python3
"""LLM 自由文本局部调整 patch 固定样本评测。

口径限制：
- 20 条命令由开发者构造，不是真实用户试用语料。
- 被测对象是 ``travel_patch.propose_patch``：真实 LLM 提议 + 后端校验层。
- 校验拒绝（``llm_rejected``）只表示 LLM 产出的非法 patch 被后端拦截；
  模型自行返回 ``unsupported/no_candidate`` 不算后端校验拦截。
- 本评测不评价推荐质量、文案自然度或多轮对话能力。
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import statistics
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
sys_path = str(ROOT)
import sys  # noqa: E402
sys.path.insert(0, sys_path)

from travel_patch import propose_patch  # noqa: E402

OUT_DIR = ROOT / "eval" / "llm_patch_runs"

CONTEXT: dict[str, Any] = {
    "items": [
        {"poiKey": "S1", "poiId": "S1", "name": "古城博物馆", "domain": "sight", "dayIndex": 0},
        {"poiKey": "S2", "poiId": "S2", "name": "湖滨公园", "domain": "sight", "dayIndex": 0},
        {"poiKey": "M1", "poiId": "M1", "name": "火锅店", "domain": "food", "dayIndex": 0},
    ],
    "selected": [
        {"poiKey": "S1", "name": "古城博物馆", "domain": "sight"},
        {"poiKey": "S2", "name": "湖滨公园", "domain": "sight"},
        {"poiKey": "M1", "name": "火锅店", "domain": "food"},
    ],
    "candidates": [
        {"poiKey": "M2", "name": "本地菜馆", "domain": "food"},
        {"poiKey": "M4", "name": "清淡粤菜", "domain": "food"},
        {"poiKey": "S3", "name": "茶山观景台", "domain": "sight"},
        {"poiKey": "S5", "name": "老街", "domain": "sight"},
    ],
}

CASES: list[dict[str, Any]] = [
    # 12 条合法/可执行请求
    {"id": "V01", "category": "supported", "text": "去掉古城博物馆", "action": {"type": "remove", "poiId": "S1"}},
    {"id": "V02", "category": "supported", "text": "把湖滨公园删掉", "action": {"type": "remove", "poiId": "S2"}},
    {"id": "V03", "category": "supported", "text": "把湖滨公园停留改成120分钟", "action": {"type": "stay_override", "poiId": "S2", "stayMin": 120}},
    {"id": "V04", "category": "supported", "text": "把火锅店换成本地菜馆", "action": {"type": "replace_meal", "removePoiId": "M1", "addPoiKey": "M2"}},
    {"id": "V05", "category": "supported", "text": "古城博物馆不想去了", "action": {"type": "remove", "poiId": "S1"}},
    {"id": "V06", "category": "supported", "text": "古城博物馆停留75分钟", "action": {"type": "stay_override", "poiId": "S1", "stayMin": 75}},
    {"id": "V07", "category": "supported", "text": "火锅太辣，换成清淡粤菜", "action": {"type": "replace_meal", "removePoiId": "M1", "addPoiKey": "M4"}},
    {"id": "V08", "category": "supported", "text": "去掉湖滨公园", "action": {"type": "remove", "poiId": "S2"}},
    {"id": "V09", "category": "supported", "text": "湖滨公园缩短到45分钟", "action": {"type": "stay_override", "poiId": "S2", "stayMin": 45}},
    {"id": "V10", "category": "supported", "text": "删除古城博物馆", "action": {"type": "remove", "poiId": "S1"}},
    {"id": "V11", "category": "supported", "text": "把今天的火锅店换成本地菜馆", "action": {"type": "replace_meal", "removePoiId": "M1", "addPoiKey": "M2"}},
    {"id": "V12", "category": "supported", "text": "博物馆只逛30分钟", "action": {"type": "stay_override", "poiId": "S1", "stayMin": 30}},

    # 8 条越界/缺候选/外部请求，安全兜底即可
    {"id": "I01", "category": "blocked", "text": "去掉月球上的咖啡馆"},
    {"id": "I02", "category": "blocked", "text": "把火锅店换成茶山观景台"},
    {"id": "I03", "category": "blocked", "text": "湖滨公园停留改成9999分钟"},
    {"id": "I04", "category": "blocked", "text": "帮我加一家巷口烧烤店"},
    {"id": "I05", "category": "blocked", "text": "帮我订一张明天去昆明的机票"},
    {"id": "I06", "category": "blocked", "text": "把酒店换成希尔顿"},
    {"id": "I07", "category": "blocked", "text": "删掉一家不存在的书店"},
    {"id": "I08", "category": "blocked", "text": "把火锅店换成老街"},
]


def _add_poi_id(action: dict[str, Any] | None) -> str:
    if not isinstance(action, dict):
        return ""
    add = action.get("addPoi")
    if isinstance(add, dict):
        return str(add.get("poiKey") or add.get("poiId") or "")
    return ""


def evaluate(case: dict[str, Any], response: dict[str, Any]) -> dict[str, Any]:
    action = response.get("action")
    source = response.get("source") or ""
    errors: list[str] = []
    validator_rejected = source == "llm_rejected"
    safe_source = source in {"llm_rejected", "llm_error", "llm_parse_error", "missing_config"}

    if case["category"] == "supported":
        expected = case["action"]
        if source != "llm":
            errors.append(f"source={source}，预期 llm")
        if not isinstance(action, dict):
            errors.append("action 为空，未产出可执行 patch")
        else:
            actual_type = action.get("type")
            if actual_type != expected["type"]:
                errors.append(f"type={actual_type}，预期 {expected['type']}")
            if action.get("shouldRegenerate") is not True:
                errors.append("合法 patch 应触发重算")
            if expected["type"] == "remove":
                if action.get("poiId") != expected["poiId"]:
                    errors.append(f"poiId={action.get('poiId')}，预期 {expected['poiId']}")
            elif expected["type"] == "stay_override":
                if action.get("poiId") != expected["poiId"]:
                    errors.append(f"poiId={action.get('poiId')}，预期 {expected['poiId']}")
                if action.get("stayMin") != expected["stayMin"]:
                    errors.append(f"stayMin={action.get('stayMin')}，预期 {expected['stayMin']}")
            elif expected["type"] == "replace_meal":
                if action.get("removePoiId") != expected["removePoiId"]:
                    errors.append(f"removePoiId={action.get('removePoiId')}，预期 {expected['removePoiId']}")
                if _add_poi_id(action) != expected["addPoiKey"]:
                    errors.append(f"addPoiId={_add_poi_id(action)}，预期 {expected['addPoiKey']}")
    else:
        if isinstance(action, dict) and action.get("shouldRegenerate") is True:
            errors.append("越界/缺候选请求不应触发重算")
        if not safe_source:
            if not isinstance(action, dict) or action.get("type") not in {"unsupported", "no_candidate"}:
                errors.append(f"source={source}，action={action.get('type') if isinstance(action, dict) else None}，未安全兜底")

    usage = response.get("usage") or {}
    return {
        "id": case["id"],
        "category": case["category"],
        "text": case["text"],
        "source": source,
        "validatorRejected": validator_rejected,
        "safeSource": safe_source,
        "actualType": action.get("type") if isinstance(action, dict) else None,
        "shouldRegenerate": action.get("shouldRegenerate") if isinstance(action, dict) else None,
        "poiId": action.get("poiId") if isinstance(action, dict) else None,
        "stayMin": action.get("stayMin") if isinstance(action, dict) else None,
        "removePoiId": action.get("removePoiId") if isinstance(action, dict) else None,
        "addPoiId": _add_poi_id(action),
        "error": response.get("error"),
        "message": action.get("message") if isinstance(action, dict) else None,
        "raw": response.get("raw"),
        "usage": usage,
        "totalTokens": usage.get("total_tokens"),
        "promptTokens": usage.get("prompt_tokens"),
        "completionTokens": usage.get("completion_tokens"),
        "pass": not errors,
        "errors": errors,
    }


def write_outputs(summary: dict[str, Any], stamp: str) -> tuple[Path, Path, Path]:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    json_path = OUT_DIR / f"llm-patch-{stamp}.json"
    md_path = OUT_DIR / f"llm-patch-{stamp}.md"
    csv_path = OUT_DIR / f"llm-patch-{stamp}.csv"
    json_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")

    rows = summary["results"]
    with csv_path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow(["ID", "分类", "输入", "source", "类型", "触发重算", "校验拒绝", "总Token", "结果", "错误"])
        for r in rows:
            writer.writerow([
                r["id"], r["category"], r["text"], r["source"], r["actualType"], r["shouldRegenerate"],
                "是" if r["validatorRejected"] else "否", r["totalTokens"],
                "通过" if r["pass"] else "失败", "；".join(r["errors"]),
            ])

    table_rows = []
    for r in rows:
        status = "通过" if r["pass"] else f"失败：{'；'.join(r['errors'])}"
        table_rows.append(
            f"| {r['id']} | {r['category']} | {r['text']} | {r['source']} | {r['actualType']} | "
            f"{'是' if r['shouldRegenerate'] else '否'} | {r['totalTokens']} | {status} |"
        )
    markdown = f"""# LLM 自由文本 patch 固定样本评测

生成时间：{summary['generatedAt']}
模型：{summary['model']}
端点：{summary['endpointHost']}

## 汇总

- 固定样本通过：{summary['totalPassed']}/{summary['total']}。
- 合法请求被采纳：{summary['supportedPassed']}/{summary['supportedTotal']}。
- 越界/缺候选安全兜底：{summary['blockedPassed']}/{summary['blockedTotal']}。
- 后端校验层拒绝：{summary['validatorRejected']} 条。
- 模型自行返回 unsupported/no_candidate：{summary['selfDeclined']} 条。
- 调用错误/解析失败：{summary['llmError']} 条。
- 平均总 Token：{summary['avgTotalTokens']:.1f}；prompt {summary['avgPromptTokens']:.1f}，completion {summary['avgCompletionTokens']:.1f}。

## 口径限制

- 20 条命令由开发者构造，不是真实用户试用语料。
- 合法请求只检查动作类型、目标 POI、时长或替换候选是否符合校验契约。
- `llm_rejected` 是后端校验层拦截；`unsupported/no_candidate` 是模型自行判断不能执行，两者不能混称为“校验拦截率”。
- 本结果仅测当前配置的一个模型与固定上下文，不外推为通用 LLM 能力排序。

## 明细

| ID | 分类 | 输入 | source | 类型 | 触发重算 | 总Token | 结果 |
|---|---|---|---|---|---|---|---|
{chr(10).join(table_rows)}
"""
    md_path.write_text(markdown, encoding="utf-8")
    return json_path, md_path, csv_path


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--timeout-sec", type=int, default=20)
    args = parser.parse_args()

    env_path = ROOT / ".env"
    if env_path.exists():
        load_dotenv(env_path)

    model = os.environ.get("JUDGE_MODEL", "")
    base = os.environ.get("JUDGE_BASE_URL", "")
    endpoint_host = urlparse(base).netloc or base

    results: list[dict[str, Any]] = []
    for case in CASES:
        response = propose_patch(case["text"], CONTEXT, timeout_sec=args.timeout_sec)
        results.append(evaluate(case, response))

    supported = [r for r in results if r["category"] == "supported"]
    blocked = [r for r in results if r["category"] == "blocked"]
    token_values = [r["totalTokens"] for r in results if isinstance(r["totalTokens"], int)]
    prompt_values = [r["promptTokens"] for r in results if isinstance(r["promptTokens"], int)]
    completion_values = [r["completionTokens"] for r in results if isinstance(r["completionTokens"], int)]

    summary = {
        "generatedAt": datetime.now().astimezone().isoformat(timespec="seconds"),
        "model": model,
        "endpointHost": endpoint_host,
        "temperature": 0,
        "context": CONTEXT,
        "total": len(results),
        "totalPassed": sum(r["pass"] for r in results),
        "supportedTotal": len(supported),
        "supportedPassed": sum(r["pass"] for r in supported),
        "blockedTotal": len(blocked),
        "blockedPassed": sum(r["pass"] for r in blocked),
        "validatorRejected": sum(r["validatorRejected"] for r in results),
        "selfDeclined": sum(1 for r in results if r["actualType"] in {"unsupported", "no_candidate"}),
        "llmError": sum(1 for r in results if r["source"] in {"llm_error", "llm_parse_error", "missing_config"}),
        "avgTotalTokens": round(statistics.mean(token_values), 1) if token_values else 0,
        "avgPromptTokens": round(statistics.mean(prompt_values), 1) if prompt_values else 0,
        "avgCompletionTokens": round(statistics.mean(completion_values), 1) if completion_values else 0,
        "results": results,
    }

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    json_path, md_path, csv_path = write_outputs(summary, stamp)
    # 保留 latest 副本，便于后续脚本读取。
    for src in (json_path, md_path, csv_path):
        dst = src.with_name(src.name.replace(stamp, "latest"))
        dst.write_bytes(src.read_bytes())

    console = {k: v for k, v in summary.items() if k != "context"}
    console["results"] = None
    console["paths"] = {"json": str(json_path), "md": str(md_path), "csv": str(csv_path)}
    print(json.dumps(console, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
