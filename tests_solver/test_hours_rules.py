import unittest

from solver.hours import (
    evaluate_hours, apply_supply_hours, apply_force_open_today,
    parse_reference_hours,
)

DATE = "2026-12-14"  # Monday
NINE = 9 * 3600
TEN = 10 * 3600


def window(segments, complete=True, kind="open_window", confidence="high"):
    return {
        "kind": kind,
        "confidence": confidence,
        "weekCoverageComplete": complete,
        "segments": segments,
    }


class EvaluateHoursTest(unittest.TestCase):
    def test_wait_until_open(self):
        w = window([{"openTime": "11:00", "closeTime": "20:00", "weekdays": [1]}])
        r = evaluate_hours(w, DATE, NINE, 60)
        self.assertEqual("open", r["status"])
        self.assertEqual(2 * 3600, r["waitSec"])
        self.assertEqual(11 * 3600 + 3600, r["leaveAtSec"])

    def test_cross_midnight_is_unknown_not_violation(self):
        w = window([{"openTime": "22:00", "closeTime": "02:00", "weekdays": [1]}])
        r = evaluate_hours(w, DATE, TEN, 60)
        self.assertEqual("unknown", r["status"])
        self.assertEqual("invalid_or_cross_midnight", r["reason"])

    def test_low_confidence_is_unknown(self):
        r = evaluate_hours(
            {"kind": "all_day", "confidence": "low"}, DATE, NINE, 60
        )
        self.assertEqual("unknown", r["status"])

    def test_incomplete_coverage_missing_today_is_unknown(self):
        w = window(
            [{"openTime": "10:00", "closeTime": "18:00", "weekdays": [2]}],
            complete=False,
        )
        r = evaluate_hours(w, DATE, NINE, 60)
        self.assertEqual("unknown", r["status"])
        self.assertEqual("week_coverage_incomplete", r["reason"])

    def test_incomplete_daily_segment_does_not_become_hard_violation(self):
        w = {
            "kind": "open_window",
            "confidence": "medium",
            "weekCoverageComplete": False,
            "segments": [{"openTime": "10:00", "closeTime": "11:00", "weekdays": []}],
        }

        result = evaluate_hours(w, DATE, NINE, 120)

        self.assertEqual("unknown", result["status"])
        self.assertEqual("week_coverage_incomplete", result["reason"])

    def test_reference_hours_use_soft_window_without_hard_open_verdict(self):
        w = parse_reference_hours("09:00-17:00")

        result = evaluate_hours(w, DATE, NINE, 60)

        self.assertEqual("open_reference", result["status"])
        self.assertTrue(result["referenceOnly"])
        self.assertIsNone(result["reason"])
        self.assertEqual(10 * 3600, result["leaveAtSec"])
        self.assertIsNotNone(result["slackSec"])

    def test_reference_close_risk_is_not_deterministic_violation(self):
        w = parse_reference_hours("09:00-17:00")

        result = evaluate_hours(w, DATE, 16 * 3600, 120)

        self.assertEqual("open_reference", result["status"])
        self.assertEqual("reference_close_risk", result["reason"])
        self.assertLess(result["slackSec"], 0)

    def test_parse_simple_reference_hours_and_keep_week_schedule_unconfirmed(self):
        parsed = parse_reference_hours("08:30-17:30")
        self.assertEqual("open_window", parsed["kind"])
        self.assertTrue(parsed["referenceOnly"])
        self.assertFalse(parsed["weekCoverageComplete"])
        self.assertEqual("08:30", parsed["segments"][0]["openTime"])

        weekday = parse_reference_hours("周一至周五 09:00-18:00")
        self.assertEqual("unknown", weekday["kind"])
        self.assertEqual("schedule_needs_confirmation", weekday["unknownReason"])
        self.assertEqual("周一至周五 09:00-18:00", weekday["rawText"])

        self.assertIsNone(parse_reference_hours(""))

    def test_complete_coverage_missing_today_is_closed(self):
        w = window([
            {"openTime": "10:00", "closeTime": "18:00",
             "weekdays": [2, 3, 4, 5, 6, 7]}
        ], complete=True)
        r = evaluate_hours(w, DATE, NINE, 60)
        self.assertEqual("closed_day", r["status"])

    def test_over_close_is_deterministic_violation(self):
        w = window([{"openTime": "09:00", "closeTime": "10:00", "weekdays": [1]}])
        r = evaluate_hours(w, DATE, NINE, 90)
        self.assertEqual("open_violation", r["status"])
        self.assertEqual(-30 * 60, r["slackSec"])


class SupplyOverrideTest(unittest.TestCase):
    def test_date_mismatch_rejected(self):
        with self.assertRaises(ValueError):
            apply_supply_hours(
                None,
                {"date": "2026-12-15",
                 "segments": [{"openTime": "09:00", "closeTime": "20:00"}]},
                DATE,
            )

    def test_same_day_segment_is_weekday_scoped(self):
        out = apply_supply_hours(
            None,
            {"date": DATE,
             "segments": [{"openTime": "09:00", "closeTime": "20:00"}]},
            DATE,
        )
        self.assertEqual("user", out["confidence"])
        self.assertEqual([1], out["segments"][0]["weekdays"])
        self.assertFalse(out["weekCoverageComplete"])
        self.assertEqual("unknown", out["originalConflict"]["originalState"])

    def test_force_open_keeps_closed_original_audit(self):
        original = window(
            [{"openTime": "10:00", "closeTime": "18:00", "weekdays": [2]}],
            complete=True,
        )
        out = apply_force_open_today(original, {"date": DATE}, DATE)

        self.assertTrue(out["declaredByUser"])
        self.assertEqual("force_open_today", out["overrideKind"])
        self.assertEqual("CLOSED_DAY", out["originalConflict"]["code"])
        self.assertEqual(original["segments"], out["originalConflict"]["window"]["segments"])


if __name__ == "__main__":
    unittest.main()
