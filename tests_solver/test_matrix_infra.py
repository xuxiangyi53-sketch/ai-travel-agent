import io
import json
import tempfile
import unittest
from pathlib import Path

from solver.amap_matrix import (
    AmapMatrixClient, FatalMatrixError, MatrixCancelled, mark_adopted_sources,
)
from solver.budget import DayBudget, queue_starved_while_waiting, queue_starved_while_running
from solver.cache import JsonCache


class FakeResp:
    def __init__(self, payload):
        self.raw = json.dumps(payload).encode()

    def read(self):
        return self.raw

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def fake_opener(req, timeout):
    # 每个 origin 一个结果；测试每天 2 节点，每批只有 1 个 origin。
    return FakeResp({
        "status": "1",
        "info": "OK",
        "results": [{"distance": "1000", "duration": "600"}],
    })


class MatrixInfraTest(unittest.TestCase):
    def test_budget_and_queue(self):
        b = DayBudget(0, started_at=100.0, now_func=lambda: 120.0)
        self.assertEqual(15, b.remaining_sec())
        self.assertEqual(20, b.stalled_sec())
        self.assertEqual(135.0, b.processing_end(999))
        self.assertTrue(queue_starved_while_waiting(66, 1))
        self.assertFalse(queue_starved_while_waiting(59, 1))

        b2 = DayBudget(0, started_at=0.0, now_func=lambda: 0.0)
        b2.touch(10.0)
        # 已超过 35s deadline，remaining=0；stalled=50 > 0+30。
        self.assertTrue(queue_starved_while_running(b2, now=60.0))

    def test_cache_roundtrip(self):
        with tempfile.TemporaryDirectory() as d:
            cache = JsonCache(Path(d))
            self.assertIsNone(cache.get("k", now_epoch=0))
            cache.set("k", {"x": 1}, now_epoch=100)
            self.assertEqual({"x": 1}, cache.get("k", now_epoch=101)["payload"])
            self.assertIsNone(cache.get("k", now_epoch=100 + 6 * 3600 + 1))

    def test_fetch_day_uses_14_rule_scaled_to_2_nodes(self):
        with tempfile.TemporaryDirectory() as d:
            client = AmapMatrixClient(
                "test-key", JsonCache(d), opener=fake_opener,
                sleep=lambda _s: None, now=lambda: 0.0,
                wall_now=lambda: 1700000000.0,
            )
            nodes = [
                {"id": "S", "lat": 0.0, "lng": 0.0},
                {"id": "A", "lat": 1.0, "lng": 1.0},
            ]
            edges, sources = client.fetch_day(nodes, city_adcode="test", day_index=0)
            self.assertEqual(4, len(sources))  # 2 destinations × walk/drive
            self.assertTrue(sources[0]["fetchedAt"].startswith("2023-11-15T06:13:20"))
            self.assertTrue(edges[("S", "A")]["walk"]["fetchedAt"].startswith("2023-11-15T06:13:20"))
            self.assertEqual(1000, edges[("S", "A")]["walk"]["distanceM"])
            self.assertEqual(600, edges[("A", "S")]["drive"]["durationSec"])

            mark_adopted_sources(sources, [{"toId": "A", "approved": "walk", "status": "ok"}])
            adopted = {(s["destination"], s["type"]) for s in sources if s["adoptedBySolver"]}
            self.assertIn(("A", "walk"), adopted)
            self.assertNotIn(("A", "drive"), adopted)

            # 第二次全部命中缓存，不调用 opener。
            def broken_opener(*a, **k):
                raise AssertionError("should use cache")

            client2 = AmapMatrixClient(
                "test-key", JsonCache(d), opener=broken_opener,
                sleep=lambda _s: None, now=lambda: 1.0,
                wall_now=lambda: 1700000100.0,
            )
            edges2, sources2 = client2.fetch_day(nodes, city_adcode="test")
            self.assertTrue(all(s["cached"] for s in sources2))
            self.assertEqual(edges, edges2)

            calls = []

            def counting_opener(req, timeout):
                calls.append(req.full_url)
                return fake_opener(req, timeout)

            client3 = AmapMatrixClient(
                "test-key", JsonCache(d), opener=counting_opener,
                sleep=lambda _s: None, now=lambda: 2.0,
                wall_now=lambda: 1700000200.0,
            )
            _, sources3 = client3.fetch_day(
                nodes,
                city_adcode="test",
                force_dest_types={("A", "walk")},
            )
            self.assertEqual(1, len(calls))
            forced = next(s for s in sources3 if s["destination"] == "A" and s["type"] == "walk")
            self.assertFalse(forced["cached"])
    def test_invalid_key_terminates_before_other_destination_requests(self):
        calls = 0

        def invalid_key_opener(req, timeout):
            nonlocal calls
            calls += 1
            return FakeResp({"status": "0", "info": "INVALID_USER_KEY", "infocode": "10001"})

        client = AmapMatrixClient(
            "bad-key",
            None,
            opener=invalid_key_opener,
            sleep=lambda _s: None,
            now=lambda: 0.0,
        )
        nodes = [
            {"id": "S", "lat": 0.0, "lng": 0.0},
            {"id": "A", "lat": 1.0, "lng": 1.0},
            {"id": "B", "lat": 2.0, "lng": 2.0},
        ]

        with self.assertRaises(FatalMatrixError):
            client.fetch_day(nodes, city_adcode="test")

        self.assertEqual(1, calls)

    def test_cancel_check_stops_before_matrix_http(self):
        calls = 0

        def counting_opener(req, timeout):
            nonlocal calls
            calls += 1
            return fake_opener(req, timeout)

        client = AmapMatrixClient(
            "test-key", None, opener=counting_opener,
            sleep=lambda _s: None, now=lambda: 0.0,
        )

        with self.assertRaises(MatrixCancelled):
            client.fetch_day(
                [{"id": "S", "lat": 0.0, "lng": 0.0}, {"id": "A", "lat": 1.0, "lng": 1.0}],
                cancel_check=lambda: True,
            )

        self.assertEqual(0, calls)

    def test_seven_nodes_use_fourteen_destination_type_requests(self):
        calls = 0

        def seven_origin_opener(req, timeout):
            nonlocal calls
            calls += 1
            return FakeResp({
                "status": "1",
                "results": [
                    {"distance": "1000", "duration": "600"} for _ in range(6)
                ],
            })

        client = AmapMatrixClient(
            "test-key",
            None,
            opener=seven_origin_opener,
            sleep=lambda _s: None,
            now=lambda: 0.0,
        )
        nodes = [{"id": f"N{i}", "lat": float(i), "lng": float(i)} for i in range(7)]

        edges, sources = client.fetch_day(nodes, city_adcode="test")

        self.assertEqual(14, calls)
        self.assertEqual(14, len(sources))
        self.assertEqual(42, len(edges))  # 7×6 个有向 OD；每格含 walk/drive 两种模式。


if __name__ == "__main__":
    unittest.main()
