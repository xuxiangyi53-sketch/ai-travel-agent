import unittest

from flask import Flask

from travel_planner_web import bp as travel_planner_bp
from travel_patch import propose_patch, validate_patch


def base_context() -> dict:
    return {
        "items": [
            {"poiKey": "museum", "name": "普洱博物馆", "domain": "sight", "dayIndex": 0},
            {"poiKey": "hotpot", "name": "重庆火锅", "domain": "food", "dayIndex": 0},
        ],
        "selected": [{"poiKey": "museum"}],
        "candidates": [
            {"poiKey": "congee", "name": "清淡粥面小馆", "domain": "food"},
            {"poiKey": "park", "name": "北部湿地公园", "domain": "sight"},
        ],
    }


class TravelPatchValidationTest(unittest.TestCase):
    def test_valid_remove(self):
        checked = validate_patch({"type": "remove", "poiId": "museum"}, base_context())
        self.assertTrue(checked["ok"], checked)
        self.assertEqual(checked["action"]["type"], "remove")
        self.assertTrue(checked["action"]["shouldRegenerate"])

    def test_valid_stay_override(self):
        checked = validate_patch({"type": "stay_override", "poiId": "museum", "stayMin": 90}, base_context())
        self.assertTrue(checked["ok"], checked)
        self.assertEqual(checked["action"]["stayMin"], 90)

    def test_valid_replace_meal(self):
        action = {"type": "replace_meal", "removePoiId": "hotpot", "addPoi": {"poiKey": "congee"}}
        checked = validate_patch(action, base_context())
        self.assertTrue(checked["ok"], checked)
        self.assertEqual(checked["action"]["removePoiId"], "hotpot")
        self.assertEqual(checked["action"]["addPoi"]["poiKey"], "congee")

    def test_unknown_poi_is_rejected(self):
        checked = validate_patch({"type": "remove", "poiId": "moon"}, base_context())
        self.assertFalse(checked["ok"])
        self.assertEqual(checked["error"], "POI_NOT_IN_PLAN")

    def test_stay_min_out_of_range(self):
        checked = validate_patch({"type": "stay_override", "poiId": "museum", "stayMin": 10}, base_context())
        self.assertFalse(checked["ok"])
        self.assertEqual(checked["error"], "STAY_MIN_OUT_OF_RANGE")

    def test_replacement_must_be_food_candidate(self):
        action = {"type": "replace_meal", "removePoiId": "hotpot", "addPoi": {"poiKey": "park"}}
        checked = validate_patch(action, base_context())
        self.assertFalse(checked["ok"])
        self.assertEqual(checked["error"], "REPLACEMENT_NOT_FOOD")

    def test_replacement_target_must_be_meal(self):
        action = {"type": "replace_meal", "removePoiId": "museum", "addPoi": {"poiKey": "congee"}}
        checked = validate_patch(action, base_context())
        self.assertFalse(checked["ok"])
        self.assertEqual(checked["error"], "TARGET_NOT_MEAL")

    def test_unsupported_action_passes_without_regeneration(self):
        checked = validate_patch({"type": "unsupported", "message": "暂不支持酒店更换"}, base_context())
        self.assertTrue(checked["ok"])
        self.assertFalse(checked["action"]["shouldRegenerate"])

    def test_missing_config_falls_back_to_deterministic(self):
        result = propose_patch("去掉博物馆", base_context(), env={})
        self.assertIsNone(result["action"])
        self.assertEqual(result["source"], "missing_config")
        self.assertEqual(result["fallback"], "deterministic")

    def test_empty_request_returns_fallback_signal(self):
        app = Flask(__name__)
        app.register_blueprint(travel_planner_bp)
        client = app.test_client()
        resp = client.post("/api/travel/patch", json={"text": "", "context": {}})
        self.assertEqual(resp.status_code, 200)
        body = resp.get_json()
        self.assertIsNone(body["action"])
        self.assertEqual(body["source"], "empty")
        self.assertEqual(body["fallback"], "deterministic")

    def test_endpoint_rejected_patch_keeps_deterministic_fallback(self):
        import travel_planner_web

        def fake_propose_patch(_text, _context):
            return {
                "source": "llm_rejected",
                "action": None,
                "fallback": "deterministic",
                "error": "POI_NOT_IN_PLAN",
            }

        original = travel_planner_web.propose_patch
        travel_planner_web.propose_patch = fake_propose_patch
        try:
            app = Flask(__name__)
            app.register_blueprint(travel_planner_bp)
            client = app.test_client()
            resp = client.post("/api/travel/patch", json={"text": "删掉月亮", "context": base_context()})
            self.assertEqual(resp.status_code, 200)
            body = resp.get_json()
            self.assertIsNone(body["action"])
            self.assertEqual(body["source"], "llm_rejected")
            self.assertEqual(body["fallback"], "deterministic")
        finally:
            travel_planner_web.propose_patch = original


if __name__ == "__main__":
    unittest.main()
