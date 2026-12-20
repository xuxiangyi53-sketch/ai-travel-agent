#!/usr/bin/env python3
"""把旅行 Dify DSL 的门票回填链路改成“有据才收费/免费，缺失保持 unknown”。"""
from __future__ import annotations

import hashlib
import json
import shutil
import zipfile
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent
SRC_DIR = ROOT / "旅行行程规划-booking31"
OUT_DIR = ROOT / "旅行行程规划-booking32"
APP_NAME = "旅行行程规划.ifpkg"

TICKET_CODE = r'''import json
import re
from datetime import datetime


PRICE_KEYS = (
    "price", "salePrice", "minPrice", "lowestPrice", "ticketPrice",
    "amount", "adultPrice", "retailPrice",
)


def _load(raw):
    if isinstance(raw, (dict, list)):
        return raw
    s = str(raw or "").strip()
    if not s:
        return None
    candidates = [s]
    if "{" in s and "}" in s:
        candidates.append(s[s.find("{"):s.rfind("}") + 1])
    if "[" in s and "]" in s:
        candidates.append(s[s.find("["):s.rfind("]") + 1])
    for candidate in candidates:
        try:
            return json.loads(candidate)
        except Exception:
            continue
    return None


def _walk(obj):
    if isinstance(obj, dict):
        yield obj
        for value in obj.values():
            yield from _walk(value)
    elif isinstance(obj, list):
        for value in obj:
            yield from _walk(value)


def _num(value):
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    match = re.search(r"\d+(?:\.\d+)?", str(value).replace(",", ""))
    return float(match.group()) if match else None


def parse_ticket(raw):
    """只从票务工具明确返回的字段中解析价格；查不到时返回 None。"""
    obj = _load(raw)
    candidates = []
    if obj is not None:
        for node in _walk(obj):
            if not isinstance(node, dict):
                continue
            price = None
            for key in PRICE_KEYS:
                if key in node:
                    price = _num(node.get(key))
                    if price:
                        break
            if price and 0 < price < 5000:
                product = ""
                for name_key in ("productName", "ticketName", "name", "title", "product_name"):
                    if node.get(name_key):
                        product = str(node.get(name_key))[:40]
                        break
                candidates.append((price, product))

    if not candidates:
        text = str(raw or "")
        match = re.findall(r"(?:￥|¥|价格|最低)\s*(\d{2,5}(?:\.\d+)?)", text)
        if match:
            return {"price": float(match[0]), "product": "门票", "note": ""}
        return None

    candidates.sort(key=lambda item: item[0])
    return {"price": candidates[0][0], "product": candidates[0][1], "note": ""}


def _policy_text(sight):
    keys = ("ticketNote", "reservationNote", "openTime", "tags", "tips", "description")
    return " ".join(str(sight.get(key) or "") for key in keys)


def _fee_state(sight):
    explicit = str(sight.get("ticketType") or "").strip()
    if explicit in ("free", "paid", "unknown"):
        return explicit

    price = _num(sight.get("ticketPrice") or sight.get("ticket"))
    if price and price > 0:
        return "paid"

    text = _policy_text(sight)
    if re.search(r"免费|免门票|免票|0元门票|门票0元|票价0元", text):
        return "free"
    return "unknown"


def _reservation_state(sight):
    explicit = str(sight.get("reservationRequired") or "").strip()
    if explicit in ("yes", "no", "unknown"):
        return explicit

    text = _policy_text(sight)
    if re.search(r"无需预约|不需预约|不需要预约|免预约|无需预订", text):
        return "no"
    if re.search(r"需预约|必须预约|需要预约|提前预约|实名预约|预约入园|预约参观", text):
        return "yes"
    return "unknown"


def _ensure_taxonomy(sight, fee_state, reservation_state):
    taxonomy = sight.setdefault("taxonomy", {})
    if not isinstance(taxonomy, dict):
        taxonomy = {}
        sight["taxonomy"] = taxonomy

    facets = taxonomy.setdefault("facets", {})
    if not isinstance(facets, dict):
        facets = {}
        taxonomy["facets"] = facets

    tags = taxonomy.setdefault("featureTags", [])
    if not isinstance(tags, list):
        tags = []
        taxonomy["featureTags"] = tags

    if fee_state in ("free", "paid"):
        facets["fee"] = fee_state
    if reservation_state == "yes" and "reservation_required" not in tags:
        tags.append("reservation_required")


def main(sights_json: str = "", t1: str = "", t2: str = "", t3: str = "",
         t4: str = "", t5: str = "", t6: str = "") -> dict:
    try:
        sights = json.loads(sights_json or "[]")
    except Exception:
        sights = []
    if not isinstance(sights, list):
        sights = []

    checked_at = datetime.now().astimezone().isoformat(timespec="seconds")
    paid_count = 0
    free_count = 0

    for index, sight in enumerate(sights):
        if not isinstance(sight, dict):
            continue

        sight.setdefault("ticketType", "unknown")
        sight.setdefault("ticketPrice", None)
        sight.setdefault("ticketNote", "")
        sight.setdefault("reservationRequired", "unknown")
        sight.setdefault("reservationNote", "")
        sight.setdefault("ticketSourceUrl", "")
        sight.setdefault("reservationSourceUrl", "")

        raw_ticket = (t1, t2, t3, t4, t5, t6)[index] if index < 6 else ""
        parsed = parse_ticket(raw_ticket)
        if parsed and parsed.get("price"):
            price = float(parsed["price"])
            product = parsed.get("product") or "门票"
            sight["ticket"] = price
            sight["ticketPrice"] = price
            sight["ticketType"] = "paid"
            sight["ticketNote"] = product
            sight["ticketSourceName"] = "途牛门票"
            sight["bookingCheckedAt"] = checked_at
            paid_count += 1

        fee_state = _fee_state(sight)
        reservation_state = _reservation_state(sight)
        sight["ticketType"] = fee_state
        sight["reservationRequired"] = reservation_state

        if fee_state == "free":
            sight["ticketPrice"] = 0
            if not sight.get("ticketNote"):
                sight["ticketNote"] = "明确免费"
            free_count += 1
        elif fee_state == "paid" and sight.get("ticketPrice") in (None, ""):
            sight["ticketPrice"] = _num(sight.get("ticket"))

        if reservation_state == "yes" and not sight.get("reservationNote"):
            sight["reservationNote"] = "现有开放/购票说明提示需预约，具体预约渠道以景区官方公告为准。"

        _ensure_taxonomy(sight, fee_state, reservation_state)

    paid_names = [str(x.get("name")) for x in sights if isinstance(x, dict) and x.get("ticketType") == "paid"]
    unknown_count = sum(1 for x in sights if isinstance(x, dict) and x.get("ticketType") == "unknown")

    if paid_names:
        brief = "已查到收费门票：" + "、".join(paid_names[:6])
    elif free_count:
        brief = "有明确免费说明的景点：%d 个；其余未查到票价的景点不按免费处理。" % free_count
    else:
        brief = "前6个景点未取到可靠票价；全部景点票价仍需官方/票务页确认，不按免费处理。"

    if unknown_count:
        brief += " 票价待确认 %d 个。" % unknown_count

    return {
        "sights_json": json.dumps(sights, ensure_ascii=False),
        "ticket_brief": brief,
        "ticket_hit": str(paid_count),
    }
'''


def replace_once(code: str, old: str, new: str, label: str) -> str:
    count = code.count(old)
    if count != 1:
        raise SystemExit(f"{label}: expected 1 match, got {count}")
    return code.replace(old, new, 1)


def patch_cards_code(code: str) -> str:
    old_total = """ticket_total = sum(_f(x.get('ticket'), 0) for x in picks) * pax
    extra = [x.get('name') for x in sights[:6]"""
    new_total = """def _known_ticket_price(x):
        ticket_type = str(x.get('ticketType') or '').strip()
        if ticket_type == 'free':
            return 0.0
        if ticket_type == 'paid':
            for key in ('ticketPrice', 'ticket'):
                try:
                    if x.get(key) not in (None, ''):
                        value = float(x.get(key))
                        return value if value >= 0 else None
                except Exception:
                    pass
        return None

    paid_picks = []
    free_names = []
    unknown_ticket_names = []
    for x in picks:
        ticket_type = str(x.get('ticketType') or '').strip()
        price = _known_ticket_price(x)
        legacy_price = _f(x.get('ticket'), 0)
        if ticket_type == 'free' or (price == 0.0 and ticket_type != 'unknown'):
            free_names.append(x.get('name', ''))
        elif price is not None and price > 0:
            paid_picks.append((x, price))
        elif ticket_type != 'free' and legacy_price > 0:
            paid_picks.append((x, legacy_price))
        else:
            unknown_ticket_names.append(x.get('name', ''))

    ticket_total = sum(price for _, price in paid_picks) * pax
    extra = [x.get('name') for x in sights[:6]"""
    code = replace_once(code, old_total, new_total, "ticket total block")

    old_lines = """    lines = ['【硬约束核算：以下数字由代码算出，正文必须直接采用，不得自行重算或改动】',"""
    summary = """    paid_ticket_text = '、'.join('%s %g 元' % (x.get('name', ''), price) for x, price in paid_picks)
    free_ticket_text = '、'.join(str(name) for name in free_names if name)
    unknown_ticket_text = '、'.join(str(name) for name in unknown_ticket_names[:12] if name)
    ticket_summary = '- 已核实收费门票合计：约 %d 元（%s）' % (round(ticket_total), paid_ticket_text or '本次未取到明确收费票价')
    if free_ticket_text:
        ticket_summary += '；明确免费：%s' % free_ticket_text
    if unknown_ticket_text:
        ticket_summary += '；票价待确认（不得按0元或免费计入）：%s' % unknown_ticket_text
        if len(unknown_ticket_names) > 12:
            ticket_summary += ' 等%d个' % len(unknown_ticket_names)
"""
    code = replace_once(code, old_lines, summary + old_lines, "lines insertion")

    old_ticket_element = """             '- 门票合计：约 %d 元（%s）' % (round(ticket_total),
                                            '、'.join('%s %g 元' % (x.get('name', ''), _f(x.get('ticket')))
                                                     for x in picks if _f(x.get('ticket'), 0) > 0)
                                            or '候选景点都不收门票')]"""
    new_ticket_element = """             ticket_summary]"""
    code = replace_once(code, old_ticket_element, new_ticket_element, "ticket summary element")

    old_sight_lines = """sight_lines = _seg(sights, lambda x: '- %s｜门票 %s 元｜%s' % (
        x.get('name', ''), _f(x.get('ticket'), 0), str(x.get('ticketNote') or '')[:30]))"""
    new_sight_lines = """def _ticket_digest(x):
        ticket_type = str(x.get('ticketType') or '').strip()
        price = _known_ticket_price(x)
        if ticket_type == 'free' or price == 0.0:
            label = '免门票'
        elif price is not None and price > 0:
            label = '门票约%g元' % price
        elif _f(x.get('ticket'), 0) > 0:
            label = '门票约%g元' % _f(x.get('ticket'))
        else:
            label = '门票待确认'
        if str(x.get('reservationRequired') or '') == 'yes':
            label += '｜需预约'
        note = str(x.get('ticketNote') or x.get('reservationNote') or '')[:30]
        return '- %s｜%s｜%s' % (x.get('name', ''), label, note)

    sight_lines = _seg(sights, _ticket_digest)"""
    code = replace_once(code, old_sight_lines, new_sight_lines, "sight digest")
    return code


def patch_llm_prompt(prompt: list) -> list:
    for message in prompt:
        if not isinstance(message, dict) or message.get("role") != "system":
            continue
        text = message.get("text") or ""
        old_first = "你是旅行行程编排助手。所有景点、餐厅、酒店、车次、航班、门票价格均已由工作流查好，你要做的是“排期与说明”，不要编造任何未提供的地名、价格或图片。"
        new_first = "你是旅行行程编排助手。景点、餐厅、酒店、车次、航班以及已核实的门票价格由工作流提供；未明确返回的票价和预约政策属于待确认信息。你要做的是“排期与说明”，不要编造任何未提供的地名、价格、免费结论或预约要求。"
        text = replace_once(text, old_first, new_first, "LLM first sentence")

        old_bullet = "- 门票价格备注里含“演出、表演、夜场、儿童票、变脸、套票、团购、亲子票”的，不得当作景点门票价，写成“另收费项目”，不计入门票合计。"
        new_bullet = old_bullet + "\n- 标注“门票待确认”的景点不得写成免费、0元或已含门票；标注“预约要求待确认”时不得断言无需预约，只能提醒出发前通过官方渠道确认。预算合计只使用代码已核实的收费票价。"
        text = replace_once(text, old_bullet, new_bullet, "LLM unknown ticket rule")
        message["text"] = text
    return prompt


def find_graph(doc: dict) -> dict:
    stack = [doc]
    while stack:
        current = stack.pop()
        if isinstance(current, dict):
            if isinstance(current.get("nodes"), list) and isinstance(current.get("edges"), list):
                return current
            stack.extend(current.values())
        elif isinstance(current, list):
            stack.extend(current)
    raise SystemExit("Dify graph nodes/edges not found")


def main() -> None:
    if OUT_DIR.exists():
        shutil.rmtree(OUT_DIR)
    shutil.copytree(SRC_DIR, OUT_DIR)

    app_path = OUT_DIR / "app.yaml"
    doc = yaml.safe_load(app_path.read_text(encoding="utf-8"))
    graph = find_graph(doc)

    nodes = {node.get("id"): node for node in graph["nodes"] if isinstance(node, dict)}
    ticket_node = nodes.get("ticket_merge_v1")
    cards_node = nodes.get("cards_v1")
    llm_node = nodes.get("travel_plan_llm_v1")
    if not all([ticket_node, cards_node, llm_node]):
        raise SystemExit("required Dify nodes missing")

    ticket_node["data"]["code"] = TICKET_CODE
    cards_node["data"]["code"] = patch_cards_code(cards_node["data"]["code"])
    llm_node["data"]["prompt_template"] = patch_llm_prompt(llm_node["data"].get("prompt_template") or [])

    app_path.write_text(
        yaml.safe_dump(doc, allow_unicode=True, sort_keys=False, width=100000),
        encoding="utf-8",
    )

    manifest_path = OUT_DIR / "manifest.yaml"
    manifest = yaml.safe_load(manifest_path.read_text(encoding="utf-8"))
    raw = app_path.read_bytes()
    manifest["apps"][0]["sha256"] = hashlib.sha256(raw).hexdigest()
    manifest["apps"][0]["size"] = len(raw)
    manifest_path.write_text(
        yaml.safe_dump(manifest, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )

    package_path = ROOT / "旅行行程规划-booking32.ifpkg"
    if package_path.exists():
        package_path.unlink()
    with zipfile.ZipFile(package_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.write(manifest_path, "manifest.yaml")
        zf.write(app_path, "app.yaml")

    print(json.dumps({
        "out_dir": str(OUT_DIR),
        "package": str(package_path),
        "app_bytes": len(raw),
        "sha256": hashlib.sha256(raw).hexdigest(),
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
