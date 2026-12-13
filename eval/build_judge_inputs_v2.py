#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把「取回数据」并进裁判输入，做 v2 口径。

v1 的问题：裁判只拿到「用户需求 + AI 方案」，看不到工作流取回的高德/美团/天气数据，
没法核实事实，于是把「数据没标来源」统一扣分——「事实准确」维度 30 条里只有 3 条完全一致。

v2：从 outputs/Txx.json 的 cards_json（工作流真实返回并结构化后的卡片）抽一份证据摘要，
作为第四列交给裁判；裁判提示词里写明「与本列一致的事实视为已核实」。

用法:
    python3 build_judge_inputs_v2.py            # 出 judge_inputs_v2.csv
"""
import csv
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT_DIR = Path(__import__("os").environ.get("EVAL_OUTPUTS_DIR", HERE / "outputs"))
SRC = Path(__import__("os").environ.get("EVAL_RESULTS", HERE / "results.csv"))
DST = HERE / "judge_inputs_v2.csv"

MAX_ITEMS = 6          # 每类最多列几条，避免证据比方案还长
MAX_CHARS = 6000       # 单条证据上限


def _items(card):
    return card.get("items") or []


def sights(cards):
    out = []
    for c in cards:
        if c.get("type") == "sights":
            for it in _items(c)[:MAX_ITEMS]:
                out.append({k: it.get(k) for k in ("name", "rating", "cost", "ticket", "price")
                            if it.get(k) not in (None, "", 0)})
    return out


def foods(cards):
    out = []
    for c in cards:
        if c.get("type") == "foods":
            for it in _items(c)[:MAX_ITEMS]:
                out.append({k: it.get(k) for k in ("name", "rating", "cost", "avgPrice")
                            if it.get(k) not in (None, "", 0)})
    return out


def hotels(cards):
    out = []
    for c in cards:
        if c.get("type") == "hotels":
            for it in _items(c)[:MAX_ITEMS]:
                out.append({k: it.get(k) for k in
                            ("name", "stars", "price", "priceNote", "facilities", "tags")
                            if it.get(k) not in (None, "", [], {})})
    return out


def weather(cards):
    for c in cards:
        if c.get("type") == "weather":
            data = c.get("data") or {}
            days = (data.get("days") or [])[:2]
            return {"available": data.get("available"), "source": data.get("source"),
                    "days": [{k: d.get(k) for k in ("date", "text_day", "text_night",
                                                    "temp_max", "temp_min") if d.get(k)}
                             for d in days]}
    return {}


def transport(cards):
    out = []
    for c in cards:
        if c.get("type") in ("transport", "route"):
            data = c.get("data") or {}
            summary = data.get("summary") or c.get("summary") or ""
            counts = c.get("counts") or data.get("counts") or {}
            empty = c.get("empty", data.get("empty"))
            out.append({k: v for k, v in (("summary", summary), ("counts", counts),
                                          ("empty", empty)) if v not in (None, "", {})})
    return out


def evidence(cards_json):
    try:
        data = json.loads(cards_json) if isinstance(cards_json, str) else cards_json
    except Exception:
        return ""
    cards = data.get("cards") or []
    bundle = {
        "行程参数": data.get("trip") or {},
        "景点(含门票)": sights(cards),
        "餐厅(人均)": foods(cards),
        "酒店(价格/设施)": hotels(cards),
        "天气": weather(cards),
        "城际交通": transport(cards),
    }
    text = json.dumps(bundle, ensure_ascii=False)
    if len(text) > MAX_CHARS:
        text = text[:MAX_CHARS] + "…(截断)"
    return text


def needs():
    rows = {}
    with SRC.open(encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            tid = (r.get("id") or "").strip()
            if tid:
                rows[tid] = r
    return rows


def main():
    src_rows = needs()
    out = []
    for path in sorted(OUT_DIR.glob("T*.json")):
        tid = path.stem
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        outs = payload.get("outputs") or {}
        text = outs.get("itinerary_text") or ""
        if not text:
            continue
        row = src_rows.get(tid, {})
        req = row.get("需求") or row.get("user_need") or ""
        out.append({"ID": tid, "需求": req, "AI方案": text,
                    "取回数据": evidence(outs.get("cards_json") or "{}")})

    with DST.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["ID", "需求", "AI方案", "取回数据"])
        w.writeheader()
        w.writerows(out)
    print(f"写出 {DST} 共 {len(out)} 条")
    if out:
        print("示例证据长度:", len(out[0]["取回数据"]))


if __name__ == "__main__":
    main()