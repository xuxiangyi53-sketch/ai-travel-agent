"""12306 公开余票查询的轻量适配层。

只查询当前日期对应的公开余票信息，不登录、不下单、不保存乘客信息。
车站代码表来自 12306 官方 station_name.js，并在进程内缓存。
"""
from __future__ import annotations

import re
import time
from datetime import date, datetime
from typing import Any

import requests

STATION_JS_URL = "https://kyfw.12306.cn/otn/resources/js/framework/station_name.js"
INIT_URL = "https://kyfw.12306.cn/otn/leftTicket/init"
QUERY_URLS = (
    "https://kyfw.12306.cn/otn/leftTicket/queryG",
    "https://kyfw.12306.cn/otn/leftTicket/queryA",
    "https://kyfw.12306.cn/otn/leftTicket/queryZ",
    "https://kyfw.12306.cn/otn/leftTicket/query",
)
PRICE_URL = "https://kyfw.12306.cn/otn/leftTicket/queryTicketPrice"
PRICE_LOOKUP_LIMIT = 40
PRICE_CACHE_TTL_SECONDS = 6 * 3600
PRICE_CODES_BY_SEAT = {
    "商务座": ("A9", "S"),
    "特等座": ("P",),
    "一等座": ("M",),
    "二等座": ("O",),
    "高级软卧": ("A6", "GR"),
    "软卧": ("A4", "RW"),
    "动卧": ("F", "A5", "SRRB"),
    "软座": ("A2", "RZ"),
    "硬卧": ("A3", "YW"),
    "硬座": ("A1", "YZ"),
    "无座": ("WZ",),
}
USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)

_STATION_CACHE: dict[str, Any] = {"at": 0.0, "items": []}
_STATION_TTL_SECONDS = 24 * 3600
_PRICE_CACHE: dict[tuple[str, ...], dict[str, float]] = {}
_PRICE_CACHE_AT: dict[tuple[str, ...], float] = {}

SEAT_FIELDS = (
    ("swz_num", "商务座", 32),
    ("tz_num", "特等座", 25),
    ("zy_num", "一等座", 31),
    ("ze_num", "二等座", 30),
    ("gr_num", "高级软卧", 21),
    ("srrb_num", "动卧", 33),
    ("rw_num", "软卧", 23),
    ("rz_num", "软座", 24),
    ("yw_num", "硬卧", 28),
    ("yz_num", "硬座", 29),
    ("wz_num", "无座", 26),
)


class RailSearchError(RuntimeError):
    def __init__(self, code: str, message: str, status_code: int = 502):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


def _clean_city_name(value: str) -> str:
    text = str(value or "").strip()
    for suffix in ("火车站", "高铁站", "站", "市"):
        if text.endswith(suffix) and len(text) > len(suffix):
            text = text[: -len(suffix)]
    return text


def _load_stations(force: bool = False) -> list[dict[str, str]]:
    now = time.time()
    if not force and _STATION_CACHE["items"] and now - _STATION_CACHE["at"] < _STATION_TTL_SECONDS:
        return _STATION_CACHE["items"]

    try:
        resp = requests.get(STATION_JS_URL, headers={"User-Agent": USER_AGENT}, timeout=10)
        resp.raise_for_status()
        text = resp.text
    except requests.RequestException as exc:
        if _STATION_CACHE["items"]:
            return _STATION_CACHE["items"]
        raise RailSearchError("STATION_TABLE_UNAVAILABLE", "暂时无法获取 12306 车站代码表。") from exc

    match = re.search(r"'(.*)'", text, re.S)
    payload = match.group(1) if match else text
    items: list[dict[str, str]] = []
    for chunk in payload.split("@"):
        parts = chunk.split("|")
        if len(parts) < 8 or not parts[1] or not parts[2]:
            continue
        items.append({
            "name": parts[1],
            "code": parts[2],
            "pinyin": parts[3] if len(parts) > 3 else "",
            "short": parts[4] if len(parts) > 4 else "",
            "city": parts[7] if len(parts) > 7 else "",
        })
    if not items:
        raise RailSearchError("STATION_TABLE_EMPTY", "12306 车站代码表解析为空。")
    _STATION_CACHE["items"] = items
    _STATION_CACHE["at"] = now
    return items


def resolve_station(value: str) -> dict[str, str] | None:
    raw = str(value or "").strip()
    if not raw:
        return None
    compact = _clean_city_name(raw)
    items = _load_stations()

    for item in items:
        if item["code"].upper() == raw.upper():
            return item
    for item in items:
        if item["name"] == raw or item["name"] == compact:
            return item

    city_matches = [x for x in items if x["city"] and (x["city"] == compact or x["name"] == compact)]
    if city_matches:
        for item in city_matches:
            if item["name"] == compact or item["name"] == f"{compact}站":
                return item
        # 12306 城市查询通常使用城市主站代码；没有同名主站时取第一条。
        return city_matches[0]

    for item in items:
        if compact and (item["name"].startswith(compact) or item["city"].startswith(compact)):
            return item
    return None


def _seat_count(value: str) -> str | None:
    text = str(value or "").strip()
    if not text or text in {"--", "null", "None"}:
        return None
    if text == "有":
        return "有票"
    if text in {"无", "*"}:
        return "无票"
    if text.isdigit():
        return f"{text} 张"
    return text


def _parse_duration(value: str) -> str:
    text = str(value or "").strip()
    match = re.fullmatch(r"(\d{1,2}):(\d{2})", text)
    if not match:
        return text
    hours, minutes = map(int, match.groups())
    if hours and minutes:
        return f"{hours}小时{minutes:02d}分"
    if hours:
        return f"{hours}小时"
    return f"{minutes}分钟"


def _iso_travel_date(value: str) -> str:
    text = str(value or "").strip()
    if re.fullmatch(r"\d{8}", text):
        return f"{text[:4]}-{text[4:6]}-{text[6:8]}"
    return text


def _parse_price_value(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        number = float(value)
        return number if number >= 0 else None
    match = re.search(r"\d+(?:\.\d+)?", str(value or "").replace(",", ""))
    if not match:
        return None
    try:
        number = float(match.group())
    except ValueError:
        return None
    return number if number >= 0 else None


def _parse_price_map(data: Any) -> dict[str, float]:
    if not isinstance(data, dict):
        return {}
    prices: dict[str, float] = {}
    for code, raw in data.items():
        key = str(code)
        if key in {"OT", "train_no"} or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", key):
            continue
        price = _parse_price_value(raw)
        if price is not None:
            prices[key] = price
    return prices


def apply_ticket_prices(train: dict[str, Any], price_data: Any) -> dict[str, Any]:
    """把 12306 返回的席别价格编码映射到余票席别。"""
    prices = _parse_price_map(price_data)
    seat_prices: list[float] = []
    for seat in train.get("seats", []):
        candidates = PRICE_CODES_BY_SEAT.get(seat.get("type"), ())
        for code in candidates:
            if code in prices:
                seat["price"] = prices[code]
                seat_prices.append(prices[code])
                break
    if seat_prices:
        train["price"] = min(seat_prices)
    return train


def _price_cache_key(train: dict[str, Any]) -> tuple[str, ...]:
    return (
        str(train.get("trainInternalNo") or train.get("trainNo") or ""),
        str(train.get("fromCode") or ""),
        str(train.get("toCode") or ""),
        str(train.get("fromStationNo") or ""),
        str(train.get("toStationNo") or ""),
        str(train.get("seatTypes") or ""),
        str(train.get("travelDate") or ""),
    )


def _fetch_ticket_prices(session: requests.Session, train: dict[str, Any]) -> dict[str, float] | None:
    required = ("trainInternalNo", "fromStationNo", "toStationNo", "seatTypes", "travelDate")
    if any(not train.get(key) for key in required):
        return None
    try:
        resp = session.get(
            PRICE_URL,
            params={
                "train_no": train["trainInternalNo"],
                "from_station_no": train["fromStationNo"],
                "to_station_no": train["toStationNo"],
                "seat_types": train["seatTypes"],
                "train_date": _iso_travel_date(train["travelDate"]),
            },
            headers={
                "Referer": INIT_URL,
                "Accept": "application/json",
                "X-Requested-With": "XMLHttpRequest",
            },
            timeout=8,
        )
        if resp.status_code != 200:
            return None
        data = resp.json()
    except (requests.RequestException, ValueError):
        return None
    if not isinstance(data, dict) or not data.get("status", False):
        return None
    return _parse_price_map(data.get("data"))


def enrich_ticket_prices(
    session: requests.Session,
    trains: list[dict[str, Any]],
    *,
    limit: int = PRICE_LOOKUP_LIMIT,
    now: float | None = None,
) -> None:
    """尽力补充票价；单趟失败不影响余票和车次主结果。"""
    current = time.time() if now is None else now
    for train in trains[: max(0, int(limit))]:
        key = _price_cache_key(train)
        cached_at = _PRICE_CACHE_AT.get(key)
        if key in _PRICE_CACHE and cached_at is not None and current - cached_at < PRICE_CACHE_TTL_SECONDS:
            apply_ticket_prices(train, _PRICE_CACHE[key])
            continue
        prices = _fetch_ticket_prices(session, train)
        if prices is None:
            continue
        _PRICE_CACHE[key] = prices
        _PRICE_CACHE_AT[key] = current
        apply_ticket_prices(train, prices)


def _parse_rows(
    payload: dict[str, Any],
    station_map: dict[str, str],
    travel_date: str = "",
) -> list[dict[str, Any]]:
    rows = payload.get("result") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        return []
    trains: list[dict[str, Any]] = []
    for raw in rows:
        fields = str(raw).split("|")
        if len(fields) < 33:
            continue
        seats = []
        for key, label, index in SEAT_FIELDS:
            if index >= len(fields):
                continue
            count = _seat_count(fields[index])
            if count:
                seats.append({"type": label, "count": count})
        trains.append({
            "trainNo": fields[3],
            "trainInternalNo": fields[2],
            "fromCode": fields[6],
            "toCode": fields[7],
            "fromStation": station_map.get(fields[6], fields[6]),
            "toStation": station_map.get(fields[7], fields[7]),
            "departTime": fields[8],
            "arriveTime": fields[9],
            "duration": _parse_duration(fields[10]),
            "canBuy": fields[11] == "Y",
            "date": fields[13],
            "travelDate": travel_date or _iso_travel_date(fields[13]),
            "fromStationNo": fields[16] if len(fields) > 16 else "",
            "toStationNo": fields[17] if len(fields) > 17 else "",
            "seatTypes": fields[35] if len(fields) > 35 else "",
            "seats": seats,
        })
    trains.sort(key=lambda x: x.get("departTime") or "99:99")
    return trains


def search_trains(origin: str, destination: str, travel_date: str) -> dict[str, Any]:
    origin_text = str(origin or "").strip()
    destination_text = str(destination or "").strip()
    date_text = str(travel_date or "").strip()
    if not origin_text or not destination_text:
        raise RailSearchError("STATION_REQUIRED", "请填写出发城市和到达城市。", 400)
    try:
        datetime.strptime(date_text, "%Y-%m-%d")
    except ValueError as exc:
        raise RailSearchError("DATE_INVALID", "车票日期格式应为 YYYY-MM-DD。", 400) from exc
    if date.fromisoformat(date_text) < date.today():
        raise RailSearchError("DATE_PAST", "不能查询过去日期的车票。", 400)

    origin_station = resolve_station(origin_text)
    destination_station = resolve_station(destination_text)
    if not origin_station or not destination_station:
        missing = origin_text if not origin_station else destination_text
        raise RailSearchError("STATION_NOT_FOUND", f"未在 12306 找到“{missing}”对应的车站或城市。", 400)

    session = requests.Session()
    session.headers.update({"User-Agent": USER_AGENT})
    try:
        session.get(INIT_URL, timeout=10)
    except requests.RequestException:
        # 初始化 cookie 失败时仍可尝试查询，由查询接口返回最终错误。
        pass

    params = {
        "leftTicketDTO.train_date": date_text,
        "leftTicketDTO.from_station": origin_station["code"],
        "leftTicketDTO.to_station": destination_station["code"],
        "purpose_codes": "ADULT",
    }
    last_error = "12306 查询失败，请稍后重试。"
    for url in QUERY_URLS:
        try:
            resp = session.get(
                url,
                params=params,
                headers={"Referer": INIT_URL, "Accept": "application/json"},
                timeout=15,
            )
            if resp.status_code != 200:
                last_error = f"12306 返回 HTTP {resp.status_code}"
                continue
            data = resp.json()
        except (requests.RequestException, ValueError):
            continue

        if not data.get("status", False) and data.get("httpstatus") != 200:
            messages = data.get("messages") or []
            if isinstance(messages, list) and messages:
                last_error = "；".join(str(x) for x in messages)
            continue

        payload = data.get("data") if isinstance(data.get("data"), dict) else {}
        station_map = payload.get("map") if isinstance(payload.get("map"), dict) else {}
        trains = _parse_rows(payload, station_map, date_text)
        enrich_ticket_prices(session, trains)
        return {
            "source": "12306",
            "date": date_text,
            "origin": {"query": origin_text, "name": origin_station["name"], "code": origin_station["code"]},
            "destination": {"query": destination_text, "name": destination_station["name"], "code": destination_station["code"]},
            "count": len(trains),
            "trains": trains,
            "note": "余票和票价实时变化，展示票价为 12306 公布票价，最终席别、价格和可购状态以下单页为准。",
        }

    raise RailSearchError("RAIL_QUERY_FAILED", last_error)
