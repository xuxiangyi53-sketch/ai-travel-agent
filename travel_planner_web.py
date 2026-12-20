""" `/travel` 本次选择 -> 同进程 solver 的薄 API。"""
from __future__ import annotations

from flask import Blueprint, current_app, jsonify, request

from solver.service import CapacityError, QueueFull, ValidationError
from flight_ly import FlightSearchError, search_flights
from rail_12306 import RailSearchError, search_trains
from travel_poi_detail import PoiDetailError, fetch_amap_detail
from travel_planning_adapter import TravelPlanningError, build_solver_request
from travel_patch import propose_patch

bp = Blueprint("travel_planner", __name__)


@bp.get("/api/travel/taxonomy")
def taxonomy():
    from travel_cards_normalize import CATALOG, SCHEMA_VERSION, TAXONOMY_VERSION
    return jsonify({
        "schemaVersion": SCHEMA_VERSION,
        "taxonomyVersion": TAXONOMY_VERSION,
        **CATALOG,
    })


@bp.get("/api/travel/rail-search")
def travel_rail_search():
    try:
        result = search_trains(
            request.args.get("origin", ""),
            request.args.get("destination", ""),
            request.args.get("date", ""),
        )
    except RailSearchError as exc:
        return jsonify({"error": exc.code, "message": exc.message}), exc.status_code
    return jsonify(result)


@bp.get("/api/travel/poi-detail")
def travel_poi_detail():
    poi_key = request.args.get("poiKey", "")
    amap_id = request.args.get("amapId", "")
    if not amap_id and ":amap:" in poi_key:
        amap_id = poi_key.split(":amap:", 1)[1]
    try:
        detail = fetch_amap_detail(amap_id)
    except PoiDetailError as exc:
        return jsonify({"error": exc.code, "message": exc.message}), exc.status_code
    return jsonify(detail)


@bp.get("/api/travel/flight-search")
def travel_flight_search():
    try:
        result = search_flights(
            request.args.get("origin", ""),
            request.args.get("destination", ""),
            request.args.get("date", ""),
        )
    except FlightSearchError as exc:
        return jsonify({"error": exc.code, "message": exc.message}), exc.status_code
    return jsonify(result)


@bp.post("/api/travel/patch")
def propose_travel_patch():
    body = request.get_json(silent=True) or {}
    text = str(body.get("text") or "").strip()
    context = body.get("context") if isinstance(body.get("context"), dict) else {}
    if not text:
        return jsonify({"source": "empty", "action": None, "fallback": "deterministic"}), 200
    result = propose_patch(text, context)
    return jsonify(result), 200


@bp.post("/api/travel/plans")
def create_travel_plan():
    body = request.get_json(silent=True) or {}
    lodging_enabled = current_app.config.get("TRAVEL_PLANNING_LODGING_ENABLED", True)
    if request.args.get("lodging") == "0":
        lodging_enabled = False
    elif request.args.get("lodging") == "1":
        lodging_enabled = True
    try:
        solver_request = build_solver_request(body, lodging_enabled=lodging_enabled)
        plan_id, owner_token = current_app.config["PLAN_SERVICE"].create_plan(solver_request)
    except TravelPlanningError as exc:
        return jsonify({"error": exc.code, "message": exc.message, "details": exc.details}), exc.status_code
    except ValidationError as exc:
        return jsonify({"error": "VALIDATION_FAILED", "details": exc.errors}), exc.status_code
    except CapacityError as exc:
        return jsonify({
            "error": "DAY_CAPACITY_EXCEEDED",
            "unplacedPoiIds": exc.unplaced,
            "diagnostics": exc.diagnostics,
            "actions": ["remove_poi", "shorten_stay", "increase_day", "enable_taxi"],
        }), 422
    except QueueFull:
        return jsonify({"error": "QUEUE_FULL", "message": "当前规划人数较多，请稍后再试。"}), 429

    return jsonify({
        "planId": plan_id,
        "ownerToken": owner_token,
        "status": "queued",
        "dayAnchors": solver_request.get("dayAnchors", []),
    }), 201
