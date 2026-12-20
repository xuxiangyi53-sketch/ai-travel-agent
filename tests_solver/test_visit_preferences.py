import unittest

from solver.visit_preferences import visit_profile, visit_timing_penalty


class VisitPreferencesTest(unittest.TestCase):
    def test_night_view_is_penalized_at_noon(self):
        poi = {
            "kind": "sight",
            "name": "洪崖洞夜景观景台",
            "taxonomy": {"primaryCode": "city_leisure", "secondaryCode": "landmark_block"},
            "stayMin": 90,
        }
        self.assertEqual(visit_profile(poi)["preference"], "night")
        penalty, message = visit_timing_penalty(poi, 11 * 3600, 12 * 3600 + 30 * 60)
        self.assertGreaterEqual(penalty, 55)
        self.assertIn("傍晚", message)

    def test_night_view_at_night_is_preferred(self):
        poi = {"kind": "sight", "name": "山城夜景", "stayMin": 90}
        penalty, message = visit_timing_penalty(poi, 19 * 3600, 20 * 3600 + 30 * 60)
        self.assertEqual(penalty, 0)
        self.assertIsNone(message)

    def test_museum_late_arrival_warns_about_last_entry(self):
        poi = {"kind": "sight", "name": "重庆三峡博物馆", "stayMin": 120}
        self.assertEqual(visit_profile(poi)["preference"], "indoor_day")
        penalty, message = visit_timing_penalty(poi, 16 * 3600 + 30 * 60, 18 * 3600 + 30 * 60)
        self.assertGreaterEqual(penalty, 50)
        self.assertIn("最晚入场", message)

    def test_park_afternoon_is_not_strongly_penalized(self):
        poi = {
            "kind": "sight",
            "name": "湿地公园",
            "taxonomy": {"primaryCode": "city_leisure", "secondaryCode": "park_greenway"},
            "stayMin": 120,
        }
        penalty, _ = visit_timing_penalty(poi, 14 * 3600, 16 * 3600)
        self.assertEqual(penalty, 0)
        late_penalty, message = visit_timing_penalty(poi, 17 * 3600, 19 * 3600)
        self.assertGreater(late_penalty, 0)
        self.assertIn("白天", message)

    def test_non_sight_is_ignored(self):
        self.assertIsNone(visit_profile({"kind": "food", "name": "夜景火锅"}))
        self.assertEqual(visit_timing_penalty({"kind": "food"}, 9 * 3600, 10 * 3600), (0, None))


if __name__ == "__main__":
    unittest.main()
