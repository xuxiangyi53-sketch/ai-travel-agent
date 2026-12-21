"""v23 验收清单中跨分类/聚合口径的补充契约测试。"""
import tempfile
import unittest
from pathlib import Path

from solver.conflicts import build_day_conflicts
from solver.enumerate import solve_day
from solver.hours import evaluate_hours, parse_reference_hours
from solver.service import PlanService
from solver.shorten import reduce_min_for_open, shrink_stay_min
from solver.timeline import START_ID, propagate

DATE = "2026-12-14"
START = {"poiId": START_ID, "name": "起点", "lat": 0.0, "lng": 0.0}


def all_day():
    return {
        "kind": "all_day", "segments": [], "weekCoverageComplete": True,
        "confidence": "high",
    }


def poi(pid, window=None, stay=60):
    return {
        "poiId": pid, "name": pid, "lat": 0.0, "lng": 0.0,
        "kind": "sight", "stayMin": stay, "mustGo": False,
        "openWindow": window or all_day(),
    }


def ok_edge(duration=600):
    return {"walk": {"status": "ok", "distanceM": 1000, "durationSec": duration}}


class ClassificationContractTest(unittest.TestCase):
    def test_v_and_u_arrangements_coexist_day_is_indeterminate(self):
        unknown = {"kind": "unknown", "confidence": "low"}
        closed = {
            "kind": "closed_day",
            "confidence": "high",
            "weekCoverageComplete": True,
            "segments": [{
                "openTime": "00:00", "closeTime": "23:59",
                "weekdays": [2, 3, 4, 5, 6, 7],
            }],
        }
        pois = [poi("U", unknown), poi("C", closed)]
        edges = {
            (START_ID, "U"): ok_edge(), ("U", "C"): ok_edge(),
            (START_ID, "C"): ok_edge(), ("C", "U"): ok_edge(),
        }

        day = solve_day(
            day_index=0, date_str=DATE, start=START, pois=pois, edges=edges
        )

        self.assertEqual("indeterminate", day["planningStatus"])
        self.assertEqual(1, day["classCounts"]["U"])
        self.assertEqual(1, day["classCounts"]["V"])

    def test_c_and_u_arrangements_coexist_day_is_feasible_with_uncomputed_count(self):
        pois = [poi("A"), poi("B")]
        edges = {
            (START_ID, "A"): ok_edge(),
            ("A", "B"): {"walk": {"status": "failed", "reason": "no_result"}},
            (START_ID, "B"): ok_edge(),
            ("B", "A"): ok_edge(),
        }

        day = solve_day(
            day_index=0, date_str=DATE, start=START, pois=pois, edges=edges
        )

        self.assertEqual("feasible", day["planningStatus"])
        self.assertEqual(1, day["classCounts"]["C"])
        self.assertEqual(1, day["classCounts"]["U"])
        self.assertEqual(1, day["uncomputedArrangementCount"])
        self.assertEqual("complete", day["dataIntegrity"])


class HoursAndShrinkContractTest(unittest.TestCase):
    def test_multi_segment_weekday_selection(self):
        window = {
            "kind": "open_window_multi",
            "confidence": "high",
            "weekCoverageComplete": True,
            "segments": [
                {"openTime": "10:00", "closeTime": "11:00", "weekdays": [1]},
                {"openTime": "18:00", "closeTime": "21:00", "weekdays": [6]},
            ],
        }

        monday = evaluate_hours(window, "2026-12-14", 9 * 3600, 60)
        saturday = evaluate_hours(window, "2026-12-19", 9 * 3600, 60)

        self.assertEqual(0, monday["selectedSegmentIndex"])
        self.assertEqual(1, saturday["selectedSegmentIndex"])
        self.assertEqual(18 * 3600, saturday["effectiveArriveSec"])

    def test_infeasible_segments_select_largest_slack(self):
        window = {
            "kind": "open_window_multi",
            "confidence": "high",
            "weekCoverageComplete": True,
            "segments": [
                {"openTime": "10:00", "closeTime": "10:01", "weekdays": []},
                {"openTime": "11:00", "closeTime": "11:30", "weekdays": []},
            ],
        }

        result = evaluate_hours(window, DATE, 9 * 3600, 60)

        self.assertEqual("open_violation", result["status"])
        self.assertEqual(1, result["selectedSegmentIndex"])
        self.assertEqual(-1800, result["slackSec"])

    def test_reference_window_keeps_timeline_running_without_unknown_terminal(self):
        ref = parse_reference_hours("09:00-17:00")
        pois = [poi("A", ref), poi("B", ref)]
        edges = {
            (START_ID, "A"): ok_edge(600),
            ("A", "B"): ok_edge(600),
            (START_ID, "B"): ok_edge(600),
            ("B", "A"): ok_edge(600),
        }

        day = solve_day(
            day_index=0, date_str=DATE, start=START, pois=pois, edges=edges
        )

        self.assertEqual("feasible", day["planningStatus"])
        self.assertEqual([], day["unknowns"])
        self.assertEqual([], day["violations"])
        self.assertEqual(2, len(day["items"]))
        for item in day["items"]:
            self.assertTrue(item["hoursReferenceOnly"])
            self.assertIsNotNone(item["leaveAtSec"])

    def test_open_shrink_rounds_up_and_respects_five_minute_floor(self):
        self.assertEqual(1, reduce_min_for_open(-29))
        self.assertEqual(119, shrink_stay_min(120, -29))
        self.assertIsNone(shrink_stay_min(5, -60))

    def test_overtime_can_occur_at_middle_station_and_continue_timeline(self):
        ids = ["A", "B", "C"]
        pois = [poi(pid, stay=480) for pid in ids]
        edges = {
            (START_ID, "A"): ok_edge(600),
            ("A", "B"): ok_edge(3600),
            ("B", "C"): ok_edge(600),
        }

        result = propagate(
            ["A", "B", "C"], date_str=DATE, start=START, pois=pois, edges=edges
        )

        overtime = [v for v in result["violations"] if v["code"] == "STATION_OVERTIME"]
        self.assertEqual("B", overtime[0]["poiId"])
        self.assertEqual("C", result["items"][2]["poiId"])
        self.assertIsNotNone(result["items"][2]["leaveAtSec"])


class MatrixConflictPolicyTest(unittest.TestCase):
    def _conflicts(self, reason, status="failed"):
        day = {
            "poiOrder": ["X"],
            "items": [],
            "violations": [],
            "unknowns": [{"scope": "leg", "refId": f"{START_ID}->X"}],
            "legs": [{
                "fromId": START_ID, "toId": "X", "status": status,
                "reason": reason, "approved": None,
            }],
        }
        return build_day_conflicts(
            day,
            pois=[poi("X")],
            date_str=DATE,
            start=START,
            edges={},
            taxi_allowed=False,
            walk_max_m=3000,
        )

    def test_invalid_key_does_not_show_retry(self):
        actions = {
            o["action"]
            for c in self._conflicts("invalid_key")
            for o in c["options"]
        }
        self.assertNotIn("retry_matrix", actions)
        self.assertIn("delete", actions)

    def test_timeout_shows_retry(self):
        actions = {
            o["action"]
            for c in self._conflicts("timeout")
            for o in c["options"]
        }
        self.assertIn("retry_matrix", actions)

    def test_drive_override_is_not_recommended_again(self):
        day = {
            "poiOrder": ["X"],
            "items": [],
            "violations": [],
            "unknowns": [{"scope": "leg", "refId": f"{START_ID}->X"}],
            "legs": [{
                "fromId": START_ID, "toId": "X", "status": "failed",
                "reason": "timeout", "approved": None,
            }],
        }
        conflicts = build_day_conflicts(
            day,
            pois=[poi("X")],
            date_str=DATE,
            start=START,
            edges={},
            taxi_allowed=True,
            walk_max_m=3000,
            patch={"legOverrides": [{
                "fromId": START_ID, "toId": "X", "mode": "drive",
            }]},
        )
        actions = {o["action"] for c in conflicts for o in c["options"]}
        self.assertNotIn("drive_leg", actions)

    def test_same_poi_two_violations_merge_card_but_keep_data(self):
        day = {
            "poiOrder": ["X"],
            "items": [{"poiId": "X", "stayMin": 120}],
            "violations": [
                {"code": "OPEN_HOURS_VIOLATION", "poiId": "X", "slackSec": -60},
                {"code": "STATION_OVERTIME", "poiId": "X", "slackSec": -120},
            ],
            "unknowns": [],
            "legs": [],
        }
        conflicts = build_day_conflicts(
            day,
            pois=[poi("X")],
            date_str=DATE,
            start=START,
            edges={},
            taxi_allowed=False,
            walk_max_m=3000,
        )

        self.assertEqual(1, len(conflicts))
        self.assertEqual("STATION_OVERTIME", conflicts[0]["code"])
        self.assertEqual(-120, conflicts[0]["slackSec"])
        self.assertIn("shrink_stay", {o["action"] for o in conflicts[0]["options"]})
        self.assertEqual(2, len(day["violations"]))


class AggregateContractTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.service = PlanService(Path(self.tmp.name))

    def tearDown(self):
        self.service.executor.shutdown(wait=True, cancel_futures=True)
        self.tmp.cleanup()

    def _aggregate(self, days):
        req = {
            "dayCount": len(days),
            "startDate": DATE,
            "acceptedAt": "2026-12-14T08:00:00+08:00",
            "city": "测试市",
            "start": {"name": "起点", "lat": 0, "lng": 0},
        }
        return self.service._aggregate("plan_test", req, days, [], [], None)

    def test_empty_days_are_skipped_when_aggregating_integrity(self):
        result = self._aggregate([
            {
                "empty": True, "planningStatus": "feasible",
                "dataIntegrity": "complete", "hoursCheck": "executed",
            },
            {
                "empty": False, "planningStatus": "indeterminate",
                "dataIntegrity": "partial", "hoursCheck": "partially_checked",
            },
        ])

        self.assertEqual("indeterminate", result["planningStatus"])
        self.assertEqual("partial", result["dataIntegrity"])
        self.assertEqual("partially_checked", result["hoursCheck"])

    def test_infeasible_day_has_priority_over_indeterminate_day(self):
        result = self._aggregate([
            {
                "empty": False, "planningStatus": "infeasible",
                "dataIntegrity": "complete", "hoursCheck": "executed",
            },
            {
                "empty": False, "planningStatus": "indeterminate",
                "dataIntegrity": "partial", "hoursCheck": "partially_checked",
            },
        ])

        self.assertEqual("infeasible", result["planningStatus"])
        self.assertEqual("policy_search_exhausted", result["infeasibilityScope"])
        self.assertFalse(result["provenHardImpossibility"])


if __name__ == "__main__":
    unittest.main()
