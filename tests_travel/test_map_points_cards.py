import unittest

import app


class MapPointsCardsEnvelopeTest(unittest.TestCase):
    """v2 cards envelope（sights/foods/hotels 分组）应被纳入地图点位。"""

    def _outputs(self):
        return {
            "cards": {
                "cards": [
                    {
                        "type": "sights",
                        "items": [
                            {
                                "name": "洪崖洞",
                                "location": "106.579,29.562",
                                "lng": 106.579,
                                "lat": 29.562,
                                "address": "嘉陵江滨江路88号",
                                "rating": 4.8,
                                "openTime": "24小时营业",
                                "image": "http://store.example/a.jpg",
                                "primaryCategoryName": "自然风光",
                                "tags": "4A景区",
                                "mustVisit": True,
                                "feeInfo": {"price": None, "type": "unknown"},
                                "cost": None,
                            }
                        ],
                    },
                    {
                        "type": "foods",
                        "items": [
                            {"name": "老火锅", "location": "106.600,29.550", "lng": 106.6, "lat": 29.55}
                        ],
                    },
                    {
                        "type": "hotels",
                        "items": [
                            {"name": "某酒店", "location": "106.700,29.570", "lng": 106.7, "lat": 29.57}
                        ],
                    },
                    # weather / route 分组不产生地图点位
                    {"type": "weather", "data": {"advice": []}},
                    {"type": "route", "data": {"summary": "x"}},
                ]
            }
        }

    def test_cards_groups_become_points_with_coords(self):
        pts = app.build_map_points(self._outputs(), "")
        self.assertEqual(len(pts), 3)
        by_name = {p["name"]: p for p in pts}
        self.assertEqual(by_name["洪崖洞"]["kind"], "景点")
        self.assertEqual(by_name["老火锅"]["kind"], "美食")
        self.assertEqual(by_name["某酒店"]["kind"], "酒店")
        for point in pts:
            self.assertIsInstance(point["location"], list)
            self.assertEqual(len(point["location"]), 2)
        # 景点带图片与必去标记
        sight = by_name["洪崖洞"]
        self.assertTrue(sight["planned"])
        self.assertEqual(sight["photos"], [{"url": "http://store.example/a.jpg"}])

    def test_cards_weather_fallback(self):
        cards = {"cards": [
            {"type": "weather", "data": {
                "available": True,
                "advice": ["实时：阴，8℃，湿度70%"],
                "days": [{"date": "2026-12-27", "temp_min": 5, "temp_max": 11}],
            }},
            {"type": "sights", "items": [{"name": "A"}]},
        ]}
        w = app._cards_weather(cards)
        self.assertIsNotNone(w)
        self.assertTrue(w["available"])
        self.assertIn("湿度70%", w["advice"][0])
        self.assertIsNone(app._cards_weather(None))

    def test_missing_location_does_not_crash(self):
        outputs = {"cards": {"cards": [
            {"type": "sights", "items": [{"name": "无坐标点"}]}
        ]}}
        pts = app.build_map_points(outputs, "")
        self.assertEqual(len(pts), 1)
        self.assertIsNone(pts[0]["location"])


if __name__ == "__main__":
    unittest.main()
