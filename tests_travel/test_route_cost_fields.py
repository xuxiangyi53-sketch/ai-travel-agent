import unittest
from unittest.mock import patch

import app


class FakeResponse:
    def __init__(self, payload):
        self._payload = payload

    def raise_for_status(self):
        return None

    def json(self):
        return self._payload


class RouteCostFieldTest(unittest.TestCase):
    def test_transit_fare_reads_amap_cost_field(self):
        payload = {
            "status": "1",
            "route": {
                "transits": [{
                    "cost": "2.0",
                    "distance": "1711",
                    "duration": "1558",
                    "segments": [],
                }]
            },
        }
        with patch("app.requests.get", return_value=FakeResponse(payload)):
            result = app.amap_transit_route(
                "106.58,29.56", "106.57,29.55", "重庆", "重庆", "test-key"
            )
        self.assertEqual(result["status"], "success")
        self.assertEqual(result["fare_yuan"], "2.0")

    def test_driving_route_preserves_amap_taxi_estimate(self):
        payload = {
            "status": "1",
            "route": {
                "taxi_cost": "12",
                "paths": [{
                    "distance": "4144",
                    "duration": "773",
                    "tolls": "0",
                    "steps": [],
                }],
            },
        }
        with patch("app.requests.get", return_value=FakeResponse(payload)):
            result = app.amap_driving_route("106.58,29.56", "106.57,29.55", "test-key")
        self.assertEqual(result["taxi_cost_yuan"], "12")
        self.assertEqual(result["distance_m"], "4144")


if __name__ == "__main__":
    unittest.main()
