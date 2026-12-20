"""景点游览时段的软偏好。

营业时间由 hours 模块做硬约束；这里处理“夜景更适合晚上、展馆更适合白天”
这类无法仅靠开关门时间表达的体验排序。用户显式安排或必去点仍可覆盖偏好，
结果中以 warning 解释，而不是直接删除地点。
"""
from __future__ import annotations

import re
from typing import Any

NIGHT_RE = re.compile(r"夜景|夜游|夜场|灯光秀|光影秀|夜市|夜景市集|酒吧|livehouse|观景台(?=.*夜)|洪崖洞")
SUNSET_RE = re.compile(r"日落|夕阳|晚霞|黄昏")
SUNRISE_RE = re.compile(r"日出|晨光|朝霞")
INDOOR_DAY_RE = re.compile(
    r"博物馆|纪念馆|美术馆|展览馆|科技馆|规划馆|图书馆|文化馆|艺术馆|海洋馆|水族馆"
)
MORNING_OUTDOOR_RE = re.compile(
    r"公园|湿地|绿道|栈道|步道|森林|森林公园|茶园|茶山|峡谷|瀑布|湖泊|草原|登山|徒步"
)

NIGHT_START = 18 * 3600
NIGHT_END = 21 * 3600 + 30
SUNSET_START = 16 * 3600 + 30 * 60
SUNSET_END = 19 * 3600
SUNRISE_END = 9 * 3600 + 30 * 60
INDOOR_LATE_START = 16 * 3600
OUTDOOR_LATE_START = 16 * 3600 + 30 * 60


def _text(poi: dict[str, Any]) -> str:
    taxonomy = poi.get("taxonomy") if isinstance(poi.get("taxonomy"), dict) else {}
    tags = poi.get("tags") or taxonomy.get("featureTags") or []
    if not isinstance(tags, list):
        tags = [tags]
    parts = [
        poi.get("name"), poi.get("category"), poi.get("primaryCategoryName"),
        poi.get("secondaryCategoryName"), taxonomy.get("primaryCode"),
        taxonomy.get("secondaryCode"), taxonomy.get("primaryName"),
        taxonomy.get("secondaryName"), " ".join(str(x) for x in tags),
    ]
    return " ".join(str(x) for x in parts if x).lower()


def visit_profile(poi: dict[str, Any]) -> dict[str, str] | None:
    if poi.get("kind") != "sight":
        return None

    taxonomy = poi.get("taxonomy") if isinstance(poi.get("taxonomy"), dict) else {}
    primary = str(taxonomy.get("primaryCode") or poi.get("primaryCode") or "")
    secondary = str(taxonomy.get("secondaryCode") or poi.get("secondaryCode") or "")
    text = _text(poi)

    if primary == "night_tour_show" or secondary == "business_night_view" or NIGHT_RE.search(text):
        return {"preference": "night", "label": "夜景/夜游"}
    if SUNSET_RE.search(text):
        return {"preference": "sunset", "label": "日落观景"}
    if SUNRISE_RE.search(text):
        return {"preference": "sunrise", "label": "日出/清晨观景"}
    if INDOOR_DAY_RE.search(text):
        return {"preference": "indoor_day", "label": "室内展馆"}
    if primary in {"nature", "rural_pastoral"} or secondary in {
        "park_greenway", "forest_grassland", "lake_mountain_sea", "canyon_waterfall"
    } or MORNING_OUTDOOR_RE.search(text):
        return {"preference": "daytime_outdoor", "label": "户外自然"}
    return None


def visit_timing_penalty(
    poi: dict[str, Any],
    arrive_sec: int | None,
    leave_sec: int | None,
) -> tuple[int, str | None]:
    """返回排序惩罚分和可展示原因；分数只用于候选排列比较。"""
    profile = visit_profile(poi)
    if not profile or arrive_sec is None:
        return 0, None

    start = int(arrive_sec)
    end = int(leave_sec or start + int(poi.get("stayMin") or 120) * 60)
    kind = profile["preference"]
    label = profile["label"]

    if kind == "night":
        if end <= 16 * 3600 + 30 * 60:
            return 110, f"{label}更适合傍晚后前往，白天的景观和亮灯效果通常较弱。"
        if start < 17 * 3600:
            return 55, f"{label}建议安排在傍晚亮灯前后；当前到店时间偏早。"
        if start > NIGHT_END:
            return 35, f"{label}到店时间偏晚，请确认停止入场和返程交通。"
        return 0, None

    if kind == "sunset":
        if start < 15 * 3600:
            return 65, f"{label}更适合傍晚前到达，当前安排明显偏早。"
        if start > SUNSET_END:
            return 35, f"可能错过{label}时段，请以当日日落时间和开放时间为准。"
        return 0, None

    if kind == "sunrise":
        if start >= 10 * 3600:
            return 75, f"{label}更适合清晨前往，当前安排接近中午。"
        return 0, None

    if kind == "indoor_day":
        if start >= INDOOR_LATE_START:
            return 70, f"{label}通常白天开放，傍晚可能停止入馆；请务必核对开放时间和最晚入场时间。"
        if start >= 15 * 3600:
            return 30, f"{label}安排偏晚，建议预留足够参观时间并确认最晚入场。"
        return 0, None

    if kind == "daytime_outdoor" and start >= OUTDOOR_LATE_START:
        # 户外公园傍晚也可散步，因此只做轻提示，不与夜景类强偏好同权。
        return 20, f"{label}更适合白天或上午游览；傍晚后部分区域可能关闭或视线不佳。"

    return 0, None
