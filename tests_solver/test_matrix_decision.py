import unittest

from solver.matrix import decide_leg, cache_fresh, request_hash
from solver.constants import CACHE_TTL_SEC


def mode(status="ok", distance=1000, duration=600, **extra):
    return {"status": status, "distanceM": distance, "durationSec": duration, **extra}


class DecideLegTest(unittest.TestCase):
    def test_short_walk_adopted(self):
        d = decide_leg({"walk": mode(distance=800, duration=600)}, taxi_allowed=True,
                       override_mode=None, walk_max_m=3000)
        self.assertEqual("walk", d["approved"])
        self.assertFalse(d["upgraded"])

    def test_long_walk_upgrades_to_drive_when_allowed(self):
        edge = {"walk": mode(distance=4000, duration=3000),
                "drive": mode(distance=4200, duration=900)}
        d = decide_leg(edge, taxi_allowed=True, override_mode=None, walk_max_m=3000)
        self.assertEqual("drive", d["approved"])
        self.assertTrue(d["upgraded"])
        self.assertEqual("walk_over_limit", d["reason"])

    def test_long_walk_without_taxi_still_returns_walk_with_limit_flag(self):
        d = decide_leg(
            {"walk": mode(distance=4000, duration=3000), "drive": None},
            taxi_allowed=False, override_mode=None, walk_max_m=3000,
        )
        self.assertEqual("walk", d["approved"])
        self.assertTrue(d["overLimit"])
        self.assertEqual("walk_over_limit", d["reason"])

    def test_failed_walk_can_upgrade_drive(self):
        edge = {"walk": mode("failed", None, None, reason="timeout"),
                "drive": mode(distance=2000, duration=600)}
        d = decide_leg(edge, taxi_allowed=True, override_mode=None, walk_max_m=3000)
        self.assertEqual("drive", d["approved"])
        self.assertEqual("walk_no_result", d["reason"])

    def test_user_drive_override_missing_result_fails(self):
        d = decide_leg(
            {"walk": mode(), "drive": None},
            taxi_allowed=True, override_mode="drive", walk_max_m=3000,
        )
        self.assertIsNone(d["approved"])
        self.assertEqual("override_no_result", d["reason"])
        self.assertEqual("failed", d["status"])

    def test_stale_walk_is_preserved_as_stale(self):
        d = decide_leg(
            {"walk": mode("stale", 1000, 600), "drive": None},
            taxi_allowed=True, override_mode=None, walk_max_m=3000,
        )
        self.assertEqual("stale", d["status"])
        self.assertEqual("walk_stale", d["reason"])


class CacheAndHashTest(unittest.TestCase):
    def test_ttl_boundary_is_inclusive(self):
        self.assertTrue(cache_fresh(100.0, 100.0 + CACHE_TTL_SEC))
        self.assertFalse(cache_fresh(100.0, 100.0 + CACHE_TTL_SEC + 1))

    def test_request_hash_key_order_independent(self):
        self.assertEqual(
            request_hash({"a": 1, "b": [1, 2]}),
            request_hash({"b": [1, 2], "a": 1}),
        )


if __name__ == "__main__":
    unittest.main()
