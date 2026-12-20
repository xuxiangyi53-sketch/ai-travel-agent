"""v23 七个固定快照的离线核心测试。运行：.venv/bin/python -m unittest discover -s tests_solver"""
from __future__ import annotations

import unittest

from solver.enumerate import solve_day
from solver.shorten import build_overtime_shrink_patch, gain_for_shrink
from solver.timeline import START_ID, propagate

DATE = "2026-12-14"  # 周一
START = {"poiId": START_ID, "name": "起点", "lat": 0.0, "lng": 0.0}


def all_day():
    return {"kind": "all_day", "segments": [], "weekCoverageComplete": True, "confidence": "high"}


def hours(open_t, close_t, weekdays=None, kind="open_window"):
    return {
        "kind": kind,
        "segments": [{"openTime": open_t, "closeTime": close_t, "weekdays": weekdays or []}],
        "weekCoverageComplete": True,
        "confidence": "high",
    }


def poi(pid, stay=120, window=None, kind="sight", must_go=False):
    return {
        "poiId": pid, "name": pid, "lat": 0.0, "lng": 0.0, "kind": kind,
        "stayMin": stay, "mustGo": must_go, "openWindow": window or all_day(),
    }


def edge(duration=600, distance=1000, status="ok", mode="walk"):
    cell = {"distanceM": distance, "durationSec": duration, "status": status}
    return {mode: cell}


def linear_edges(ids, duration=600, distance=1000):
    nodes = [START_ID, *ids]
    return {(a, b): edge(duration, distance) for a, b in zip(nodes, nodes[1:])}


def complete_edges(ids, duration=600, distance=1000):
    nodes = [START_ID, *ids]
    return {(a, b): edge(duration, distance) for a in nodes for b in nodes if a != b}


class GoldenSnapshots(unittest.TestCase):
    def test_01_happy_path(self):
        ids = ["A", "B"]
        pois = [poi("A", 120, kind="sight"), poi("B", 90, kind="food")]
        edges = linear_edges(ids, duration=600)
        edges[("A", "B")] = edge(700, 1200)
        day = solve_day(day_index=0, date_str=DATE, start=START, pois=pois, edges=edges)
        self.assertEqual("feasible", day["planningStatus"])
        self.assertEqual("complete", day["dataIntegrity"])
        self.assertEqual("executed", day["hoursCheck"])
        self.assertEqual(0, day["permIndex"])
        self.assertEqual(46300, day["finishAt"])
        self.assertEqual(33000, day["items"][0]["arriveAtSec"])
        self.assertEqual(40200, day["items"][0]["leaveAtSec"])

    def test_02_wait_and_open_violation_diagnostic(self):
        ids = ["M", "N"]
        pois = [
            poi("M", 120, hours("11:00", "12:00")),
            poi("N", 40, all_day(), kind="other"),
        ]
        edges = linear_edges(ids, 600)
        result = propagate(
            ids, date_str=DATE, start=START, pois=pois, edges=edges,
        )
        m, n = result["items"]
        self.assertEqual(33000, m["arriveAtSec"])
        self.assertEqual(39600, m["effectiveArriveSec"])
        self.assertEqual(6600, m["waitSec"])
        self.assertEqual(46800, m["leaveAtSec"])
        self.assertTrue(m["hypotheticalAfterViolation"])
        self.assertTrue(n["hypotheticalAfterViolation"])
        codes = [v["code"] for v in result["violations"]]
        self.assertIn("OPEN_HOURS_VIOLATION", codes)
        self.assertEqual(-3600, result["violations"][0]["slackSec"])

    def test_03_closed_day_v_with_prior_violation(self):
        ids = ["A", "C"]
        closed = {
            "kind": "closed_day",
            "segments": [{"openTime": "00:00", "closeTime": "23:59", "weekdays": [2, 3, 4, 5, 6, 7]}],
            "weekCoverageComplete": True,
            "confidence": "high",
        }
        pois = [poi("A", 120, hours("10:00", "11:00")), poi("C", 60, closed)]
        edges = complete_edges(ids, 600)
        day = solve_day(day_index=0, date_str=DATE, start=START, pois=pois, edges=edges)
        self.assertEqual("infeasible", day["planningStatus"])
        # V 排序会优先选违规条数更少的排列；前置违规保留按固定顺序传播单独断言。
        ordered = propagate(["A", "C"], date_str=DATE, start=START, pois=pois, edges=edges)
        codes = [v["code"] for v in ordered["violations"]]
        self.assertIn("OPEN_HOURS_VIOLATION", codes)
        self.assertIn("CLOSED_DAY", codes)
        self.assertIsNone(ordered["finishAt"])
        self.assertIsNone(day["finishAt"])
        self.assertEqual("policy_search_exhausted", day["infeasibilityScope"])
        self.assertFalse(day["provenHardImpossibility"])
        self.assertIn("greedy_segment_selection", day["searchLimitations"])

    def test_04_unknown_integrity_and_not_computed(self):
        # 单 unknown：唯一进入路段成功，dataIntegrity=complete，hours=skipped。
        u = poi("U1", 60, {"kind": "unknown", "confidence": "low"})
        day1 = solve_day(
            day_index=0, date_str=DATE, start=START, pois=[u],
            edges={(START_ID, "U1"): edge(600)},
        )
        self.assertEqual("indeterminate", day1["planningStatus"])
        self.assertEqual("complete", day1["dataIntegrity"])
        self.assertEqual("skipped", day1["hoursCheck"])
        self.assertIsNone(day1["finishAt"])

        # unknown 后还有点：后续 leg not_computed，且不计 failed。
        ids = ["U2", "N2"]
        pois = [
            poi("U2", 60, {"kind": "unknown", "confidence": "low"}),
            poi("N2", 40, all_day()),
        ]
        edges = {(START_ID, "U2"): edge(600), ("U2", "N2"): edge(600)}
        day2 = solve_day(day_index=1, date_str=DATE, start=START, pois=pois, edges=edges)
        statuses = {(l["fromId"], l["toId"]): l["status"] for l in day2["legs"]}
        self.assertEqual("ok", statuses[(START_ID, "U2")])
        self.assertEqual("not_computed", statuses[("U2", "N2")])
        notes = " ".join(u.get("note", "") for u in day2["unknowns"])
        self.assertIn("上游未知营业时间", notes)

    def test_05_failed_then_drive_override(self):
        x = poi("X", 40, all_day(), kind="other")
        walk_failed = {"walk": {"status": "failed", "reason": "no_result"}}
        drive_ok = {"drive": {"distanceM": 4000, "durationSec": 600, "status": "ok"}}
        edges = {(START_ID, "X"): {**walk_failed, **drive_ok}}

        first = solve_day(
            day_index=0, date_str=DATE, start=START, pois=[x], edges=edges,
            taxi_allowed=False,
        )
        self.assertEqual("indeterminate", first["planningStatus"])
        self.assertEqual("partial", first["dataIntegrity"])

        second = solve_day(
            day_index=0, date_str=DATE, start=START, pois=[x], edges=edges,
            taxi_allowed=False,
            patch={"legOverrides": [{"fromId": START_ID, "toId": "X", "mode": "drive"}]},
        )
        self.assertEqual("feasible", second["planningStatus"])
        leg = second["legs"][0]
        self.assertEqual("drive", leg["approved"])
        self.assertEqual("user override", leg["reason"])
        self.assertEqual(35400, second["finishAt"])

    def test_06_overtime_multi_shrink_verified(self):
        ids = [f"P{i}" for i in range(1, 7)]
        pois = [poi(pid, 120) for pid in ids]
        edges = complete_edges(ids, 600)
        day = solve_day(day_index=0, date_str=DATE, start=START, pois=pois, edges=edges)
        self.assertEqual("infeasible", day["planningStatus"])
        self.assertEqual(79200, day["finishAt"])
        self.assertEqual("STATION_OVERTIME", day["violations"][-1]["code"])

        context = {
            "date_str": DATE, "start": START, "pois": pois, "edges": edges,
            "taxi_allowed": False, "walk_max_m": 3000, "patch": None,
        }
        patch = build_overtime_shrink_patch(context, day["poiOrder"], day)
        self.assertEqual("ok", patch["status"])
        self.assertEqual(
            [{"poiId": "P5", "stayMin": 115}, {"poiId": "P6", "stayMin": 5}],
            sorted(patch["overrides"], key=lambda x: x["poiId"]),
        )
        self.assertEqual(72000, patch["finalLeaveSec"])

    def test_07_gated_predecessor_gain_zero(self):
        ids = ["P", "G"]
        late = hours("18:31", "21:00")
        pois = [poi("P", 60), poi("G", 90, late, kind="food")]
        edges = complete_edges(ids, 600)
        # S->P=1800, P->G=600；覆盖默认值。
        edges[(START_ID, "P")] = edge(1800, 2000)
        day = solve_day(day_index=0, date_str=DATE, start=START, pois=pois, edges=edges)
        overtime = [v for v in day["violations"] if v["code"] == "STATION_OVERTIME"]
        self.assertTrue(overtime)
        self.assertEqual(-60, overtime[0]["slackSec"])

        context = {
            "date_str": DATE, "start": START, "pois": pois, "edges": edges,
            "taxi_allowed": False, "walk_max_m": 3000, "patch": None,
        }
        gain_p = gain_for_shrink(context, day["poiOrder"], day, "P", 5, measure_poi_id="G")
        self.assertEqual(0, gain_p)

        patch = build_overtime_shrink_patch(context, day["poiOrder"], day)
        self.assertEqual("ok", patch["status"])
        self.assertEqual([{"poiId": "G", "stayMin": 89}], patch["overrides"])
        self.assertEqual(72000, patch["finalLeaveSec"])


if __name__ == "__main__":
    unittest.main()
