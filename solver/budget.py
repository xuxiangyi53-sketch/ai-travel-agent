"""求解器矩阵抓取与排队饿死判定的时间预算。"""
from __future__ import annotations

import time
from typing import Callable

from .constants import (
    DAILY_COMPUTE_BUDGET_SEC,
    QUEUE_HARD_TIMEOUT_SEC,
    QUEUE_STARVE_GRACE_SEC,
)


class DayBudget:
    def __init__(
        self,
        day_index: int = 0,
        started_at: float | None = None,
        *,
        now_func: Callable[[], float] = time.monotonic,
        total_sec: float = DAILY_COMPUTE_BUDGET_SEC,
    ):
        self.day_index = day_index
        self._now_func = now_func
        self.started_at = self._resolve(started_at)
        self.last_activity_at = self.started_at
        self.total_sec = total_sec

    def _resolve(self, value: float | None) -> float:
        return self._now_func() if value is None else float(value)

    def touch(self, now: float | None = None) -> None:
        self.last_activity_at = self._resolve(now)

    def deadline(self) -> float:
        return self.started_at + self.total_sec

    def remaining_sec(self, now: float | None = None) -> float:
        current = self._resolve(now)
        return max(0.0, self.deadline() - current)

    def stalled_sec(self, now: float | None = None) -> float:
        current = self._resolve(now)
        return max(0.0, current - self.last_activity_at)

    def exhausted(self, now: float | None = None) -> bool:
        return self.remaining_sec(now) <= 0

    def processing_end(self, *_args, **_kwargs) -> float:
        """保留旧接口：矩阵阶段的硬截止时间不随请求节点数延长。"""
        return self.deadline()


def queue_starved_while_waiting(queued_sec: float, day_count: int = 1) -> bool:
    # 排队饿死阈值针对“尚未开始执行”的等待时间，不按行程天数放大。
    del day_count
    return float(queued_sec) > QUEUE_HARD_TIMEOUT_SEC


def queue_starved_while_running(budget: DayBudget, now: float | None = None) -> bool:
    current = budget._resolve(now)
    return (
        budget.stalled_sec(current)
        > budget.remaining_sec(current) + QUEUE_STARVE_GRACE_SEC
    )
