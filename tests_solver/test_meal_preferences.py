import unittest

from solver.meals import is_main_meal, meal_sequence_penalty, meal_profile, timing_penalty


class MealPreferenceTest(unittest.TestCase):
    def test_hotpot_in_morning_is_penalized(self):
        poi = {"kind": "food", "name": "某某老火锅", "stayMin": 90}
        profile = meal_profile(poi)
        self.assertEqual(profile["kind"], "heavy_meal")
        penalty, message = timing_penalty(poi, 9 * 3600, 10 * 3600 + 30 * 60)
        self.assertGreaterEqual(penalty, 45)
        self.assertIn("上午", message)

    def test_hotpot_at_lunch_is_not_penalized(self):
        poi = {"kind": "food", "name": "某某烧烤", "stayMin": 90}
        penalty, message = timing_penalty(poi, 12 * 3600, 13 * 3600 + 30 * 60)
        self.assertEqual(penalty, 0)
        self.assertIsNone(message)

    def test_breakfast_noodles_at_nine_are_acceptable(self):
        poi = {"kind": "food", "name": "巷口米粉", "stayMin": 45}
        penalty, message = timing_penalty(poi, 9 * 3600, 9 * 3600 + 45 * 60)
        self.assertEqual(penalty, 0)
        self.assertIsNone(message)

    def test_explicit_dinner_slot_mismatch_is_explained(self):
        poi = {
            "kind": "food",
            "name": "指定餐厅",
            "mealPreference": "specified",
            "mealSlot": "dinner",
            "stayMin": 90,
        }
        penalty, message = timing_penalty(poi, 9 * 3600, 10 * 3600 + 30 * 60)
        self.assertGreaterEqual(penalty, 90)
        self.assertIn("晚餐", message)


class MealSequenceTest(unittest.TestCase):
    def test_snack_does_not_count_as_main_meal(self):
        self.assertFalse(is_main_meal({"kind": "food", "name": "奶茶店"}))
        self.assertFalse(is_main_meal({
            "kind": "food", "name": "指定小吃",
            "mealPreference": "specified", "mealSlot": "snack",
        }))
        self.assertTrue(is_main_meal({"kind": "food", "name": "火锅总店"}))

    def test_adjacent_main_meals_are_penalized_without_times(self):
        pois = {
            "lunch": {"poiId": "lunch", "kind": "food", "name": "火锅", "stayMin": 90},
            "dinner": {"poiId": "dinner", "kind": "food", "name": "烧烤", "stayMin": 90},
        }
        penalty, warnings = meal_sequence_penalty(["lunch", "dinner"], pois, [])
        self.assertGreaterEqual(penalty, 100)
        self.assertEqual(warnings[0]["code"], "MEAL_SEQUENCE_TOO_CLOSE")
        self.assertFalse(warnings[0]["hasActivityBetween"])

    def test_sight_between_meals_clears_adjacency_when_gap_is_reasonable(self):
        pois = {
            "lunch": {"poiId": "lunch", "kind": "food", "name": "火锅", "stayMin": 90},
            "park": {"poiId": "park", "kind": "sight", "name": "公园", "stayMin": 180},
            "dinner": {"poiId": "dinner", "kind": "food", "name": "烧烤", "stayMin": 90},
        }
        items = [
            {"poiId": "lunch", "arriveAtSec": 12 * 3600, "leaveAtSec": 13 * 3600 + 30 * 60},
            {"poiId": "park"},
            {"poiId": "dinner", "arriveAtSec": 18 * 3600, "leaveAtSec": 19 * 3600},
        ]
        penalty, warnings = meal_sequence_penalty(["lunch", "park", "dinner"], pois, items)
        self.assertEqual(penalty, 0)
        self.assertEqual(warnings, [])

    def test_snack_between_main_meals_does_not_reset_activity(self):
        pois = {
            "lunch": {"poiId": "lunch", "kind": "food", "name": "火锅", "stayMin": 90},
            "tea": {"poiId": "tea", "kind": "food", "name": "奶茶", "stayMin": 30},
            "dinner": {"poiId": "dinner", "kind": "food", "name": "烧烤", "stayMin": 90},
        }
        penalty, warnings = meal_sequence_penalty(["lunch", "tea", "dinner"], pois, [])
        self.assertGreater(penalty, 0)
        self.assertFalse(warnings[0]["hasActivityBetween"])


if __name__ == "__main__":
    unittest.main()
