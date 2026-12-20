import unittest
from datetime import datetime

from solver.planning import validate_request
from solver.timeutil import tzinfo


class StartTimeValidationTest(unittest.TestCase):
    def _request(self):
        return {
            "startDate": "2026-12-15",
            "dayCount": 1,
            "start": {"name": "起点", "lat": 22.0, "lng": 100.0},
            "pois": [{
                "poiId": "A", "name": "A", "lat": 22.0, "lng": 100.0,
                "stayMin": 60,
            }],
        }

    def test_exactly_nine_is_rejected(self):
        accepted = datetime(2026, 12, 15, 9, 0, 0, tzinfo=tzinfo())
        errors, _, _ = validate_request(self._request(), accepted)
        self.assertIn("START_TIME_PASSED", [e["code"] for e in errors])

    def test_one_second_before_nine_passes(self):
        accepted = datetime(2026, 12, 15, 8, 59, 59, tzinfo=tzinfo())
        errors, _, _ = validate_request(self._request(), accepted)
        self.assertNotIn("START_TIME_PASSED", [e["code"] for e in errors])


if __name__ == "__main__":
    unittest.main()
