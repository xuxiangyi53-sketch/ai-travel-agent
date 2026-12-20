import json
import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path

from flask import Flask

from solver.amap_matrix import MatrixCancelled
from solver.service import PlanService
from solver.timeutil import tzinfo
from solver_web.routes_plan import bp

DATE = "2026-12-14"


def fake_matrix(nodes, city_adcode, city_name, budget, day_index):
    edges = {}
    for a in nodes:
        for b in nodes:
            if a["id"] == b["id"]:
                continue
            edges[(a["id"], b["id"])] = {
                "walk": {"status": "ok", "distanceM": 1000, "durationSec": 600,
                         "fetchedAt": "2026-12-14T09:00:00+08:00"},
                "drive": None,
            }
    sources = [{
        "name": "amap_distance", "kind": "matrix", "status": "ok", "cached": False,
        "fetchedAt": "2026-12-14T09:00:00+08:00", "adoptedBySolver": False,
        "httpSeq": i + 1, "destination": n["id"], "type": "walk", "attempts": 1,
    } for i, n in enumerate(nodes)]
    return edges, sources


class PlanApiTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.service = PlanService(
            Path(self.tmp.name),
            matrix_fetcher=fake_matrix,
            accepted_at=datetime(2026, 12, 14, 8, 0, tzinfo=tzinfo()),
        )
        app = Flask(__name__)
        app.config["PLAN_SERVICE"] = self.service
        app.register_blueprint(bp)
        self.client = app.test_client()

    def tearDown(self):
        self.service.executor.shutdown(wait=False, cancel_futures=True)
        self.tmp.cleanup()

    def _body(self):
        return {
            "city": "测试市", "startDate": DATE, "dayCount": 1,
            "start": {"name": "起点", "lat": 0, "lng": 0, "adcode": "test"},
            "pois": [
                {"poiId": "A", "name": "A", "lat": 0, "lng": 0, "kind": "sight",
                 "stayMin": 60, "openWindow": {"kind": "all_day", "confidence": "high"}},
                {"poiId": "B", "name": "B", "lat": 0, "lng": 0, "kind": "food",
                 "stayMin": 60, "openWindow": {"kind": "all_day", "confidence": "high"}},
            ],
        }

    def test_plan_page_served(self):
        resp = self.client.get("/")
        self.assertEqual(200, resp.status_code)
        self.assertIn("巷味旅行".encode("utf-8"), resp.data)

    def test_create_auth_and_result(self):
        resp = self.client.post("/plan", json=self._body())
        self.assertEqual(201, resp.status_code)
        plan = resp.get_json()
        pid, token = plan["planId"], plan["ownerToken"]

        result = None
        for _ in range(100):
            r = self.client.get(f"/plan/{pid}", headers={"X-Plan-Owner": token})
            if r.status_code == 200 and r.get_json().get("planningStatus") != "queued":
                result = r.get_json()
                break
            time.sleep(0.02)

        self.assertIsNotNone(result)
        self.assertEqual("feasible", result["planningStatus"])
        self.assertEqual("complete", result["dataIntegrity"])
        self.assertEqual(1, len(result["days"]))
        self.assertEqual(3, len(result["matrices"][0]["nodes"]))  # 起点 + A + B

        forbidden = self.client.get(f"/plan/{pid}")
        self.assertEqual(403, forbidden.status_code)

    def test_overtime_conflict_revise_recomputes_feasible(self):
        body = self._body()
        body["pois"] = [
            {"poiId": f"P{i}", "name": f"P{i}", "lat": 0, "lng": 0,
             "kind": "sight", "stayMin": 130,
             "openWindow": {"kind": "all_day", "confidence": "high"}}
            for i in range(1, 6)
        ]
        created = self.client.post("/plan", json=body).get_json()
        pid, token = created["planId"], created["ownerToken"]

        first = None
        for _ in range(100):
            r = self.client.get(f"/plan/{pid}", headers={"X-Plan-Owner": token})
            first = r.get_json()
            if first.get("planningStatus") in {"infeasible", "indeterminate", "feasible"}:
                break
            time.sleep(0.02)

        self.assertEqual("infeasible", first["planningStatus"])
        conflict = next(c for c in first["days"][0]["conflicts"]
                        if c["code"] == "STATION_OVERTIME")
        option = next(o for o in conflict["options"] if o["action"] == "multi_shrink")
        self.assertTrue(option["patch"]["stayOverrides"])

        revised = self.client.post(
            f"/plan/{pid}/revise",
            headers={"X-Plan-Owner": token},
            json={"patch": option["patch"]},
        ).get_json()
        new_pid = revised["planId"]

        second = None
        for _ in range(100):
            r = self.client.get(f"/plan/{new_pid}", headers={"X-Plan-Owner": token})
            second = r.get_json()
            if second.get("planningStatus") in {"infeasible", "indeterminate", "feasible"}:
                break
            time.sleep(0.02)

        self.assertEqual("feasible", second["planningStatus"])
        self.assertEqual(72000, second["days"][0]["finishAt"])

    def test_must_go_shrink_requires_confirm_then_revises(self):
        body = self._body()
        body["pois"] = [
            {"poiId": f"M{i}", "name": f"M{i}", "lat": 0, "lng": 0,
             "kind": "sight", "stayMin": 130, "mustGo": True,
             "openWindow": {"kind": "all_day", "confidence": "high"}}
            for i in range(1, 6)
        ]
        created = self.client.post("/plan", json=body).get_json()
        pid, token = created["planId"], created["ownerToken"]

        first = None
        for _ in range(100):
            r = self.client.get(f"/plan/{pid}", headers={"X-Plan-Owner": token})
            first = r.get_json()
            if first.get("planningStatus") in {"infeasible", "indeterminate", "feasible"}:
                break
            time.sleep(0.02)

        conflict = next(c for c in first["days"][0]["conflicts"]
                        if c["code"] == "STATION_OVERTIME")
        self.assertTrue(any(o["action"] == "shrink_must_go" for o in conflict["options"]))

        revised = self.client.post(
            f"/plan/{pid}/revise",
            headers={"X-Plan-Owner": token},
            json={"patch": {}, "mustGoShrinkDay": 0},
        )
        self.assertEqual(201, revised.status_code)
        new_pid = revised.get_json()["planId"]

        second = None
        for _ in range(100):
            r = self.client.get(f"/plan/{new_pid}", headers={"X-Plan-Owner": token})
            second = r.get_json()
            if second.get("planningStatus") in {"infeasible", "indeterminate", "feasible"}:
                break
            time.sleep(0.02)

        self.assertEqual("feasible", second["planningStatus"])
        self.assertEqual(72000, second["days"][0]["finishAt"])

    def _poll_result(self, pid, token):
        result = None
        for _ in range(100):
            r = self.client.get(f"/plan/{pid}", headers={"X-Plan-Owner": token})
            if r.status_code == 200:
                result = r.get_json()
                if result.get("planningStatus") in {
                    "feasible", "infeasible", "indeterminate", "cancelled"
                }:
                    return result
            time.sleep(0.02)
        return result

    def test_supply_hours_revise_makes_unknown_computable(self):
        body = self._body()
        body["pois"] = [{
            "poiId": "U", "name": "营业时间未知点", "lat": 0, "lng": 0,
            "kind": "sight", "stayMin": 60,
            "openWindow": {"kind": "unknown", "confidence": "low",
                            "unknownReason": "low_confidence"},
        }]
        created = self.client.post("/plan", json=body).get_json()
        first = self._poll_result(created["planId"], created["ownerToken"])
        self.assertEqual("indeterminate", first["planningStatus"])
        self.assertEqual("skipped", first["hoursCheck"])

        revised = self.client.post(
            f"/plan/{created['planId']}/revise",
            headers={"X-Plan-Owner": created["ownerToken"]},
            json={"patch": {"supplyHoursOverride": {
                "poiId": "U",
                "date": DATE,
                "segments": [{"openTime": "09:00", "closeTime": "20:00"}],
            }}},
        )
        self.assertEqual(201, revised.status_code)
        second = self._poll_result(
            revised.get_json()["planId"], created["ownerToken"]
        )
        self.assertEqual("feasible", second["planningStatus"])
        self.assertEqual("executed", second["hoursCheck"])
        self.assertEqual(36600, second["days"][0]["finishAt"])  # 09:10 + 60m

    def test_force_open_today_revises_closed_day(self):
        body = self._body()
        body["pois"] = [{
            "poiId": "C", "name": "周一闭馆点", "lat": 0, "lng": 0,
            "kind": "sight", "stayMin": 60,
            "openWindow": {
                "kind": "open_window",
                "confidence": "high",
                "weekCoverageComplete": True,
                "segments": [{
                    "openTime": "10:00", "closeTime": "18:00",
                    "weekdays": [2, 3, 4, 5, 6, 7],
                }],
            },
        }]
        created = self.client.post("/plan", json=body).get_json()
        first = self._poll_result(created["planId"], created["ownerToken"])
        self.assertEqual("infeasible", first["planningStatus"])
        self.assertEqual("CLOSED_DAY", first["days"][0]["violations"][0]["code"])

        revised = self.client.post(
            f"/plan/{created['planId']}/revise",
            headers={"X-Plan-Owner": created["ownerToken"]},
            json={"patch": {"forceOpenTodayOverride": {
                "poiId": "C", "date": DATE,
            }}},
        )
        self.assertEqual(201, revised.status_code)
        second = self._poll_result(
            revised.get_json()["planId"], created["ownerToken"]
        )
        self.assertEqual("feasible", second["planningStatus"])
        self.assertEqual(36600, second["days"][0]["finishAt"])

    def test_missing_hours_are_unknown_instead_of_implicit_all_day(self):
        body = self._body()
        body["pois"] = [{
            "poiId": "M", "name": "未填写营业时间", "lat": 0, "lng": 0,
            "kind": "sight", "stayMin": 60,
        }]

        created = self.client.post("/plan", json=body).get_json()
        result = self._poll_result(created["planId"], created["ownerToken"])

        self.assertEqual("indeterminate", result["planningStatus"])
        self.assertEqual("skipped", result["hoursCheck"])
        self.assertTrue(any(c["code"] == "HOURS_UNKNOWN" for c in result["days"][0]["conflicts"]))

    def test_invalid_supply_hours_is_synchronous_400_without_plan(self):
        body = self._body()
        body["patch"] = {"supplyHoursOverride": {
            "poiId": "A",
            "date": DATE,
            "segments": [{"openTime": "20:00", "closeTime": "09:00"}],
        }}

        resp = self.client.post("/plan", json=body)

        self.assertEqual(400, resp.status_code)
        self.assertEqual("INVALID_HOURS_INPUT", resp.get_json()["details"][0]["code"])
        self.assertEqual([], [p.name for p in Path(self.tmp.name).glob("plan_*")])

    def test_supply_hours_date_outside_plan_rejected(self):
        body = self._body()
        body["patch"] = {"supplyHoursOverride": {
            "poiId": "A",
            "date": "2026-12-20",
            "segments": [{"openTime": "09:00", "closeTime": "18:00"}],
        }}

        resp = self.client.post("/plan", json=body)

        self.assertEqual(400, resp.status_code)
        self.assertEqual("INVALID_HOURS_INPUT", resp.get_json()["details"][0]["code"])

    def test_repeated_supply_hours_keeps_history_and_latest_value(self):
        body = self._body()
        body["pois"] = [{
            "poiId": "U", "name": "营业时间未知点", "lat": 0, "lng": 0,
            "kind": "sight", "stayMin": 60,
            "openWindow": {"kind": "unknown", "confidence": "low"},
        }]
        created = self.client.post("/plan", json=body).get_json()
        pid, token = created["planId"], created["ownerToken"]
        self._poll_result(pid, token)

        first = self.client.post(
            f"/plan/{pid}/revise",
            headers={"X-Plan-Owner": token},
            json={"patch": {"supplyHoursOverride": {
                "poiId": "U", "date": DATE,
                "segments": [{"openTime": "09:00", "closeTime": "20:00"}],
            }}},
        )
        pid1 = first.get_json()["planId"]
        self._poll_result(pid1, token)

        second = self.client.post(
            f"/plan/{pid1}/revise",
            headers={"X-Plan-Owner": token},
            json={"patch": {"supplyHoursOverride": {
                "poiId": "U", "date": DATE,
                "segments": [{"openTime": "10:00", "closeTime": "18:00"}],
            }}},
        )
        self.assertEqual(201, second.status_code)
        pid2 = second.get_json()["planId"]
        result = self._poll_result(pid2, token)

        self.assertEqual("feasible", result["planningStatus"])
        patch = self.service.store.read_state(pid2)["request"]["patch"]
        self.assertEqual(2, len(patch["supplyHistory"]))
        self.assertEqual("09:00", patch["supplyHistory"][0]["segments"][0]["openTime"])
        self.assertEqual("10:00", patch["supplyHoursOverride"]["segments"][0]["openTime"])
        self.assertEqual("18:00", patch["supplyHoursOverride"]["segments"][0]["closeTime"])
        self.assertIn("submittedAt", patch["supplyHistory"][0])

    def test_refresh_failed_leg_revises_with_fresh_matrix(self):
        calls = {"count": 0}

        def flaky_matrix(nodes, city_adcode, city_name, budget, day_index):
            calls["count"] += 1
            edges = {}
            for a in nodes:
                for b in nodes:
                    if a["id"] == b["id"]:
                        continue
                    if calls["count"] == 1:
                        walk = {"status": "failed", "reason": "timeout",
                                "distanceM": None, "durationSec": None}
                    else:
                        walk = {"status": "ok", "distanceM": 1000, "durationSec": 600}
                    edges[(a["id"], b["id"])] = {"walk": walk, "drive": None}
            return edges, []

        self.service.matrix_fetcher = flaky_matrix
        body = self._body()
        body["pois"] = body["pois"][:1]
        created = self.client.post("/plan", json=body).get_json()
        first = self._poll_result(created["planId"], created["ownerToken"])
        self.assertEqual("indeterminate", first["planningStatus"])
        self.assertTrue(any(c["code"] == "MATRIX_FAILED" for c in first["days"][0]["conflicts"]))

        revised = self.client.post(
            f"/plan/{created['planId']}/revise",
            headers={"X-Plan-Owner": created["ownerToken"]},
            json={"patch": {}, "refreshFailedDay": 0},
        )
        self.assertEqual(201, revised.status_code)
        second = self._poll_result(
            revised.get_json()["planId"], created["ownerToken"]
        )
        self.assertEqual("feasible", second["planningStatus"])
        self.assertGreaterEqual(calls["count"], 2)

    def test_cancelled_result_has_nullable_integrity_fields(self):
        pid = "plan_cancelled_contract"
        req = {"startDate": DATE, "dayCount": 2, "acceptedAt": "2026-12-14T08:00:00+08:00"}
        state = {"ownerTokenHash": "hash"}
        self.service.store.create(pid, {
            "planId": pid,
            "request": req,
            "ownerTokenHash": "hash",
        })

        self.service._write_cancelled(pid, [], req, state)
        result = self.service.get_result(pid)

        self.assertEqual("cancelled", result["planningStatus"])
        self.assertIsNone(result["dataIntegrity"])
        self.assertIsNone(result["hoursCheck"])
        self.assertEqual([], result["days"])
        self.assertIsNotNone(result["cancelledAt"])

    def test_matrix_phase_cancellation_writes_cancelled_terminal(self):
        def cancelled_fetch(*args, **kwargs):
            raise MatrixCancelled()

        self.service._fetch_matrix = cancelled_fetch
        created = self.client.post("/plan", json=self._body()).get_json()
        result = self._poll_result(created["planId"], created["ownerToken"])

        self.assertEqual("cancelled", result["planningStatus"])
        self.assertIsNone(result["dataIntegrity"])
        self.assertIsNone(result["hoursCheck"])
        self.assertEqual([], result["days"])

    def test_replay_success_does_not_request_matrix(self):
        created = self.client.post("/plan", json=self._body()).get_json()
        pid, token = created["planId"], created["ownerToken"]
        first = self._poll_result(pid, token)
        snapshot_id = list(
            (self.service.store.dir_for(pid) / "snapshots").glob("*.json")
        )[0].stem

        def forbidden_matrix(*args, **kwargs):
            raise AssertionError("replay must not fetch matrix")

        self.service.matrix_fetcher = forbidden_matrix
        resp = self.client.get(
            f"/plan/{pid}?replay={snapshot_id}",
            headers={"X-Plan-Owner": token},
        )

        self.assertEqual(200, resp.status_code)
        self.assertEqual(first, resp.get_json())

    def test_replay_policy_mismatch_returns_409(self):
        created = self.client.post("/plan", json=self._body()).get_json()
        pid, token = created["planId"], created["ownerToken"]
        self._poll_result(pid, token)

        snapshot_files = list((self.service.store.dir_for(pid) / "snapshots").glob("*.json"))
        self.assertTrue(snapshot_files)
        path = snapshot_files[0]
        snap = json.loads(path.read_text(encoding="utf-8"))
        snap["policyVersion"] = 7
        path.write_text(json.dumps(snap, ensure_ascii=False), encoding="utf-8")

        resp = self.client.get(
            f"/plan/{pid}?replay={path.stem}",
            headers={"X-Plan-Owner": token},
        )
        self.assertEqual(409, resp.status_code)
        self.assertEqual("POLICY_VERSION_MISMATCH", resp.get_json()["error"])

    def test_two_day_first_fit_returns_separate_day_matrices(self):
        body = self._body()
        body["dayCount"] = 2
        body["pois"] = [
            {
                "poiId": f"D{i}", "name": f"多天点{i}", "lat": 0, "lng": 0,
                "kind": "sight", "stayMin": 300,
                "openWindow": {"kind": "all_day", "confidence": "high"},
            }
            for i in range(1, 5)
        ]

        created = self.client.post("/plan", json=body).get_json()
        result = self._poll_result(created["planId"], created["ownerToken"])

        self.assertEqual("feasible", result["planningStatus"])
        self.assertEqual(2, len(result["days"]))
        self.assertEqual(["D1", "D2"], [i["poiId"] for i in result["days"][0]["items"]])
        self.assertEqual(["D3", "D4"], [i["poiId"] for i in result["days"][1]["items"]])
        self.assertEqual(2, len(result["matrices"]))
        self.assertEqual(3, len(result["matrices"][0]["nodes"]))
        self.assertEqual(3, len(result["matrices"][1]["nodes"]))

    def test_sequential_revise_accumulates_removed_pois(self):
        created = self.client.post("/plan", json=self._body()).get_json()
        pid, token = created["planId"], created["ownerToken"]
        first = self._poll_result(pid, token)
        self.assertEqual(2, len(first["days"][0]["items"]))

        r1 = self.client.post(
            f"/plan/{pid}/revise",
            headers={"X-Plan-Owner": token},
            json={"patch": {"removedPoiIds": ["A"]}},
        )
        self.assertEqual(201, r1.status_code)
        pid1 = r1.get_json()["planId"]
        second = self._poll_result(pid1, token)
        self.assertEqual(["B"], [i["poiId"] for i in second["days"][0]["items"]])

        r2 = self.client.post(
            f"/plan/{pid1}/revise",
            headers={"X-Plan-Owner": token},
            json={"patch": {"removedPoiIds": ["B"]}},
        )
        self.assertEqual(201, r2.status_code)
        pid2 = r2.get_json()["planId"]
        third = self._poll_result(pid2, token)

        self.assertEqual("feasible", third["planningStatus"])
        self.assertEqual([], third["days"][0]["items"])
        patch = self.service.store.read_state(pid2)["request"]["patch"]
        self.assertEqual(["A", "B"], patch["removedPoiIds"])

    def test_capacity_422_has_no_plan(self):
        body = self._body()
        body["dayCount"] = 1
        # 极小天数 + 超长停留，first-fit 无法容纳。
        for i in range(3):
            body["pois"].append({
                "poiId": f"L{i}", "name": f"L{i}", "lat": 0, "lng": 0,
                "kind": "sight", "stayMin": 480,
                "openWindow": {"kind": "all_day", "confidence": "high"},
            })
        resp = self.client.post("/plan", json=body)
        self.assertEqual(422, resp.status_code)
        data = resp.get_json()
        self.assertEqual("DAY_CAPACITY_EXCEEDED", data["error"])
        self.assertTrue(data["unplacedPoiIds"])
        self.assertIn("diagnostics", data)
        self.assertEqual(39600, data["diagnostics"][0]["dayPackingLimitSec"])
        self.assertIn("enable_taxi", data["actions"])


if __name__ == "__main__":
    unittest.main()
