"""plan HTTP 路由。仅依赖 PlanService，不写求解规则。"""
from __future__ import annotations

import json
import urllib.parse
import urllib.request
from pathlib import Path

from flask import Blueprint, jsonify, request, current_app

from solver.hours import parse_reference_hours
from solver.service import ValidationError, CapacityError, QueueFull
from solver.store import owner_hash

bp = Blueprint("plan", __name__)


def _service():
    return current_app.config["PLAN_SERVICE"]


def _authorized(plan_id: str) -> bool:
    token = request.headers.get("X-Plan-Owner", "")
    if not token:
        return False
    state = _service().store.read_state(plan_id)
    return bool(state and state.get("ownerTokenHash") == owner_hash(token))


def _amap_get(path: str, params: dict) -> dict:
    key = _service().amap_key
    if not key:
        return {"status": "0", "info": "MISSING_AMAP_KEY"}
    params = {**params, "key": key}
    url = "https://restapi.amap.com" + path + "?" + urllib.parse.urlencode(params)
    with urllib.request.urlopen(url, timeout=12) as resp:  # noqa: S310 - 固定高德域名
        return json.loads(resp.read().decode("utf-8"))


def _parse_location(location: str) -> tuple[float | None, float | None]:
    try:
        lng_s, lat_s = str(location).split(",", 1)
        return float(lat_s), float(lng_s)
    except (ValueError, AttributeError):
        return None, None


@bp.get("/")
def page():
    html = (Path(__file__).resolve().parent / "plan_page.html").read_text(encoding="utf-8")
    return current_app.response_class(html, mimetype="text/html; charset=utf-8")


@bp.get("/geocode")
def geocode():
    address = request.args.get("address", "").strip()
    city = request.args.get("city", "").strip()
    if not address:
        return jsonify({"error": "ADDRESS_REQUIRED"}), 400
    data = _amap_get("/v3/geocode/geo", {"address": address, "city": city})
    if data.get("status") != "1" or not data.get("geocodes"):
        return jsonify({"error": "GEOCODE_NOT_FOUND", "provider": data.get("info")}), 404
    item = data["geocodes"][0]
    lat, lng = _parse_location(item.get("location", ""))
    return jsonify({
        "name": item.get("formatted_address") or address,
        "address": item.get("formatted_address"),
        "lat": lat,
        "lng": lng,
        "adcode": item.get("adcode"),
        "provinceName": item.get("province"),
        "cityName": item.get("city") if isinstance(item.get("city"), str) and item.get("city") else item.get("province"),
        "districtName": item.get("district"),
    })


@bp.get("/place")
def place_search():
    keyword = request.args.get("keyword", "").strip()
    city = request.args.get("city", "").strip()
    if not keyword:
        return jsonify({"error": "KEYWORD_REQUIRED"}), 400
    data = _amap_get("/v3/place/text", {
        "keywords": keyword,
        "city": city,
        "citylimit": "true" if city else "false",
        "offset": 10,
        "page": 1,
    })
    if data.get("status") != "1":
        return jsonify({"error": "PLACE_SEARCH_FAILED", "provider": data.get("info")}), 502
    candidates = []
    for p in data.get("pois", []):
        lat, lng = _parse_location(p.get("location", ""))
        if lat is None:
            continue
        candidates.append({
            "poiId": "amap_" + str(p.get("id") or p.get("location")),
            "name": p.get("name") or keyword,
            "address": p.get("address"),
            "lat": lat,
            "lng": lng,
            "adcode": p.get("adcode"),
            "provinceName": p.get("pname"),
            "cityName": p.get("cityname"),
            "districtName": p.get("adname"),
            "referenceHours": parse_reference_hours(
                (p.get("biz_ext") or {}).get("open_time")
            ),
            "kind": "sight",
        })
    return jsonify({"candidates": candidates})


@bp.get("/health")
def health():
    return jsonify({
        "ok": True,
        "service": "xiangwei-plan",
        "port": int(request.environ.get("SERVER_PORT", 5051)),
    })


@bp.post("/plan")
def create_plan():
    body = request.get_json(silent=True) or {}
    try:
        plan_id, token = _service().create_plan(body)
    except ValidationError as exc:
        return jsonify({"error": "VALIDATION_FAILED", "details": exc.errors}), exc.status_code
    except CapacityError as exc:
        return jsonify({
            "error": "DAY_CAPACITY_EXCEEDED",
            "layer": "request_validation",
            "unplacedPoiIds": exc.unplaced,
            "diagnostics": exc.diagnostics,
            "actions": ["remove_poi", "increase_day", "assign_day_index",
                        "enable_taxi", "change_local_start"],
        }), 422
    except QueueFull:
        return jsonify({"error": "QUEUE_FULL", "message": "当前试用人数较多，请稍后再试。"}), 429

    return jsonify({"planId": plan_id, "ownerToken": token, "status": "queued"}), 201


@bp.get("/plan/<plan_id>/progress")
def progress(plan_id: str):
    if not _authorized(plan_id):
        return jsonify({"error": "FORBIDDEN"}), 403
    data = _service().get_progress(plan_id)
    if data is None:
        return jsonify({"error": "PLAN_NOT_FOUND"}), 404
    return jsonify(data)


@bp.get("/plan/<plan_id>")
def result(plan_id: str):
    if not _authorized(plan_id):
        return jsonify({"error": "FORBIDDEN"}), 403

    replay_id = request.args.get("replay")
    service = _service()
    if replay_id:
        try:
            data = service.replay(plan_id, replay_id)
        except ValidationError as exc:
            return jsonify({"error": exc.errors[0]["code"], "details": exc.errors}), exc.status_code
        if data is None:
            return jsonify({"error": "SNAPSHOT_NOT_FOUND"}), 404
        return jsonify(data)

    data = service.get_result(plan_id)
    if data is None:
        return jsonify({"error": "PLAN_NOT_FOUND"}), 404
    return jsonify(data)


@bp.post("/plan/<plan_id>/revise")
def revise(plan_id: str):
    token = request.headers.get("X-Plan-Owner", "")
    if not _authorized(plan_id):
        return jsonify({"error": "FORBIDDEN"}), 403
    body = request.get_json(silent=True) or {}
    patch = body.get("patch")
    if not isinstance(patch, dict):
        patch = {k: v for k, v in body.items() if k != "mustGoShrinkDay"}
    must_go_day = body.get("mustGoShrinkDay")
    refresh_day = body.get("refreshFailedDay")
    try:
        if must_go_day is not None:
            must_go_day = int(must_go_day)
        if refresh_day is not None:
            refresh_day = int(refresh_day)
        new_id, returned_token = _service().revise(
            plan_id,
            patch,
            token,
            must_go_shrink_day=must_go_day,
            refresh_failed_day=refresh_day,
        )
    except FileNotFoundError:
        return jsonify({"error": "PLAN_NOT_FOUND"}), 404
    except (ValueError, TypeError):
        return jsonify({"error": "INVALID_REVISE_REQUEST"}), 422
    except ValidationError as exc:
        return jsonify({"error": "VALIDATION_FAILED", "details": exc.errors}), exc.status_code
    except CapacityError as exc:
        return jsonify({
            "error": "DAY_CAPACITY_EXCEEDED",
            "unplacedPoiIds": exc.unplaced,
            "diagnostics": exc.diagnostics,
            "actions": ["remove_poi", "increase_day", "assign_day_index",
                        "enable_taxi", "change_local_start"],
        }), 422
    return jsonify({"planId": new_id, "ownerToken": returned_token, "status": "queued"}), 201


@bp.post("/plan/<plan_id>/cancel")
def cancel(plan_id: str):
    if not _authorized(plan_id):
        return jsonify({"error": "FORBIDDEN"}), 403
    _service().cancel(plan_id)
    return jsonify({"ok": True, "planningStatus": "cancelled"})
