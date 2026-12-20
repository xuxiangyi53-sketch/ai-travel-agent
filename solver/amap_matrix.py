"""高德 /v3/distance 批量矩阵客户端。

计量口径：一个 destination + 一个 type = 1 次 HTTP；P0 每天 7×2=14 次。
本模块不做路线排序，只负责批量请求、重试分类、缓存与逐对结果映射。
"""
from __future__ import annotations

import json
import time
import urllib.parse
import urllib.request
from datetime import datetime
from typing import Any, Callable

from .constants import (
    MATRIX_HTTP_TIMEOUT_SEC, MATRIX_RATE_INTERVAL_SEC, MATRIX_RETRY_EXTRA,
    WALK_TYPE, DRIVE_TYPE, TZ,
)
from .matrix import matrix_cache_key
from .timeutil import tzinfo


class MatrixCallError(Exception):
    def __init__(self, reason: str, *, retryable: bool, status_code: int | None = None):
        super().__init__(reason)
        self.reason = reason
        self.retryable = retryable
        self.status_code = status_code


class FatalMatrixError(Exception):
    def __init__(self, reason: str, infocode: str | None = None):
        super().__init__(reason)
        self.reason = reason
        self.infocode = infocode


class BudgetExhausted(Exception):
    def __init__(self, reason: str = "budget_exhausted"):
        super().__init__(reason)
        self.reason = reason


class MatrixCancelled(Exception):
    def __init__(self, reason: str = "cancelled"):
        super().__init__(reason)
        self.reason = reason


class RateLimiter:
    def __init__(self, interval_sec: float = MATRIX_RATE_INTERVAL_SEC,
                 sleep: Callable[[float], None] = time.sleep,
                 now: Callable[[], float] = time.monotonic):
        self.interval_sec = interval_sec
        self.sleep = sleep
        self.now = now
        self._last: float | None = None

    def acquire(self) -> None:
        now = self.now()
        if self._last is not None:
            wait = self.interval_sec - (now - self._last)
            if wait > 0:
                self.sleep(wait)
        self._last = self.now()


def _epoch_iso(epoch: float) -> str:
    return datetime.fromtimestamp(epoch, tz=tzinfo()).isoformat()


class AmapMatrixClient:
    BASE_URL = "https://restapi.amap.com/v3/distance"

    def __init__(
        self,
        api_key: str,
        cache=None,
        *,
        rate_limiter: RateLimiter | None = None,
        opener: Callable[..., Any] | None = None,
        sleep: Callable[[float], None] = time.sleep,
        now: Callable[[], float] = time.monotonic,
        wall_now: Callable[[], float] = time.time,
        retry_budget: int = MATRIX_RETRY_EXTRA,
    ):
        self.api_key = api_key
        self.cache = cache
        self.rate_limiter = rate_limiter or RateLimiter(sleep=sleep, now=now)
        self.opener = opener or urllib.request.urlopen
        self.sleep = sleep
        self.now = now
        self.wall_now = wall_now
        self.retries_left = retry_budget

    def _http_json(self, params: dict, budget=None) -> dict:
        url = self.BASE_URL + "?" + urllib.parse.urlencode(params)
        attempts = 0
        while True:
            if budget is not None and budget.exhausted(self.now()):
                raise BudgetExhausted()
            self.rate_limiter.acquire()
            attempts += 1
            try:
                req = urllib.request.Request(url, headers={"Accept": "application/json"})
                with self.opener(req, timeout=MATRIX_HTTP_TIMEOUT_SEC) as resp:
                    raw = resp.read().decode("utf-8")
                data = json.loads(raw)
                break
            except Exception as exc:  # urllib/HTTP/JSON 统一分类
                reason = self._classify_exception(exc)
                retryable = reason in {"timeout", "http_error", "rate_limited"}
                if not retryable or self.retries_left <= 0:
                    raise MatrixCallError(reason, retryable=retryable) from exc
                self.retries_left -= 1
                if budget is not None and budget.exhausted(self.now()):
                    raise BudgetExhausted() from exc
                self.sleep(1.0)

        if str(data.get("status")) != "1":
            infocode = str(data.get("infocode") or "")
            if infocode in {"10001", "10002", "10005", "10006", "10007", "10008", "10009"}:
                raise FatalMatrixError("invalid_key", infocode)
            if infocode in {"10003", "10020", "10021", "10044"}:
                raise FatalMatrixError("quota_exceeded", infocode)
            if infocode in {"10004", "10019", "10029"}:
                raise MatrixCallError("rate_limited", retryable=True)
            raise MatrixCallError("http_error", retryable=False)
        data["_attempts"] = attempts
        return data

    @staticmethod
    def _classify_exception(exc: Exception) -> str:
        name = type(exc).__name__.lower()
        text = str(exc).lower()
        if "timeout" in name or "timed out" in text:
            return "timeout"
        if "429" in text or "rate" in text:
            return "rate_limited"
        if any(code in text for code in ("500", "502", "503", "504")):
            return "http_error"
        return "http_error"

    def _fetch_mode(
        self,
        *,
        destination: dict,
        origins: list[dict],
        mode: str,
        city_adcode: str | None,
        city_name: str | None,
        budget=None,
        force_refresh: bool = False,
    ) -> tuple[dict[str, dict], dict]:
        key = matrix_cache_key(
            city_adcode=city_adcode,
            city_name=city_name,
            destination=destination,
            origins=origins,
            mode=mode,
        )
        cached = (
            self.cache.get(key, now_epoch=self.wall_now())
            if self.cache and not force_refresh else None
        )
        if cached is not None:
            payload = cached["payload"]
            fetched_epoch = cached["fetchedAtEpoch"]
            cells = self._parse_results(payload, origins, mode, fetched_epoch=fetched_epoch)
            source = self._source(destination, mode, True, fetched_epoch, "ok", 0, key)
            return cells, source

        params = {
            "key": self.api_key,
            "origins": "|".join(f"{o['lng']:.6f},{o['lat']:.6f}" for o in origins),
            "destination": f"{destination['lng']:.6f},{destination['lat']:.6f}",
            "type": WALK_TYPE if mode == "walk" else DRIVE_TYPE,
        }
        try:
            data = self._http_json(params, budget=budget)
        except BudgetExhausted:
            raise
        except FatalMatrixError:
            raise
        except MatrixCallError as exc:
            cells = {
                o["id"]: {
                    mode: {
                        "status": "failed",
                        "reason": exc.reason,
                        "distanceM": None,
                        "durationSec": None,
                        "fetchedAt": None,
                    }
                }
                for o in origins
            }
            source = self._source(destination, mode, False, self.wall_now(), "failed", 1, key)
            source["errorReason"] = exc.reason
            return cells, source

        fetched_epoch = self.wall_now()
        if self.cache:
            self.cache.set(key, data, fetched_epoch)
        cells = self._parse_results(data, origins, mode, fetched_epoch=fetched_epoch)
        source = self._source(
            destination, mode, False, fetched_epoch, "ok",
            int(data.get("_attempts", 1)), key,
        )
        return cells, source

    @staticmethod
    def _parse_results(data: dict, origins: list[dict], mode: str, *, fetched_epoch: float) -> dict:
        results = data.get("results") or []
        iso = _epoch_iso(fetched_epoch)
        cells: dict[str, dict] = {}
        for idx, origin in enumerate(origins):
            row = results[idx] if idx < len(results) else {}
            distance = row.get("distance")
            duration = row.get("duration")
            try:
                distance_m = int(float(distance))
                duration_sec = int(float(duration))
                if distance_m < 0 or duration_sec < 0:
                    raise ValueError
                status = "ok"
            except (TypeError, ValueError):
                distance_m = duration_sec = None
                status = "failed"
            cells[origin["id"]] = {
                mode: {
                    "status": status,
                    "reason": None if status == "ok" else "no_result",
                    "distanceM": distance_m,
                    "durationSec": duration_sec,
                    "fetchedAt": iso,
                }
            }
        return cells

    @staticmethod
    def _source(destination, mode, cached, epoch, status, attempts, key) -> dict:
        return {
            "name": "amap_distance",
            "kind": "matrix",
            "status": status,
            "cached": cached,
            "fetchedAt": _epoch_iso(epoch),
            "adoptedBySolver": False,
            "httpSeq": 0,  # 由 fetch_day 统一编号
            "destination": destination["id"],
            "type": mode,
            "attempts": attempts,
            "cacheKey": key,
        }

    def fetch_day(
        self,
        nodes: list[dict],
        *,
        city_adcode: str | None = None,
        city_name: str | None = None,
        budget=None,
        day_index: int = 0,
        force_dest_types: set[tuple[str, str]] | None = None,
        cancel_check: Callable[[], bool] | None = None,
    ) -> tuple[dict[tuple[str, str], dict], list[dict]]:
        """返回 edges[(originId, destinationId)] = {walk,drive} 与 matrixSources。"""
        edges: dict[tuple[str, str], dict] = {}
        sources: list[dict] = []
        seq = 0
        for destination in nodes:
            origins = [n for n in nodes if n["id"] != destination["id"]]
            for mode in ("walk", "drive"):
                if cancel_check is not None and cancel_check():
                    raise MatrixCancelled()
                if budget is not None and budget.exhausted(self.now()):
                    raise BudgetExhausted()
                seq += 1
                force_refresh = bool(
                    force_dest_types and (destination["id"], mode) in force_dest_types
                )
                mode_cells, source = self._fetch_mode(
                    destination=destination,
                    origins=origins,
                    mode=mode,
                    city_adcode=city_adcode,
                    city_name=city_name,
                    budget=budget,
                    force_refresh=force_refresh,
                )
                source["httpSeq"] = seq
                source["dayIndex"] = day_index
                sources.append(source)
                for origin_id, cell in mode_cells.items():
                    key = (origin_id, destination["id"])
                    edges.setdefault(key, {})[mode] = cell[mode]
        return edges, sources


def mark_adopted_sources(sources: list[dict], selected_legs: list[dict]) -> None:
    """一个 HTTP source 至少一个目的格被最终相邻 leg 采用即为 true。"""
    adopted_dest_type = {
        (leg["toId"], leg.get("approved"))
        for leg in selected_legs
        if leg.get("status") == "ok" and leg.get("approved") in {"walk", "drive"}
    }
    for source in sources:
        if source.get("status") != "ok":
            source["adoptedBySolver"] = False
        else:
            source["adoptedBySolver"] = (source["destination"], source["type"]) in adopted_dest_type
