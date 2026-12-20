"""自由文本到行程局部调整 patch 的校验层。

边界：
- LLM 只能输出 remove / stay_override / replace_meal / unsupported / no_candidate。
- patch 必须对照当前候选与已选点校验；非法 ID、越界动作、非正餐替换一律拒绝。
- 模型缺失、调用失败或输出非法时，返回 action=None，前端回退确定性命令解析。
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from typing import Any

ALLOWED_TYPES = {"remove", "stay_override", "replace_meal", "unsupported", "no_candidate"}
SUPPORTED_TYPES = {"remove", "stay_override", "replace_meal"}


def patch_id(item: dict[str, Any] | None) -> str:
    if not item:
        return ""
    return str(item.get("poiKey") or item.get("poiId") or "")


def _indexed_items(context: dict[str, Any]) -> list[dict[str, Any]]:
    items = context.get("items") or []
    return [item for item in items if isinstance(item, dict)]


def _selected_ids(context: dict[str, Any]) -> set[str]:
    selected = context.get("selected") or []
    return {patch_id(item) for item in selected if isinstance(item, dict) and patch_id(item)}


def _candidate_map(context: dict[str, Any]) -> dict[str, dict[str, Any]]:
    candidates = context.get("candidates") or []
    return {patch_id(item): item for item in candidates if isinstance(item, dict) and patch_id(item)}


def validate_patch(action: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    """校验 LLM 拟出的 patch；通过则返回干净 action，否则返回错误说明。"""
    if not isinstance(action, dict):
        return {"ok": False, "error": "PATCH_NOT_OBJECT"}

    action_type = action.get("type")
    if action_type not in ALLOWED_TYPES:
        return {"ok": False, "error": "PATCH_TYPE_NOT_ALLOWED"}

    if action_type in {"unsupported", "no_candidate"}:
        return {"ok": True, "action": {
            "type": action_type,
            "shouldRegenerate": False,
            "message": str(action.get("message") or "当前请求不能直接执行。"),
        }}

    items = _indexed_items(context)
    item_map = {patch_id(item): item for item in items}
    candidate_map = _candidate_map(context)
    selected_ids = _selected_ids(context)

    if action_type == "remove":
        poi_id = str(action.get("poiId") or action.get("removePoiId") or "")
        if poi_id not in item_map:
            return {"ok": False, "error": "POI_NOT_IN_PLAN"}
        target = item_map[poi_id]
        return {"ok": True, "action": {
            "type": "remove",
            "shouldRegenerate": True,
            "poiId": poi_id,
            "dayIndex": action.get("dayIndex"),
            "message": str(action.get("message") or f"将删除「{target.get('name', poi_id)}」并重新求解。"),
        }}

    if action_type == "stay_override":
        poi_id = str(action.get("poiId") or "")
        if poi_id not in item_map:
            return {"ok": False, "error": "POI_NOT_IN_PLAN"}
        try:
            stay_min = int(action.get("stayMin"))
        except (TypeError, ValueError):
            return {"ok": False, "error": "STAY_MIN_NOT_INTEGER"}
        if not 20 <= stay_min <= 300:
            return {"ok": False, "error": "STAY_MIN_OUT_OF_RANGE"}
        target = item_map[poi_id]
        return {"ok": True, "action": {
            "type": "stay_override",
            "shouldRegenerate": True,
            "poiId": poi_id,
            "stayMin": stay_min,
            "message": str(action.get("message") or f"把「{target.get('name', poi_id)}」停留调整为 {stay_min} 分钟并重新求解。"),
        }}

    if action_type == "replace_meal":
        remove_id = str(action.get("removePoiId") or "")
        if remove_id not in item_map:
            return {"ok": False, "error": "TARGET_MEAL_NOT_IN_PLAN"}
        target_meal = item_map[remove_id]
        target_domain = target_meal.get("domain") or target_meal.get("kind")
        if target_domain != "food":
            return {"ok": False, "error": "TARGET_NOT_MEAL"}
        add_poi = action.get("addPoi") if isinstance(action.get("addPoi"), dict) else None
        add_id = patch_id(add_poi)
        if not add_id or add_id not in candidate_map:
            return {"ok": False, "error": "REPLACEMENT_NOT_IN_CANDIDATES"}
        if add_id in selected_ids or add_id == remove_id:
            return {"ok": False, "error": "REPLACEMENT_DUPLICATE"}
        replacement = candidate_map[add_id]
        domain = replacement.get("domain") or replacement.get("kind")
        if domain != "food":
            return {"ok": False, "error": "REPLACEMENT_NOT_FOOD"}
        return {"ok": True, "action": {
            "type": "replace_meal",
            "shouldRegenerate": True,
            "dayIndex": action.get("dayIndex"),
            "removePoiId": remove_id,
            "addPoi": replacement,
            "message": str(action.get("message") or f"用候选池中的「{replacement.get('name', add_id)}」替换并重新求解。"),
        }}

    return {"ok": False, "error": "PATCH_TYPE_NOT_ALLOWED"}


def _compact_context(context: dict[str, Any]) -> dict[str, Any]:
    def row(item: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": patch_id(item),
            "name": item.get("name") or item.get("poiName") or "",
            "domain": item.get("domain") or item.get("kind") or "",
            "dayIndex": item.get("dayIndex") if item.get("dayIndex") is not None else item.get("scheduledDayIndex"),
        }

    return {
        "items": [row(item) for item in _indexed_items(context)],
        "candidates": [row(item) for item in (context.get("candidates") or []) if isinstance(item, dict)],
    }


def build_prompt(text: str, context: dict[str, Any]) -> str:
    payload = {
        "task": "把用户行程修改请求转成一个可校验的局部调整 patch。",
        "allowedActions": sorted(SUPPORTED_TYPES),
        "schema": {
            "remove": {"type": "remove", "poiId": "当前行程中的 ID", "dayIndex": 0},
            "stay_override": {"type": "stay_override", "poiId": "当前行程中的 ID", "stayMin": 60},
            "replace_meal": {"type": "replace_meal", "removePoiId": "当前正餐 ID", "addPoi": {"poiKey": "候选池 ID", "name": "候选名"}},
            "unsupported": {"type": "unsupported", "message": "不支持原因"},
            "no_candidate": {"type": "no_candidate", "targetPoiId": "目标正餐 ID", "message": "无候选原因"},
        },
        "rules": [
            "只能使用当前 items 或 candidates 中给出的 ID，禁止编造新 POI。",
            "replace_meal 的 addPoi 必须来自 candidates 且 domain=food。",
            "stayMin 必须在 20–300 分钟之间。",
            "无法匹配到当前行程或缺少候选时，返回 unsupported 或 no_candidate。",
        ],
        "request": text,
        "context": _compact_context(context),
    }
    return json.dumps(payload, ensure_ascii=False)


def propose_patch(text: str, context: dict[str, Any], env: dict[str, str] | None = None,
                  timeout_sec: int = 20) -> dict[str, Any]:
    """尝试由 LLM 产出并校验 patch；不可用时返回 action=None，交由前端回退。"""
    source_env = os.environ if env is None else env
    base = source_env.get("JUDGE_BASE_URL", "").rstrip("/")
    model = source_env.get("JUDGE_MODEL", "").strip()
    key = source_env.get("JUDGE_API_KEY", "").strip()
    if not base or not model or not key:
        return {"source": "missing_config", "action": None, "fallback": "deterministic"}

    prompt = build_prompt(text, context)
    body = json.dumps({
        "model": model,
        "temperature": 0,
        "messages": [
            {"role": "system", "content": "只输出符合 schema 的 JSON 对象，不输出 Markdown 或解释。"},
            {"role": "user", "content": prompt},
        ],
        "response_format": {"type": "json_object"},
    }).encode("utf-8")
    request = urllib.request.Request(
        f"{base}/chat/completions",
        data=body,
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        method="POST",
    )

    try:
        with urllib.request.urlopen(request, timeout=timeout_sec) as resp:
            raw_payload = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError) as exc:
        return {"source": "llm_error", "action": None, "fallback": "deterministic", "error": f"{type(exc).__name__}: {exc}"}

    try:
        content = raw_payload["choices"][0]["message"]["content"]
        action = json.loads(content)
        usage = raw_payload.get("usage") or {}
    except (KeyError, IndexError, TypeError, json.JSONDecodeError):
        return {"source": "llm_parse_error", "action": None, "fallback": "deterministic", "raw": raw_payload}

    checked = validate_patch(action, context)
    if not checked["ok"]:
        return {"source": "llm_rejected", "action": None, "fallback": "deterministic",
                "error": checked["error"], "raw": action, "usage": usage}

    return {"source": "llm", "action": checked["action"], "model": model, "usage": usage}
