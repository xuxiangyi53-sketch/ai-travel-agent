import unittest

from solver.timeline import START_ID, propagate


DATE = "2026-12-19"
START = {"poiId": START_ID, "name": "城区起点", "lat": 22.0, "lng": 100.8}
HOTEL = {"poiId": "hotel:1", "name": "告庄酒店", "lat": 22.01, "lng": 100.81}


def all_day():
    return {
        "kind": "all_day",
        "segments": [],
        "weekCoverageComplete": True,
        "confidence": "high",
    }


def poi(pid):
    return {
        "poiId": pid,
        "name": pid,
        "lat": 22.005,
        "lng": 100.805,
        "kind": "sight",
        "stayMin": 60,
        "openWindow": all_day(),
    }


def edge():
    return {"walk": {"status": "ok", "distanceM": 800, "durationSec": 600}}


class LodgingAnchorTest(unittest.TestCase):
    def test_end_hotel_is_appended_as_checkin_anchor(self):
        result = propagate(
            ["A"],
            date_str=DATE,
            start=START,
            pois=[poi("A")],
            edges={
                (START_ID, "A"): edge(),
                ("A", HOTEL["poiId"]): edge(),
            },
            end=HOTEL,
        )

        self.assertEqual([item["poiId"] for item in result["items"]], ["A", HOTEL["poiId"]])
        hotel_item = result["items"][-1]
        self.assertEqual(hotel_item["kind"], "hotel")
        self.assertEqual(hotel_item["anchor"], "stay_checkin")
        self.assertEqual(result["legs"][-1]["toId"], HOTEL["poiId"])
        self.assertEqual(result["finishAt"], hotel_item["arriveAtSec"])
        self.assertFalse(result["violations"])

    def test_without_end_keeps_activity_finish(self):
        result = propagate(
            ["A"],
            date_str=DATE,
            start=START,
            pois=[poi("A")],
            edges={(START_ID, "A"): edge()},
        )

        self.assertEqual([item["poiId"] for item in result["items"]], ["A"])
        self.assertEqual(result["finishAt"], result["items"][0]["leaveAtSec"])


if __name__ == "__main__":
    unittest.main()
