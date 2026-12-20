"""M1 Explore 静态分类与 chip 目录。

目录只暴露当前版本启用的景点、美食分类。chip 不保存 selected/disabled，
交互态由前端根据当前筛选状态计算。
"""
from __future__ import annotations

CATALOG_VERSION = "explore-catalog-v1"


def _group(key: str, label: str, secondaries: list[tuple[str, str]]) -> dict:
    return {
        "key": key,
        "label": label,
        "secondaries": [{"key": k, "label": v} for k, v in secondaries],
    }


CATEGORIES = [
    {
        "key": "sight",
        "label": "景点",
        "enabled": True,
        "primaryGroups": [
            _group("nature", "自然风光", [
                ("lake_mountain_sea", "山水湖海"),
                ("forest_grassland", "森林草原"),
                ("canyon_waterfall", "峡谷瀑布"),
            ]),
            _group("history_culture", "历史人文", [
                ("old_town_village", "古镇古村"),
                ("temple_historic", "寺庙古迹"),
                ("museum_red", "博物馆/红色"),
            ]),
            _group("city_leisure", "城市休闲", [
                ("landmark_block", "地标街区"),
                ("park_greenway", "公园绿道"),
                ("business_night", "商圈夜景"),
            ]),
        ],
    },
    {
        "key": "food",
        "label": "美食",
        "enabled": True,
        "primaryGroups": [
            _group("local_cuisine", "地方菜", [
                ("local_dish", "本地菜"),
                ("regional_cuisine", "菜系"),
                ("ethnic_cuisine", "民族菜"),
            ]),
            _group("snack_fastfood", "小吃快餐", [
                ("local_snack", "地方小吃"),
                ("noodle_rice", "面食粉面"),
                ("breakfast_night", "早餐夜宵"),
            ]),
            _group("hotpot_bbq", "火锅烧烤", [
                ("hotpot", "火锅"),
                ("bbq", "烧烤"),
                ("hotpot_pot", "涮锅"),
            ]),
            _group("dessert_drink", "甜品饮品", [
                ("milk_tea_coffee", "奶茶咖啡"),
                ("pastry", "中式糕点"),
                ("ice_cream", "冰淇淋"),
            ]),
        ],
    },
]


def chip(
    key: str,
    label: str,
    *,
    category: str,
    selection: str = "single",
    support: str = "query_intent",
    runtime_status: str = "preference",
    source: str = "catalog",
    query_behavior: str = "soft_query",
    display_style: str = "outline",
    tooltip: str = "搜索偏好，非平台已验证属性",
) -> dict:
    return {
        "key": key,
        "label": label,
        "selection": selection,
        "support": support,
        "runtimeStatus": runtime_status,
        "source": source,
        "queryBehavior": query_behavior,
        "displayStyle": display_style,
        "tooltip": tooltip,
        "group": f"{category}_filters",
    }


CHIPS = [
    # 景点
    chip("fee_free", "免费", category="sight", query_behavior="hard_filter",
         tooltip="优先使用可识别费用字段过滤；无法确认时仅作为排序意图。"),
    chip("fee_paid", "收费", category="sight", query_behavior="hard_filter",
         tooltip="优先使用可识别费用字段过滤；无法确认时仅作为排序意图。"),
    chip("environment_indoor", "室内", category="sight"),
    chip("environment_outdoor", "室外", category="sight"),
    chip("family", "亲子", category="sight", selection="multi"),
    chip("couple", "情侣", category="sight", selection="multi", query_behavior="rank_only"),
    chip("reservation_required", "需预约", category="sight", query_behavior="rank_only",
         tooltip="M1 不承诺实时预约状态，仅作为搜索偏好。"),
    # 美食
    chip("cost_low", "人均低", category="food", query_behavior="hard_filter",
         tooltip="有费用数据时过滤，否则仅作为排序意图。"),
    chip("cost_mid", "人均中", category="food", query_behavior="hard_filter",
         tooltip="有费用数据时过滤，否则仅作为排序意图。"),
    chip("cost_high", "人均高", category="food", query_behavior="hard_filter",
         tooltip="有费用数据时过滤，否则仅作为排序意图。"),
    chip("flavor_spicy", "辣", category="food"),
    chip("flavor_light", "清淡", category="food"),
    chip("local_specialty", "本地特色", category="food", selection="multi"),
    chip("dine_in", "堂食", category="food", selection="multi", query_behavior="rank_only"),
    chip("takeout", "外带", category="food", selection="multi", query_behavior="rank_only"),
    chip("queue_or_reservation", "需排队/可预约", category="food", query_behavior="rank_only",
         tooltip="M1 不承诺实时排队或预约状态，仅作为搜索偏好。"),
]

CHIP_MAP = {item["key"]: item for item in CHIPS}
CATEGORY_MAP = {item["key"]: item for item in CATEGORIES}
PRIMARY_MAP = {
    category["key"]: {group["key"]: group for group in category["primaryGroups"]}
    for category in CATEGORIES
}
SECONDARY_MAP = {
    category_key: {
        secondary["key"]: secondary["label"]
        for group in groups.values()
        for secondary in group["secondaries"]
    }
    for category_key, groups in PRIMARY_MAP.items()
}


def catalog_payload() -> dict:
    return {
        "catalogVersion": CATALOG_VERSION,
        "categories": CATEGORIES,
        "chips": CHIPS,
    }


def primary_label(category: str, primary_key: str) -> str | None:
    group = PRIMARY_MAP.get(category, {}).get(primary_key)
    return group["label"] if group else None


def secondary_label(category: str, secondary_key: str | None) -> str | None:
    if not secondary_key:
        return None
    return SECONDARY_MAP.get(category, {}).get(secondary_key)


def chip_label(key: str) -> str | None:
    return CHIP_MAP.get(key, {}).get("label")
