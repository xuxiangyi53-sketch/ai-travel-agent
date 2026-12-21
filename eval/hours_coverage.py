"""统计演示候选卡片的营业时间覆盖分类。

分类口径：
- complete_all_day：原始文本为 24 小时/全天营业；
- complete_structured：含星期、季节或多段调度，但当前解析器未结构化；
- reference：单段 HH:MM–HH:MM，星期覆盖不完整，仅作参考；
- unknown_missing：没有营业时间；
- unknown_unparsed：跨午夜、多段时段或其他当前规则无法解析的文本。

Deck 三桶口径：complete = complete_all_day + complete_structured；
unknown = unknown_missing + unknown_unparsed。
"""
from __future__ import annotations

import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from solver.hours import parse_reference_hours
from travel_cards_normalize import normalize_cards_json

INPUTS = [
    {
        "path": ROOT / "samples" / "cards_json.json",
        "city": "重庆",
        "tripDates": "2026-12-15 至 2026-12-18",
        "cityBasis": "坐标与地名推断，JSON 未显式填写城市",
    },
    {
        "path": ROOT / "static" / "journey" / "demo_cards.json",
        "city": "成都",
        "tripDates": "2026-12-12 至 2026-12-14",
        "cityBasis": "坐标与地名推断，JSON 未显式填写城市",
    },
]
OUTPUT = ROOT / "eval" / "hours_coverage_summary.json"

_ALL_DAY = re.compile(r"24\s*小时|全天开放|全天候|全天营业", re.I)
_STRUCTURED = re.compile(r"周|星期|礼拜|;|；")


def iter_items(cards: dict) -> list[dict]:
    items: list[dict] = []
    for block in cards.get("cards", []) or []:
        items.extend(block.get("items", []) or [])
    for key in ("sights", "foods", "hotels"):
        block = cards.get(key)
        if isinstance(block, dict):
            items.extend(block.get("items", []) or [])
    return items


def classify(raw: str) -> tuple[str, str | None]:
    text = " ".join(str(raw or "").split()).strip()
    if not text:
        return "unknown_missing", None
    if _ALL_DAY.search(text):
        return "complete_all_day", None
    parsed = parse_reference_hours(text, source="hours_coverage")
    if parsed and parsed.get("kind") == "open_window" and parsed.get("referenceOnly"):
        return "reference", None
    if _STRUCTURED.search(text):
        return "complete_structured", None
    return "unknown_unparsed", parsed.get("unknownReason")


def main() -> None:
    buckets = {
        "complete_all_day": [],
        "complete_structured": [],
        "reference": [],
        "unknown_missing": [],
        "unknown_unparsed": [],
    }
    sources = []
    for source in INPUTS:
        path = source["path"]
        raw = json.loads(path.read_text(encoding="utf-8"))
        cards, _ = normalize_cards_json(raw)
        items = [item for item in iter_items(cards) if item.get("domain") != "hotel"]
        sources.append({
            **{k: v for k, v in source.items() if k != "path"},
            "path": str(path.relative_to(ROOT)),
            "count": len(items),
        })
        for item in items:
            if item.get("domain") == "hotel":
                continue
            raw_hours = str(item.get("openTime") or "").strip()
            bucket, reason = classify(raw_hours)
            buckets[bucket].append({
                "name": item.get("name") or item.get("poiKey"),
                "openTime": raw_hours,
                "reason": reason,
            })

    total = sum(len(v) for v in buckets.values())
    deck = {
        "complete": len(buckets["complete_all_day"]) + len(buckets["complete_structured"]),
        "reference": len(buckets["reference"]),
        "unknown": len(buckets["unknown_missing"]) + len(buckets["unknown_unparsed"]),
    }
    soft_usable = len(buckets["complete_all_day"]) + len(buckets["reference"])
    soft_unknown = len(buckets["complete_structured"]) + len(buckets["unknown_missing"]) + len(buckets["unknown_unparsed"])
    solver_hard_complete = 0
    for source in INPUTS:
        path = source["path"]
        raw = json.loads(path.read_text(encoding="utf-8"))
        cards, _ = normalize_cards_json(raw)
        for item in iter_items(cards):
            if item.get("domain") == "hotel":
                continue
            window = item.get("openWindow") or {}
            segments = window.get("segments") or []
            if any(segment.get("weekdays") for segment in segments):
                solver_hard_complete += 1

    report = {
        "sampleSources": sources,
        "total": total,
        "buckets": {key: len(value) for key, value in buckets.items()},
        "deckBuckets": deck,
        "softUsable": soft_usable,
        "softUnknown": soft_unknown,
        "percent": {
            key: round(value / total * 100, 1) if total else 0.0
            for key, value in deck.items()
        },
        "softPercent": {
            "usable": round(soft_usable / total * 100, 1) if total else 0.0,
            "unknown": round(soft_unknown / total * 100, 1) if total else 0.0,
        },
        "solverHardCompleteWindowCount": solver_hard_complete,
        "solverHardCompletePercent": round(solver_hard_complete / total * 100, 1) if total else 0.0,
        "details": buckets,
    }
    summary = {key: value for key, value in report.items() if key != "details"}
    OUTPUT.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({
        "total": total,
        "deckBuckets": deck,
        "percent": report["percent"],
        "softUsable": soft_usable,
        "softUnknown": soft_unknown,
        "softPercent": report["softPercent"],
        "solverHardCompleteWindowCount": solver_hard_complete,
        "output": str(OUTPUT),
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
