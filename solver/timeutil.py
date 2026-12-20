"""日期、时区与日内秒工具。P0 不支持跨日行程。"""
from __future__ import annotations

from datetime import datetime, date
from zoneinfo import ZoneInfo

from .constants import TZ, DAY_START_SEC


def tzinfo() -> ZoneInfo:
    return ZoneInfo(TZ)


def now_shanghai() -> datetime:
    return datetime.now(tzinfo())


def parse_iso_datetime(value: str) -> datetime:
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=tzinfo())
    return dt.astimezone(tzinfo())


def parse_date(value: str) -> date:
    return date.fromisoformat(value)


def iso_weekday(date_str: str) -> int:
    """ISO 8601：周一=1，周日=7。"""
    return parse_date(date_str).isoweekday()


def hhmm_to_sec(value: str) -> int:
    hh, mm = value.split(":")[:2]
    return int(hh) * 3600 + int(mm) * 60


def sec_to_hhmm(sec: int | None) -> str | None:
    if sec is None:
        return None
    sec = int(sec)
    return f"{sec // 3600:02d}:{(sec % 3600) // 60:02d}"


def accepted_at_boundary(accepted_at: datetime) -> bool:
    """当天请求且本地时间 >= 09:00:00 时拒绝。08:59:59 通过。"""
    local = accepted_at.astimezone(tzinfo())
    start = local.replace(hour=9, minute=0, second=0, microsecond=0)
    return local >= start


def same_local_date(a: datetime, day: str) -> bool:
    return a.astimezone(tzinfo()).date() == parse_date(day)


def day_start_for_date(_date_str: str) -> int:
    return DAY_START_SEC
