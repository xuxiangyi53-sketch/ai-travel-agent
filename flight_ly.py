"""同程机票 SSR 页面的轻量查询适配层。

只读取公开搜索页中服务端渲染的航班时刻与起价，不登录、不下单、不锁价。
城市/机场三字码使用同程公开联想接口解析；最终预订与价格以 OTA 页面为准。
"""
from __future__ import annotations

import html
import re
from datetime import date, datetime
from typing import Any

import requests

CITY_SEARCH_URL = "https://www.ly.com/commonAjax/SearchBoxAjaxHandler/GetFlightsInfoByKeywords"
SEARCH_URL = "https://www.ly.com/flights/itinerary/oneway/{origin}-{destination}"
USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)


class FlightSearchError(RuntimeError):
    def __init__(self, code: str, message: str, status_code: int = 502):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


def _strip_tags(value: str) -> str:
    text = re.sub(r"<[^>]+>", "", str(value or ""))
    return html.unescape(re.sub(r"\s+", " ", text)).strip()


def resolve_city(value: str) -> dict[str, str] | None:
    keyword = str(value or "").strip()
    if not keyword:
        return None
    if re.fullmatch(r"[A-Za-z]{3}", keyword):
        code = keyword.upper()
        return {"code": code, "name": code}

    try:
        resp = requests.get(
            CITY_SEARCH_URL,
            params={"keywords": keyword},
            headers={"User-Agent": USER_AGENT, "Referer": "https://www.ly.com/"},
            timeout=10,
        )
        resp.raise_for_status()
        payload = resp.json()
    except (requests.RequestException, ValueError) as exc:
        raise FlightSearchError("CITY_SEARCH_FAILED", "暂时无法解析机票城市代码。") from exc

    groups = ((payload or {}).get("ReturnValue") or {}).get("DestinationList") or []
    for group in groups:
        if not isinstance(group, dict):
            continue
        code = str(group.get("Code") or group.get("CityCode") or "").upper()
        name = str(group.get("CityName") or group.get("PName") or keyword)
        if code:
            return {"code": code, "name": name}
        airports = group.get("List") or []
        for airport in airports:
            code = str(airport.get("Code") or airport.get("CityCode") or "").upper()
            if code:
                return {"code": code, "name": str(airport.get("Name") or name)}
    return None


def _duration_text(value: str) -> str:
    text = str(value or "").strip()
    match = re.fullmatch(r"(?:(\d+)h)?(?:(\d+)m)?", text)
    if not match:
        return text
    hours, minutes = match.groups()
    if hours and minutes:
        return f"{int(hours)}小时{int(minutes):02d}分"
    if hours:
        return f"{int(hours)}小时"
    if minutes:
        return f"{int(minutes)}分钟"
    return text


def _parse_flight_blocks(page: str) -> list[dict[str, Any]]:
    starts = [m.start() for m in re.finditer(r'<div class="flight-item"', page)]
    if not starts:
        return []
    starts.append(len(page))
    flights: list[dict[str, Any]] = []

    for index, start in enumerate(starts[:-1]):
        block = page[start:starts[index + 1]]
        name_match = re.search(r'class="flight-item-name"[^>]*>(.*?)</p>', block, re.S)
        name = _strip_tags(name_match.group(1)) if name_match else ""
        flight_match = re.search(r"([A-Z0-9]{2}\d{3,4})", name)
        flight_no = flight_match.group(1) if flight_match else ""
        airline = name.replace(flight_no, "").strip()

        times = re.findall(r"<strong[^>]*>\s*(\d{2}:\d{2})\s*</strong>", block)
        airports = [_strip_tags(x) for x in re.findall(r"<em[^>]*>(.*?)</em>", block, re.S)]
        duration_match = re.search(r'<div class="f-line-to".*?<i[^>]*>(.*?)</i>', block, re.S)
        price_match = re.search(r"<em[^>]*>\s*¥\s*(\d+(?:\.\d+)?)", block, re.S)
        aircraft_match = re.search(r'class="flight-item-type"[^>]*>(.*?)</span>', block, re.S)

        if not flight_no or len(times) < 2:
            continue
        flights.append({
            "flightNo": flight_no,
            "airline": airline,
            "departTime": times[0],
            "arriveTime": times[1],
            "fromStation": airports[0] if len(airports) > 0 else "",
            "toStation": airports[1] if len(airports) > 1 else "",
            "duration": _duration_text(_strip_tags(duration_match.group(1)) if duration_match else ""),
            "aircraft": _strip_tags(aircraft_match.group(1)) if aircraft_match else "",
            "price": float(price_match.group(1)) if price_match else None,
            "currency": "CNY",
        })

    flights.sort(key=lambda x: x.get("departTime") or "99:99")
    return flights


def search_flights(origin: str, destination: str, travel_date: str) -> dict[str, Any]:
    origin_text = str(origin or "").strip()
    destination_text = str(destination or "").strip()
    date_text = str(travel_date or "").strip()
    if not origin_text or not destination_text:
        raise FlightSearchError("CITY_REQUIRED", "请填写出发城市和到达城市。", 400)
    try:
        datetime.strptime(date_text, "%Y-%m-%d")
    except ValueError as exc:
        raise FlightSearchError("DATE_INVALID", "机票日期格式应为 YYYY-MM-DD。", 400) from exc
    if date.fromisoformat(date_text) < date.today():
        raise FlightSearchError("DATE_PAST", "不能查询过去日期的机票。", 400)

    origin_city = resolve_city(origin_text)
    destination_city = resolve_city(destination_text)
    if not origin_city or not destination_city:
        missing = origin_text if not origin_city else destination_text
        raise FlightSearchError("CITY_NOT_FOUND", f"未找到“{missing}”对应的机场城市代码。", 400)

    url = SEARCH_URL.format(origin=origin_city["code"], destination=destination_city["code"])
    try:
        resp = requests.get(
            url,
            params={"date": date_text},
            headers={"User-Agent": USER_AGENT, "Referer": "https://www.ly.com/"},
            timeout=18,
        )
        resp.raise_for_status()
        page = resp.text
    except requests.RequestException as exc:
        raise FlightSearchError("FLIGHT_PAGE_FAILED", "机票查询页暂时无法访问。") from exc

    if "undefined到undefined" in page or 'class="flight-item"' not in page:
        title_match = re.search(r"<title>(.*?)</title>", page, re.S)
        title = _strip_tags(title_match.group(1)) if title_match else ""
        raise FlightSearchError(
            "FLIGHT_NO_DATA",
            f"未获取到 {date_text} 的航班列表，可能日期超出可售范围或暂未开放销售。{title}",
            502,
        )

    flights = _parse_flight_blocks(page)
    booking_url = f"{url}?date={date_text}"
    return {
        "source": "同程旅行",
        "date": date_text,
        "origin": origin_city,
        "destination": destination_city,
        "count": len(flights),
        "flights": flights,
        "bookingUrl": booking_url,
        "note": "价格为页面展示的起价，余票、行李额、退改和最终支付价格以预订页为准。",
    }
