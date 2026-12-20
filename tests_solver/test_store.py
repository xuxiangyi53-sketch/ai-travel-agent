import tempfile
import threading
import unittest
from pathlib import Path

from solver.store import PlanStore


class PlanStoreLockTest(unittest.TestCase):
    def test_concurrent_update_state_does_not_lost_updates(self):
        with tempfile.TemporaryDirectory() as d:
            store = PlanStore(Path(d))
            store.create("plan_test", {"planId": "plan_test", "counter": 0})

            def inc():
                for _ in range(50):
                    store.update_state("plan_test", lambda s: s.__setitem__(
                        "counter", int(s.get("counter", 0)) + 1
                    ))

            threads = [threading.Thread(target=inc) for _ in range(4)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()

            state = store.read_state("plan_test")
            self.assertEqual(200, state["counter"])
            self.assertIn("updatedAt", state)


if __name__ == "__main__":
    unittest.main()
