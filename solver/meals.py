"""餐饮时段偏好的软约束。

这里只做可解释的排序/提示，不把火锅、烧烤等品类硬编码成“绝对不能在上午吃”：
用户显式指定餐段或必去餐厅时仍保留其选择，只在结果中提示时段异常。
"""
from __future__ import annotations

import re
from typing import Any

BREAKFAST_RE = re.compile(r"早餐|早点|包子|豆浆|油条|馄饨|粥|早茶|肠粉|生煎|锅贴")
HEAVY_MEAL_RE = re.compile(
    r"火锅|烧烤|烤肉|烤串|串串|冒菜|麻辣烫|川菜|渝菜|江湖菜|中餐|正餐|饭店|酒楼|"
    r"小龙虾|烤鱼|牛蛙|干锅|柴火鸡|铁锅炖|宴席|西餐|牛排|披萨|汉堡"
)
LIGHT_FLEX_RE = re.compile(r"咖啡|奶茶|饮品|饮料|甜品|蛋糕|小吃|面食|米粉|米线|面馆|粉店")

LUNCH_START = 11 * 3600
LUNCH_END = 14 * 3600
DINNER_START = 17 * 3600
DINNER_END = 20 * 3600 + 30
BREAKFAST_END = 10 * 3600 + 30


def _text(poi: dict[str, Any]) -> str:
    taxonomy = poi.get("taxonomy") if isinstance(poi.get("taxonomy"), dict) else {}
    tags = poi.get("tags") or poi.get("featureTags") or []
    if not isinstance(tags, list):
        tags = [tags]
    parts = [
        poi.get("name"), poi.get("mealNote"), poi.get("cuisine"), poi.get("category"),
        poi.get("primaryCategoryName"), poi.get("secondaryCategoryName"),
        taxonomy.get("primaryCode"), taxonomy.get("secondaryCode"),
        taxonomy.get("primaryName"), taxonomy.get("secondaryName"),
        " ".join(str(x) for x in tags),
    ]
    return " ".join(str(x) for x in parts if x).lower()


def meal_profile(poi: dict[str, Any]) -> dict[str, Any] | None:
    """返回餐饮品类画像；非餐饮点返回 None。"""
    if poi.get("kind") != "food":
        return None

    explicit_slot = None
    if poi.get("mealPreference") == "specified" and poi.get("mealSlot") in {
        "breakfast", "lunch", "dinner", "snack"
    }:
        explicit_slot = poi["mealSlot"]

    text = _text(poi)
    if explicit_slot:
        kind = explicit_slot
    elif BREAKFAST_RE.search(text):
        # 粉面粥既可能是早餐，也可能是午餐，因此只给较弱的早餐倾向。
        kind = "breakfast_ok"
    elif HEAVY_MEAL_RE.search(text):
        kind = "heavy_meal"
    elif LIGHT_FLEX_RE.search(text):
        kind = "flex_snack"
    else:
        kind = "general_food"

    return {
        "kind": kind,
        "explicitSlot": explicit_slot,
        "heavy": kind in {"heavy_meal", "lunch", "dinner"},
    }


def _overlap_sec(start: int, end: int, window_start: int, window_end: int) -> int:
    return max(0, min(end, window_end) - max(start, window_start))


def preferred_meal_start_sec(poi: dict[str, Any], main_meal_index: int = 0) -> int | None:
    """返回正餐可接受的最早到店时间；早餐/小吃不强制等待。

    未显式指定餐段时，当天第一顿正餐按午餐窗口等待，第二顿按晚餐窗口等待；
    这是排程偏好而不是餐厅承诺，用户显式 mealSlot 始终优先。
    """
    profile = meal_profile(poi)
    if not profile or not profile["heavy"]:
        return None
    if profile["explicitSlot"] == "lunch":
        return LUNCH_START
    if profile["explicitSlot"] == "dinner":
        return DINNER_START
    if profile["kind"] in {"heavy_meal", "general_food", "lunch", "dinner"}:
        return DINNER_START if main_meal_index >= 1 else LUNCH_START
    return None


def is_main_meal(poi: dict[str, Any]) -> bool:
    """是否可作为午餐/晚餐正餐；早餐、饮品和纯小吃不占正餐配额。"""
    profile = meal_profile(poi)
    if not profile:
        return False
    if profile["explicitSlot"] in {"lunch", "dinner"}:
        return True
    if profile["explicitSlot"] in {"breakfast", "snack"}:
        return False
    return profile["kind"] in {"heavy_meal", "general_food", "lunch", "dinner"}


def _item_start_sec(item: dict[str, Any]) -> int | None:
    value = item.get("effectiveArriveSec")
    if value is None:
        value = item.get("arriveAtSec")
    return int(value) if value is not None else None


def _item_end_sec(item: dict[str, Any]) -> int | None:
    leave = item.get("leaveAtSec")
    if leave is not None:
        return int(leave)
    start = _item_start_sec(item)
    if start is None:
        return None
    stay_min = int(item.get("stayMin") or 90)
    return start + stay_min * 60


def meal_sequence_penalty(
    order_ids: list[str],
    pois_by_id: dict[str, dict[str, Any]],
    items: list[dict[str, Any]],
) -> tuple[int, list[dict[str, Any]]]:
    """评估一天内正餐之间的节奏。

    单个 POI 的餐段惩罚无法发现“刚吃完午餐立刻排晚餐”，因此这里按相邻正餐和
    两餐之间是否有景点/活动再做一次序列级评分。分数只参与候选排列排序。
    """
    item_by_id = {str(item.get("poiId")): item for item in items if item.get("poiId")}
    penalty = 0
    warnings: list[dict[str, Any]] = []
    previous_id: str | None = None
    previous_end: int | None = None
    has_activity_between = False

    for poi_id in order_ids:
        poi = pois_by_id.get(poi_id)
        if poi is None:
            continue
        item = item_by_id.get(str(poi_id), {})

        if is_main_meal(poi):
            if previous_id is not None:
                current_start = _item_start_sec(item)
                gap_min: int | None = None
                if previous_end is not None and current_start is not None:
                    gap_min = max(0, round((current_start - previous_end) / 60))

                added = 0
                if gap_min is not None and gap_min < 150:
                    added = 180
                    detail = f"两顿正餐间隔仅约 {gap_min} 分钟，应在中间安排景点/活动或放宽用餐时间。"
                elif not has_activity_between:
                    if gap_min is not None and gap_min < 240:
                        added = 120
                        detail = "两顿正餐之间缺少景点或活动，更像连续用餐；建议插入游玩点。"
                    elif gap_min is None:
                        added = 120
                        detail = "两家正餐被连续排列，且当前营业时间/路程不足，无法证明间隔合理；建议中间插入景点。"
                elif gap_min is not None and gap_min < 210:
                    added = 55
                    detail = f"午餐与晚餐间隔约 {gap_min} 分钟，节奏偏紧，建议增加中间游玩时长或推迟晚餐。"

                if added:
                    penalty += added
                    warnings.append({
                        "code": "MEAL_SEQUENCE_TOO_CLOSE",
                        "poiId": poi_id,
                        "previousPoiId": previous_id,
                        "gapMin": gap_min,
                        "hasActivityBetween": has_activity_between,
                        "detail": detail,
                        "penaltyMin": added,
                    })

            previous_id = str(poi_id)
            previous_end = _item_end_sec(item)
            has_activity_between = False
            continue

        # 饮品/小吃本身不是“游玩活动”，不能用来证明午晚餐已经被合理隔开。
        if poi.get("kind") in {"sight", "activity", "experience"}:
            has_activity_between = True

    return penalty, warnings


def timing_penalty(poi: dict[str, Any], arrive_sec: int | None, leave_sec: int | None) -> tuple[int, str | None]:
    """返回排序惩罚分（分钟当量）和可展示原因。

    分数只用于同一硬约束等级内的方案排序，不代表真实路程或等待时间。
    """
    profile = meal_profile(poi)
    if not profile or arrive_sec is None:
        return 0, None

    start = int(arrive_sec)
    end = int(leave_sec or start + int(poi.get("stayMin") or 90) * 60)
    kind = profile["kind"]

    if kind == "snack" or kind == "flex_snack":
        return 0, None

    if profile["explicitSlot"] == "breakfast":
        if start >= LUNCH_START:
            return 45, "用户指定早餐，但到店时间已接近/进入午餐时段"
        return 0, None

    if profile["explicitSlot"] == "lunch":
        overlap = _overlap_sec(start, end, LUNCH_START, LUNCH_END)
        if overlap < 20 * 60:
            return 90, "指定午餐的用餐时段与推荐午餐窗口重合较短"
        return 0, None

    if profile["explicitSlot"] == "dinner":
        overlap = _overlap_sec(start, end, DINNER_START, DINNER_END)
        if overlap < 20 * 60:
            return 90, "指定晚餐的用餐时段与推荐晚餐窗口重合较短"
        return 0, None

    if kind == "breakfast_ok":
        # 9 点吃粉面/早茶可以接受；接近下午才作为轻微异常。
        if start >= 14 * 3600:
            return 25, "早餐/粉面类门店被安排在下午，时段偏好可能不匹配"
        return 0, None

    # heavy_meal / general_food：午餐和晚餐是主要正餐窗口。
    lunch_overlap = _overlap_sec(start, end, LUNCH_START, LUNCH_END)
    dinner_overlap = _overlap_sec(start, end, DINNER_START, DINNER_END)
    if lunch_overlap >= 20 * 60 or dinner_overlap >= 20 * 60:
        return 0, None

    if start < 10 * 3600 + 30 * 60 and lunch_overlap < 20 * 60:
        return 100, "正餐类餐厅被安排在上午，更适合先安排景点或改为小吃/早餐"

    if end <= LUNCH_START:
        early_min = max(0, (LUNCH_START - end) // 60)
        if early_min >= 90:
            return 120, "正餐类餐厅被安排在上午，更适合先安排景点或改为小吃/早餐"
        if early_min >= 30:
            return 45, "正餐时间略早于常规午餐窗口"
        return 15, None

    if LUNCH_END <= start < DINNER_START:
        return 35, "正餐被安排在午餐与晚餐之间的非高峰时段"

    if start > DINNER_END:
        return 30, "晚餐开始时间偏晚"

    return 0, None
