import tempfile
import threading
import unittest
from pathlib import Path

from solver.service import PlanService


class QueueTimeoutTest(unittest.TestCase):
    def test_worker_marks_starved_queue_without_solving(self):
        with tempfile.TemporaryDirectory() as d:
            service = PlanService(Path(d), matrix_fetcher=lambda *a, **k: ({}, []))
            pid = "plan_queue_timeout"
            service.store.create(pid, {
                "planId": pid,
                "status": "queued",
                "request": {"dayCount": 1},
                "ownerTokenHash": "hash",
                "acceptedAt": "2026-12-15T08:00:00+08:00",
            })
            service.enqueued_at[pid] = service.clock() - 61

            service._run_guarded(pid, threading.Event())

            result = service.get_result(pid)
            self.assertEqual("failed", result["planningStatus"])
            self.assertEqual("QUEUE_STARVED", result["failureCode"])
            self.assertIsNone(result["dataIntegrity"])
            self.assertEqual([], result["days"])
            service.executor.shutdown(wait=False, cancel_futures=True)


if __name__ == "__main__":
    unittest.main()
