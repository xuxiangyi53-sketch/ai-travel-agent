import unittest
from datetime import datetime

from solver.planning import (
    merge_pois,
    assign_days_first_fit,
    validate_request,
)
from solver.timeutil import tzinfo


def poi(pid, name=None, stay=60, **extra):
    return {
        "poiId": pid,
        "name": name or pid,
        "lat": 22.0,
        "lng": 100.0,
        "stayMin": stay,
        **extra,
    }


class MergePoisTest(unittest.TestCase):
    def test_duplicate_close_same_name_merges_must_go_and_user_stay(self):
        merged, warnings = merge_pois([
            poi("A", "洗马河公园", 60, mustGo=False, stayMinSource="user"),
            poi("B", "洗马河公园", 90, mustGo=True, stayMinSource="user"),
        ])
        self.assertEqual(1, len(merged))
        self.assertTrue(merged[0]["mustGo"])
        self.assertEqual(90, merged[0]["stayMin"])
        self.assertEqual("user", merged[0]["stayMinSource"])
        self.assertEqual(["B"], [x["poiId"] for x in merged[0]["mergedFrom"]])
        self.assertEqual([], warnings)

    def test_start_duplicate_emits_warning(self):
        start = {"name": "起点", "lat": 22.0, "lng": 100.0}
        _, warnings = merge_pois([poi("A", "起点旁")], start)
        self.assertIn("DUPLICATE_START_POI", warnings)


class FirstFitTest(unittest.TestCase):
    start = {"lat": 22.0, "lng": 100.0}

    def test_unspecified_points_fill_days_in_order(self):
        pois = [poi(f"P{i}", stay=300) for i in range(5)]
        assignment, unplaced = assign_days_first_fit(
            pois, 2, self.start, taxi_allowed=False
        )
        self.assertEqual(2, len(assignment[0]))
        self.assertEqual(2, len(assignment[1]))
        self.assertEqual(["P4"], unplaced)

    def test_specified_day_is_respected(self):
        pois = [
            poi("FIXED", stay=60, dayIndex=1),
            poi("A", stay=60),
            poi("B", stay=60),
        ]
        assignment, unplaced = assign_days_first_fit(pois, 2, self.start)
        self.assertEqual(["FIXED"], assignment[1])
        self.assertEqual(["A", "B"], assignment[0])
        self.assertEqual([], unplaced)

    def test_balance_mode_spreads_short_stops_across_requested_days(self):
        pois = [poi(f"P{i}", stay=120) for i in range(4)]
        assignment, unplaced = assign_days_first_fit(
            pois, 2, self.start, balance_across_days=True
        )
        self.assertEqual(["P0", "P2"], assignment[0])
        self.assertEqual(["P1", "P3"], assignment[1])
        self.assertEqual([], unplaced)

    def test_daily_quotas_spread_meals_and_sights(self):
        pois = []
        for day in range(2):
            pois.extend([
                poi(f"F{day}A", stay=90, kind="food"),
                poi(f"S{day}A", stay=120, kind="sight"),
                poi(f"F{day}B", stay=90, kind="food"),
                poi(f"S{day}B", stay=120, kind="sight"),
            ])
        assignment, unplaced = assign_days_first_fit(
            pois,
            2,
            self.start,
            balance_across_days=True,
            daily_quotas={"meals": 2, "minSights": 2, "maxSights": 3},
        )
        self.assertEqual([], unplaced)
        for ids in assignment.values():
            kinds = [next(p["kind"] for p in pois if p["poiId"] == pid) for pid in ids]
            self.assertEqual(2, kinds.count("food"))
            self.assertEqual(2, kinds.count("sight"))

    def test_daily_budget_sec_keeps_overload_poi_unplaced(self):
        pois = [poi("A", stay=20), poi("B", stay=20)]
        assignment, unplaced = assign_days_first_fit(
            pois, 1, self.start, daily_budget_sec=1800
        )
        self.assertEqual(1, len(assignment[0]))
        self.assertEqual(["B"], unplaced)

    def test_daily_sight_max_is_enforced_in_quota_mode(self):
        pois = [poi(f"S{i}", stay=90, kind="sight") for i in range(7)]
        assignment, unplaced = assign_days_first_fit(
            pois,
            2,
            self.start,
            balance_across_days=True,
            daily_quotas={"maxSights": 3},
        )
        self.assertEqual(3, sum(1 for pid in assignment[0] if pid.startswith("S")))
        self.assertEqual(3, sum(1 for pid in assignment[1] if pid.startswith("S")))
        self.assertEqual(1, len(unplaced))


class RequestValidationTest(unittest.TestCase):
    def test_poi_from_other_city_is_rejected_when_adcodes_known(self):
        req = {
            "city": "普洱市",
            "startDate": "2026-12-15",
            "dayCount": 1,
            "start": {
                "name": "普洱学院", "lat": 22.77, "lng": 100.96,
                "adcode": "530800",
            },
            "pois": [poi("BN", "中科院植物园", adcode="532800")],
        }

        errors, _, _ = validate_request(
            req, datetime(2026, 12, 15, 8, 0, tzinfo=tzinfo())
        )

        self.assertEqual("POI_OUT_OF_CITY", errors[0]["code"])
        self.assertEqual("BN", errors[0]["poiId"])

    def test_same_city_district_adcodes_are_accepted(self):
        req = {
            "city": "普洱市",
            "startDate": "2026-12-15",
            "dayCount": 1,
            "start": {"name": "起点", "lat": 22.77, "lng": 100.96, "adcode": "530802"},
            "pois": [poi("P", "洗马河公园", adcode="530802")],
        }

        errors, _, _ = validate_request(
            req, datetime(2026, 12, 15, 8, 0, tzinfo=tzinfo())
        )

        self.assertFalse(any(e["code"] == "POI_OUT_OF_CITY" for e in errors))

    def test_missing_adcode_does_not_false_reject_manual_coordinates(self):
        req = {
            "city": "普洱市",
            "startDate": "2026-12-15",
            "dayCount": 1,
            "start": {"name": "起点", "lat": 22.77, "lng": 100.96},
            "pois": [poi("P", "手动点")],
        }

        errors, _, _ = validate_request(
            req, datetime(2026, 12, 15, 8, 0, tzinfo=tzinfo())
        )

        self.assertFalse(any(e["code"] == "POI_OUT_OF_CITY" for e in errors))

    def test_invalid_core_fields_and_clamping(self):
        accepted = datetime(2026, 12, 15, 8, 0, 0, tzinfo=tzinfo())
        req = {
            "startDate": "2026-12-15",
            "dayCount": 4,
            "start": {"name": "起点"},
            "pois": [],
            "walkMaxM": 10,
        }
        errors, warnings, clamped = validate_request(req, accepted)
        codes = {e["code"] for e in errors}
        self.assertIn("INVALID_DAY_COUNT", codes)
        self.assertIn("START_INVALID", codes)
        self.assertIn("NO_POIS", codes)
        self.assertEqual(500, clamped["walkMaxM"])
        self.assertTrue(any("walkMaxM" in w for w in warnings))


if __name__ == "__main__":
    unittest.main()
