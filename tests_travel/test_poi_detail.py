import unittest

from travel_poi_detail import parse_poi_detail


class PoiDetailParseTest(unittest.TestCase):
    def test_parse_food_dishes_photos_and_children(self):
        detail = parse_poi_detail({
            "status": "1",
            "pois": [{
                "id": "B1",
                "name": "测试火锅",
                "type": "餐饮服务;中餐厅;火锅店",
                "keytag": "火锅",
                "tag": "麻辣牛肉,冰汤圆、火锅",
                "address": "地址",
                "tel": "023-123",
                "biz_ext": {"rating": "4.8", "cost": "71.00", "opentime2": "10:00-01:00"},
                "photos": [{"url": "https://example.com/a.jpg"}, "https://example.com/b.jpg"],
                "children": [{"name": "包间区", "type": "服务设施"}],
            }],
        })
        self.assertEqual(detail["tags"], ["麻辣牛肉", "冰汤圆", "火锅"])
        self.assertEqual(detail["photos"], [
            "https://example.com/a.jpg",
            "https://example.com/b.jpg",
        ])
        self.assertEqual(detail["children"][0]["name"], "包间区")
        self.assertEqual(detail["cost"], "71.00")

    def test_booking_hints_only_keep_explicit_ticket_text(self):
        detail = parse_poi_detail({
            "status": "1",
            "pois": [{
                "id": "B2",
                "name": "测试景点",
                "tag": "历史建筑",
                "children": [{"name": "成人票40元", "tag": ["需预约"]}],
            }],
        })
        self.assertIn("成人票40元", detail["bookingHints"])
        self.assertIn("需预约", detail["bookingHints"])
        self.assertNotIn("历史建筑", detail["bookingHints"])

    def test_empty_pois_raises(self):
        from travel_poi_detail import PoiDetailError
        with self.assertRaises(PoiDetailError):
            parse_poi_detail({"status": "1", "pois": []})


if __name__ == "__main__":
    unittest.main()
