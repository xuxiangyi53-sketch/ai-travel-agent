import unittest

import app as original_app


class OriginalAppMountTest(unittest.TestCase):
    def setUp(self):
        self.client = original_app.app.test_client()

    def test_original_pages_and_solver_share_app(self):
        home = self.client.get("/")
        travel = self.client.get("/travel")
        solver = self.client.get("/solver/")
        health = self.client.get("/solver/health")

        self.assertEqual(200, home.status_code)
        self.assertEqual(200, travel.status_code)
        self.assertEqual(200, solver.status_code)
        self.assertEqual(200, health.status_code)
        travel_html = travel.get_data(as_text=True)
        self.assertIn("旅行工作台", travel_html)
        self.assertIn("/static/travel/planner-v2.js", travel_html)
        self.assertIn('const API_BASE', solver.get_data(as_text=True))

    def test_planner_shortcut_redirects_to_mounted_solver(self):
        resp = self.client.get("/planner")
        self.assertEqual(302, resp.status_code)
        self.assertEqual("/solver/", resp.headers["Location"])

    def test_solver_api_validation_is_mounted_under_prefix(self):
        resp = self.client.post("/solver/plan", json={})
        self.assertEqual(400, resp.status_code)
        self.assertEqual("VALIDATION_FAILED", resp.get_json()["error"])


if __name__ == "__main__":
    unittest.main()
