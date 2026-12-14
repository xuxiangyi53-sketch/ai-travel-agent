"""自动检查 R1–R12，规则见同目录 `R1-R11检查规则.md`（R12 的说明追加在同一文件末尾）。

规则脚本版本：v4.2（2026-12-14）
  v4.0  R1–R11 初版
  v4.1  R3 只看行首天序号；R5 放行「数据源为空且已在正文声明」；三套历史结果用同一版重算
  v4.2  新增 R12「少走路落地」；RS 加入 R12，只对 walking_tolerance 含「少」的用例判定
  v4.3  新增 R13「正文人数 = 测试集 expected_pax」；expected_pax 由人工填，不调用工作流的解析函数，避免循环验证
改动日志逐条见 `RULES-CHANGELOG.md`。**验证集跑之前不再改规则**，要改就开新版本号。

规则见同目录 `R1-R11检查规则.md`。

数据来源（三者都在本目录）：
  results.csv         跑批台账：id / status / seconds / output_file
  runs/Txx.txt        该条用例的行程正文
  outputs/Txx.json    可选，工作流完整 outputs（含 cards_json）；没有文件时依赖卡片的规则记为空（不适用）

跑批口径：本轮 30 条统一按 need_transport=不需要 发（见模板「跑批记录」页），
因此 R2/R4 按「不需要交通」判定，不按测试集里设计的原始取值判定。

用法：
  python3 check_outputs.py            # 输出 checks_r.csv 并打印各规则通过率
"""
import csv
import datetime as dt
import json
import os
import re

import openpyxl

HERE = os.path.dirname(os.path.abspath(__file__))
XLSX = os.environ.get("EVAL_XLSX") or os.path.join(HERE, "旅行工作流评测模板_定制版.xlsx")
RESULTS = os.environ.get("EVAL_RESULTS") or os.path.join(HERE, "results.csv")
RUNS = os.environ.get("EVAL_RUNS_DIR") or os.path.join(HERE, "runs")
OUTPUTS = os.environ.get("EVAL_OUTPUTS_DIR") or os.path.join(HERE, "outputs")
OUT = os.environ.get("EVAL_CHECKS_OUT") or os.path.join(HERE, "checks_r.csv")

MAX_SECONDS = 360
HOTEL_MIN = 3
TICKET_MIN = 0            # 门票价格低于该值不算门票
SUSPICIOUS = re.compile(r"演出|表演|儿童票|夜场|变脸|套票|团购|亲子票")
BARE_SCORE = re.compile(r"[（(]\d{2}\.\d[）)]")
CN_NUM = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5,
          "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}
RS = ["R1", "R2", "R3", "R4", "R5", "R6", "R7", "R8", "R9", "R10", "R11", "R12", "R13"]
RULE_VERSION = "v4.3"
# 各规则适用的用例类型；R8 人工填，不出现在这里
APPLIES = {
    "R1": {"常规", "多约束", "模糊", "刁钻"},
    "R2": {"常规", "多约束", "模糊"},
    "R3": {"常规", "多约束", "模糊"},
    "R4": {"常规", "多约束", "模糊"},
    "R5": {"常规", "多约束", "模糊"},
    "R6": {"常规", "多约束", "模糊"},
    "R7": {"常规", "多约束", "模糊", "刁钻"},
    "R9": {"常规", "多约束", "模糊", "刁钻"},
    "R10": {"常规", "多约束", "模糊", "刁钻"},
    "R11": {"常规", "多约束", "模糊", "刁钻"},
    # R12 只对「少走路」用例判定；是否适用在代码里按 walking_tolerance 再判一次
    "R12": {"常规", "多约束", "模糊"},
    # R13 只对测试集里填了 expected_pax 的用例判定
    "R13": {"常规", "多约束", "模糊", "刁钻"},
}

# R12 用的表达式：距离要有数，接驳方式要具体
DIST_PAT = re.compile(r"(步行|走路|行走|步行距离)[^。\n]{0,14}?\d+(?:\.\d+)?\s*(?:公里|千米|km|米)")
ROUTE_PAT = re.compile(r"打车|出租车|网约车|包车|专车|景区车|摆渡车|观光车|公交|地铁|接送")
PAX_NUM_PAT = re.compile(r"(\d+)\s*人")
PAX_CTX = ("合计", "预算", "间", "房", "同行", "人数", "总价", "共")
ASSUME_PAT = re.compile(r"假设[^。\n]{0,20}(少走路|少步行|步行不超过)|少走路[^。\n]{0,10}假设")


def r12_applies(case):
    return "少" in str(case.get("walking_tolerance") or "")


def r12_check(text):
    """少走路用例：正文要同时给出「量化的步行距离」和「非步行的接驳方式」。

    - 有距离、有接驳 → 通过
    - 只写「尽量少走路」这类口号，没有数字和方式 → 不通过
    - 明确写出「假设」并说明步行上限、以打车为主 → 通过（承认不确定性也是达标）
    """
    has_dist = bool(DIST_PAT.search(text))
    has_route = bool(ROUTE_PAT.search(text))
    has_assume = bool(ASSUME_PAT.search(text))
    return int((has_dist and has_route) or has_assume), has_dist, has_route


def r13_check(text, expected):
    """正文声明的人数必须等于 expected_pax。

    expected_pax 是测试集里人工填的真值，不经过工作流的人数解析函数——
    否则解析错时两边一起错，等于自己验自己。
    认「N 人」且上下文 12 字内出现 合计/预算/间/房/同行/人数/总价/共 的写法，
    这样「4 人、2 间房」「同行 3 人（2 间房）」「预算口径：2 人」都能抓到；
    单独的「人均 80 元」「3 人间」不算。
    一处都没写就不判定（记为空，不进分母），写了但全部不等于期望 → 不通过。
    """
    nums = set()
    for m in PAX_NUM_PAT.finditer(text or ""):
        tail = (text or "")[m.end():m.end() + 1]
        if tail == "间":
            continue
        win = (text or "")[max(0, m.start() - 12):m.end() + 14]
        if any(k in win for k in PAX_CTX):
            nums.add(int(m.group(1)))
    if not nums:
        return None, None
    return int(nums == {int(expected)}), sorted(nums)


def load_cases():
    ws = openpyxl.load_workbook(XLSX, data_only=True)["测试集"]
    hdr = [c for c in next(ws.iter_rows(min_row=1, max_row=1, values_only=True))]
    cases = {}
    for row in ws.iter_rows(min_row=2, values_only=True):
        if not row[0]:
            continue
        d = dict(zip(hdr, row))
        cases[str(d["ID"]).strip()] = d
    return cases


def get_card(cards, t):
    for c in (cards or {}).get("cards", []):
        if c.get("type") == t:
            return c
    return None


def day_numbers(text):
    """天数只看「行首的天序号」，正文里顺口说的「第二天去鼓浪屿」不算排期。

    兼容 Day1 / Day 1 / D1 / 第1天 / 第 1 天 五种写法，允许前置的 #、**、-、>。
    """
    pat_d = re.compile(r"^[#>*\-\s]*\**\s*(?:Day|D)\s*(\d+)\s*(?![\d])", re.I)
    pat_cn = re.compile(r"^[#>*\-\s]*\**\s*第\s*(\d+|[一二三四五六七八九十])\s*天")
    nums = []
    for line in text.splitlines():
        s = line.strip()
        if not s:
            continue
        m = pat_d.match(s) or pat_cn.match(s)
        if m:
            tok = m.group(1)
            nums.append(int(tok) if tok.isdigit() else CN_NUM[tok])
    if nums:
        return nums
    # 模型改用表格按日期排期时，数表格行里的日期（2027-01-10 / 1/10 两种写法）
    keys = set()
    for line in text.splitlines():
        s = line.strip()
        if not s.startswith("|"):
            continue
        m = re.search(r"(\d{4})-(\d{2})-(\d{2})", s) or re.search(
            r"(?<![\d/])(\d{1,2})/(\d{1,2})(?![\d/])", s) or re.search(
            r"(\d{1,2})\s*月\s*(\d{1,2})\s*日", s)
        if m:
            keys.add(m.group(0))
    if keys:
        return list(range(1, len(keys) + 1))
    return nums


def load_output(cid):
    """返回 (text, cards, err)。cards 为 None 表示没有完整 outputs 可查。"""
    txt_path = os.path.join(RUNS, cid + ".txt")
    text = open(txt_path, encoding="utf-8").read() if os.path.isfile(txt_path) else ""
    jpath = os.path.join(OUTPUTS, cid + ".json")
    if not os.path.isfile(jpath):
        return text, None, "无 outputs 文件"
    try:
        o = json.load(open(jpath, encoding="utf-8"))
        if isinstance(o.get("outputs"), dict):
            o = o["outputs"]
        cj = o.get("cards_json")
        cards = json.loads(cj) if isinstance(cj, str) else cj
        text = o.get("itinerary_text") or text
        return text, cards, "" if cards else "cards_json 缺失"
    except Exception as e:  # noqa: BLE001
        return text, None, f"解析失败：{e}"


def run_checks(case, status, secs, text, cards, need_transport="否"):
    res, notes = {}, []
    days = int(float(case.get("travel_days") or 0))
    try:
        start = dt.date.fromisoformat(str(case.get("start_date"))[:10])
    except ValueError:
        start = None
    # 跑批口径：默认不需要城际交通；results 里有 need_transport 列时按该列判定

    # R1
    ok = status == "succeeded" and secs <= MAX_SECONDS
    res["R1"] = int(ok)
    if not ok:
        notes.append(f"R1：status={status}，{secs}s")

    if cards is not None:
        types = {c.get("type") for c in cards.get("cards", [])}
        need_types = {"sights", "foods", "hotels", "weather"}
        if need_transport == "是":
            need_types.add("transport")
        missing = need_types - types
        res["R2"] = int(not missing and bool(cards.get("trip")))
        if missing:
            notes.append(f"R2：缺卡片 {sorted(missing)}")

    # R3 天数一致
    nums = day_numbers(text)
    trip_days = (cards or {}).get("trip", {}).get("days") if cards else None
    ok = bool(nums) and max(nums) == days and (trip_days is None or str(trip_days) == str(days))
    # 1 天往返的行程本来就不分 Day，正文没有天序号不算错
    if not ok and str(days) == "1" and not nums:
        ok = True
    res["R3"] = int(ok)
    if not ok:
        notes.append(f"R3：草案最大第{max(nums) if nums else '?'}天 / trip.days={trip_days}，期望{days}")

    if cards is not None:
        # R4 城际交通正确：需要时要有卡、方向对；不需要时不该有卡
        tc = get_card(cards, "transport")
        if need_transport != "是":
            res["R4"] = int(tc is None)
            if tc is not None:
                notes.append("R4：need_transport=否 却出现交通卡片")
        else:
            scope = str(tc.get("scope") or case.get("transport_scope") or "") if tc else ""
            def has_dir(k):
                d = (tc or {}).get(k) or {}
                return bool(d.get("trains") or d.get("flights"))
            out_ok, in_ok = has_dir("outbound"), has_dir("inbound")
            if tc is None:
                res["R4"] = 0
                notes.append("R4：需要交通却没有交通卡片")
            elif "去程" in scope and "往" not in scope:
                res["R4"] = int(out_ok)
                if not out_ok:
                    notes.append("R4：scope=去程 但去程无车次/航班")
            elif "返程" in scope and "往" not in scope:
                res["R4"] = int(in_ok)
                if not in_ok:
                    notes.append("R4：scope=返程 但返程无车次/航班")
            else:
                res["R4"] = int(out_ok and in_ok)
                if not (out_ok and in_ok):
                    notes.append(f"R4：往返缺方向（去程{out_ok}/返程{in_ok}），scope={scope or '空'}")

        def n(t):
            return len((get_card(cards, t) or {}).get("items", []))
        ns, nf, nh = n("sights"), n("foods"), n("hotels")
        hotel_empty_ok = nh == 0 and re.search(r"酒店[^。\n]{0,12}(清单为空|没查到|未查到|无候选)", text)
        res["R5"] = int(ns > 0 and nf > 0 and (nh >= HOTEL_MIN or bool(hotel_empty_ok)))
        if not res["R5"]:
            notes.append(f"R5：景点{ns}/餐厅{nf}/酒店{nh}")
        elif hotel_empty_ok:
            notes.append("R5：酒店清单为空，正文已声明（不计缺项）")

        # R7 天气覆盖
        if start and days:
            need_d = {(start + dt.timedelta(i)).isoformat() for i in range(days)}
            wc = get_card(cards, "weather")
            wd = (wc or {}).get("data", {}) if wc else {}
            have = {d.get("date") for d in wd.get("days", [])}
            if not wc:
                res["R7"] = 0
                notes.append("R7：没有天气卡片")
            elif need_d <= have:
                res["R7"] = 1
            else:
                honest = (wd.get("available") is False) or bool(wd.get("missing_dates"))
                res["R7"] = int(honest)
                if not honest:
                    notes.append(f"R7：缺 {sorted(need_d - have)} 且未标注缺失")

        # R9 酒店晚数
        if start and days >= 2:
            hc = get_card(cards, "hotels")
            if hc and hc.get("items"):
                exp_out = (start + dt.timedelta(days - 1)).isoformat()
                bad = None
                for it in hc["items"]:
                    m = re.search(r"checkInDate=([\d-]+)&checkOutDate=([\d-]+)", it.get("bookingUrl") or "")
                    if m and (m.group(1) != start.isoformat() or m.group(2) != exp_out):
                        bad = (m.group(1), m.group(2))
                        break
                res["R9"] = int(bad is None)
                if bad:
                    notes.append(f"R9：查价 {bad[0]}~{bad[1]}，期望退房 {exp_out}（{days-1}晚）")

        # R10 门票可信
        bad_t = []
        for it in (get_card(cards, "sights") or {}).get("items", []):
            t = it.get("ticket")
            if t is None or float(t) < TICKET_MIN:
                continue
            name = it.get("name", "")
            if SUSPICIOUS.search(it.get("ticketNote") or "") and name in text and f"¥{int(float(t))}" in text:
                bad_t.append(f"{name}¥{int(float(t))}")
        res["R10"] = int(not bad_t)
        if bad_t:
            notes.append("R10：疑似非门票价格当门票：" + "、".join(bad_t))

    # R6 必去点覆盖（子串匹配，别名会误判）
    must = [m for m in re.split(r"[,，、;；\s]+", str(case.get("must_visit") or "")) if m]
    if must:
        lost = [m for m in must if m not in text]
        res["R6"] = int(not lost)
        if lost:
            notes.append(f"R6：正文没出现 {lost}")

    # R12 少走路落地
    if r12_applies(case):
        ok, has_dist, has_route = r12_check(text)
        res["R12"] = ok
        if not ok:
            notes.append(f"R12：少走路未落地（距离{has_dist}/接驳方式{has_route}）")

    # R13 正文人数 = expected_pax（人工真值）
    exp = case.get("expected_pax")
    if exp not in (None, ""):
        ok, got = r13_check(text, exp)
        if ok is not None:
            res["R13"] = ok
            if not ok:
                notes.append(f"R13：正文人数 {got} ≠ 期望 {int(exp)}")

    # R11 未解释的括号分数
    hits = BARE_SCORE.findall(text)
    res["R11"] = int((not hits) or ("推荐指数" in text))
    if not res["R11"]:
        notes.append(f"R11：{len(hits)} 处未解释分数，如 {hits[0]}")

    return res, notes


def main():
    cases = load_cases()
    latest = {}
    with open(RESULTS, encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            latest[r["id"]] = r

    rows = []
    for cid, case in cases.items():
        r = latest.get(cid)
        if not r:
            continue
        text, cards, _err = load_output(cid)
        nt = (r.get("need_transport") or "否").strip()
        nt = "是" if nt in ("是", "需要", "1", "true", "True") else "否"
        res, notes = run_checks(case, r["status"], int(float(r["seconds"] or 0)), text, cards, nt)
        row = [cid, case.get("类型")]
        for k in RS:
            skip_r12 = k == "R12" and not r12_applies(case)
            if k == "R8" or k not in res or skip_r12 or case.get("类型") not in APPLIES.get(k, set()):
                row.append("")
            else:
                row.append(res[k])
        row.append("；".join(notes))
        rows.append(row)

    with open(OUT, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["ID", "类型"] + RS + ["备注"])
        w.writerows(rows)

    print(f"规则版本 {RULE_VERSION}｜已检查 {len(rows)} 条 → {os.path.basename(OUT)}")
    print(f"数据来源：runs/*.txt{' + outputs/*.json' if os.path.isdir(OUTPUTS) and os.listdir(OUTPUTS) else '（无 outputs/，依赖卡片的规则记为空）'}")
    for i, k in enumerate(RS, 2):
        vals = [r[i] for r in rows if r[i] != ""]
        if vals:
            print(f"{k}  {sum(vals)}/{len(vals)}  ({sum(vals)/len(vals)*100:.0f}%)")


if __name__ == "__main__":
    main()