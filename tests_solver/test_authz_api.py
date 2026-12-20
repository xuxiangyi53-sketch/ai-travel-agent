import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from flask import Flask

from solver.service import PlanService
from solver.timeutil import tzinfo
from solver_web.routes_plan import bp


class OwnerAuthTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.service = PlanService(
            Path(self.tmp.name),
            matrix_fetcher=lambda *a, **k: ({}, []),
            accepted_at=datetime(2026, 12, 14, 8, 0, tzinfo=tzinfo()),
        )
        app = Flask(__name__)
        app.config["PLAN_SERVICE"] = self.service
        app.register_blueprint(bp)
        self.client = app.test_client()

        body = {
            "city": "测试市", "startDate": "2026-12-14", "dayCount": 1,
            "start": {"name": "起点", "lat": 0, "lng": 0},
            "pois": [{
                "poiId": "A", "name": "A", "lat": 0, "lng": 0,
                "stayMin": 60, "openWindow": {"kind": "all_day", "confidence": "high"},
            }],
        }
        created = self.client.post("/plan", json=body).get_json()
        self.pid = created["planId"]
        self.token = created["ownerToken"]

    def tearDown(self):
        self.service.cancel(self.pid)
        self.service.executor.shutdown(wait=True, cancel_futures=True)
        self.tmp.cleanup()

    def test_missing_and_wrong_token_rejected(self):
        for headers in ({}, {"X-Plan-Owner": "wrong-token"}):
            with self.subTest(headers=headers):
                self.assertEqual(
                    403,
                    self.client.get(f"/plan/{self.pid}", headers=headers).status_code,
                )
                self.assertEqual(
                    403,
                    self.client.get(f"/plan/{self.pid}/progress", headers=headers).status_code,
                )
                self.assertEqual(
                    403,
                    self.client.post(f"/plan/{self.pid}/cancel", headers=headers).status_code,
                )
                self.assertEqual(
                    403,
                    self.client.post(
                        f"/plan/{self.pid}/revise",
                        headers={**headers, "Content-Type": "application/json"},
                        json={"patch": {}},
                    ).status_code,
                )

    def test_correct_token_can_read_progress(self):
        resp = self.client.get(
            f"/plan/{self.pid}/progress",
            headers={"X-Plan-Owner": self.token},
        )
        self.assertEqual(200, resp.status_code)
        self.assertIn("stage", resp.get_json())

    def test_unknown_plan_is_forbidden_without_owner_hash(self):
        resp = self.client.get(
            "/plan/plan_not_exist",
            headers={"X-Plan-Owner": self.token},
        )
        self.assertEqual(403, resp.status_code)


if __name__ == "__main__":
    unittest.main()
