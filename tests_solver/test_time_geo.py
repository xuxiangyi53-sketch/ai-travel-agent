import unittest
from datetime import datetime, timezone

from solver.timeutil import (
    hhmm_to_sec,
    sec_to_hhmm,
    iso_weekday,
    parse_iso_datetime,
    accepted_at_boundary,
    same_local_date,
)
from solver.geo import (
    haversine_m, normalize_city_name, city_cache_key, same_city_by_adcode,
)


class TimeUtilTest(unittest.TestCase):
    def test_hhmm_and_format(self):
        self.assertEqual(9 * 3600 + 30 * 60, hhmm_to_sec("09:30"))
        self.assertEqual("20:00", sec_to_hhmm(72000))
        self.assertIsNone(sec_to_hhmm(None))

    def test_iso_weekday_monday_to_sunday(self):
        self.assertEqual(1, iso_weekday("2026-12-14"))
        self.assertEqual(7, iso_weekday("2026-12-20"))

    def test_naive_iso_is_shanghai(self):
        dt = parse_iso_datetime("2026-12-14T08:00:00")
        self.assertEqual("Asia/Shanghai", dt.tzinfo.key)

    def test_boundary_uses_shanghai_instant(self):
        # 01:00 UTC == 09:00 Shanghai，整点拒绝。
        utc_nine = datetime(2026, 12, 14, 1, 0, 0, tzinfo=timezone.utc)
        utc_before = datetime(2026, 12, 14, 0, 59, 59, tzinfo=timezone.utc)
        self.assertTrue(accepted_at_boundary(utc_nine))
        self.assertFalse(accepted_at_boundary(utc_before))
        self.assertTrue(same_local_date(utc_nine, "2026-12-14"))


class GeoTest(unittest.TestCase):
    def test_zero_distance(self):
        p = {"lat": 22.0, "lng": 100.0}
        self.assertEqual(0, haversine_m(p, p))

    def test_one_latitude_degree_about_111km(self):
        a = {"lat": 22.0, "lng": 100.0}
        b = {"lat": 23.0, "lng": 100.0}
        d = haversine_m(a, b)
        self.assertGreater(d, 110_000)
        self.assertLess(d, 112_000)

    def test_city_normalize_and_cache_key(self):
        self.assertEqual("普洱", normalize_city_name("普洱市 "))
        self.assertEqual("adcode:530800", city_cache_key("530800", "普洱市"))
        self.assertEqual("name:普洱", city_cache_key(None, "普洱市"))
        self.assertFalse(same_city_by_adcode("530802", "532800"))
        self.assertTrue(same_city_by_adcode("110101", "110105"))
        self.assertIsNone(same_city_by_adcode("test", "530800"))


if __name__ == "__main__":
    unittest.main()
