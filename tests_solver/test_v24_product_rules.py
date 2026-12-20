"""v24 旅行产品规则评测集。

这些用例不请求真实高德、12306、Dify 或大模型，全部使用固定输入验证当前
“选点 → adapter → 分天/时间轴”链路中的产品约束。前端自动补位另有 JS 测试，
在 docs/V24_PRODUCT_EVAL_MATRIX.md 中统一追溯。
"""
from __future__ import annotations

import unittest

from solver.enumerate import solve_day
from solver.meals import is_main_meal, meal_sequence_penalty, preferred_meal_start_sec
from solver.planning import assign_days_first_fit, merge_pois
from solver.timeline import START_ID, propagate
from solver.visit_preferences import visit_timing_penalty
from travel_planning_adapter import TravelPlanningError, build_solver_request

DATE = "2026-12-20"  # Sunday
START = {"poiId": START_ID, "name": "普洱学院", "lat": 22.77, "lng": 100.96}


def all_day():
    return {
        "kind": "all_day",
        "segments": [],
        "weekCoverageComplete": True,
        "confidence": "high",
    }


def poi(pid, name=None, kind="sight", stay=90, **extra):
    return {
        "poiId": pid,
        "name": name or pid,
        "lat": 22.77,
        "lng": 100.96,
        "kind": kind,
        "stayMin": stay,
        "openWindow": all_day(),
        **extra,
    }


def complete_edges(ids, duration_sec=600, distance_m=800):
    nodes = [START_ID, *ids]
    cell = {
        "walk": {
            "status": "ok",
            "distanceM": distance_m,
            "durationSec": duration_sec,
        },
        "drive": None,
    }
    return {(a, b): cell for a in nodes for b in nodes if a != b}


def long_walk_edges(ids, distance_m=4000, duration_sec=3000):
    nodes = [START_ID, *ids]
    cell = {
        "walk": {
            "status": "ok",
            "distanceM": distance_m,
            "durationSec": duration_sec,
        },
        "drive": None,
    }
    return {(a, b): cell for a in nodes for b in nodes if a != b}


class V24DailyQuotaEval(unittest.TestCase):
    def test_v24_01_two_days_balance_lunch_dinner_and_two_sights(self):
        """V24-01：两天候选充足时，正餐和景点应均衡到每天。"""
        pois = []
        for day in range(2):
            pois.extend([
                poi(f"L{day}", f"午餐{day}", "food", 90),
                poi(f"S{day}A", f"景点{day}A", "sight", 120),
                poi(f"D{day}", f"晚餐{day}", "food", 90),
                poi(f"S{day}B", f"景点{day}B", "sight", 120),
            ])

        assignment, unplaced = assign_days_first_fit(
            pois,
            2,
            START,
            balance_across_days=True,
            daily_quotas={"meals": 2, "mainMeals": 2, "minSights": 2, "maxSights": 3},
        )

        self.assertEqual([], unplaced)
        by_id = {p["poiId"]: p for p in pois}
        for ids in assignment.values():
            self.assertEqual(2, sum(by_id[x]["kind"] == "food" for x in ids))
            self.assertEqual(2, sum(by_id[x]["kind"] == "sight" for x in ids))

    def test_v24_02_adapter_reports_missing_daily_meals_and_sights(self):
        """V24-02：候选不足且开启严格校验时，明确报告缺额而不是生成假行程。"""
        item = {
            "poiKey": "sight:amap:1",
            "domain": "sight",
            "name": "倒生根公园",
            "lat": 22.777,
            "lng": 100.966,
        }
        payload = {
            "city": "普洱市",
            "startName": "普洱学院",
            "startLat": 22.77,
            "startLng": 100.96,
            "startDate": DATE,
            "dayCount": 1,
            "enforceDailyRules": True,
            "items": [item],
            "selections": {},
        }

        with self.assertRaises(TravelPlanningError) as ctx:
            build_solver_request(payload)

        self.assertEqual("DAILY_QUOTA_NOT_MET", ctx.exception.code)
        self.assertEqual(2, ctx.exception.details["missingMeals"])
        self.assertEqual(1, ctx.exception.details["missingSights"])

    def test_v24_03_snacks_do_not_replace_main_meals(self):
        """V24-03：奶茶/小吃不占午餐、晚餐正餐配额。"""
        snack = poi("TEA", "奶茶甜品店", "food", 30)
        self.assertFalse(is_main_meal(snack))

        payload = {
            "city": "普洱市",
            "startName": "普洱学院",
            "startLat": 22.77,
            "startLng": 100.96,
            "startDate": DATE,
            "dayCount": 1,
            "enforceDailyRules": True,
            "items": [
                {
                    "poiKey": "sight:1", "domain": "sight", "name": "公园",
                    "lat": 22.77, "lng": 100.96,
                },
                {
                    "poiKey": "food:tea", "domain": "food", "name": "奶茶店",
                    "lat": 22.77, "lng": 100.96,
                },
            ],
            "selections": {},
        }
        with self.assertRaises(TravelPlanningError) as ctx:
            build_solver_request(payload)
        self.assertEqual(2, ctx.exception.details["missingMeals"])


class V24MealTimelineEval(unittest.TestCase):
    def test_v24_04_consecutive_main_meals_without_activity_are_flagged(self):
        """V24-04：两顿正餐之间只有小吃时，仍判定为连续用餐。"""
        pois = {
            "lunch": poi("lunch", "火锅", "food", 90),
            "tea": poi("tea", "奶茶", "food", 30),
            "dinner": poi("dinner", "烧烤", "food", 90),
        }
        penalty, warnings = meal_sequence_penalty(
            ["lunch", "tea", "dinner"], pois, []
        )
        self.assertGreater(penalty, 0)
        self.assertEqual("MEAL_SEQUENCE_TOO_CLOSE", warnings[0]["code"])
        self.assertFalse(warnings[0]["hasActivityBetween"])

    def test_v24_05_auto_lunch_and_dinner_wait_for_meal_windows(self):
        """V24-05：未指定餐段时，第一顿正餐等午餐窗口，第二顿等晚餐窗口。"""
        lunch = poi("L", "火锅", "food", 90)
        park = poi("S", "湿地公园", "sight", 120)
        dinner = poi("D", "烧烤", "food", 90)
        ids = ["L", "S", "D"]

        result = propagate(
            ids,
            date_str=DATE,
            start=START,
            pois=[lunch, park, dinner],
            edges=complete_edges(ids),
        )
        by_id = {item["poiId"]: item for item in result["items"]}

        self.assertEqual(39600, by_id["L"]["effectiveArriveSec"])  # 11:00
        self.assertGreaterEqual(by_id["D"]["effectiveArriveSec"], 61200)  # 17:00
        self.assertEqual([], result["violations"])

    def test_v24_05b_explicit_dinner_slot_is_honored_first(self):
        """用户显式指定晚餐时，即使它是当天第一顿正餐也按晚餐窗口等待。"""
        dinner = poi(
            "D", "指定烧烤", "food", 90,
            mealPreference="specified", mealSlot="dinner",
        )
        self.assertEqual(61200, preferred_meal_start_sec(dinner, 0))


class V24VisitAndHoursEval(unittest.TestCase):
    def test_v24_06_night_view_is_not_scheduled_as_noon_preference(self):
        """V24-06：夜景类地点在中午会产生可解释的时段提示。"""
        night = poi("N", "山城夜景观景台", "sight", 90)
        penalty, message = visit_timing_penalty(night, 11 * 3600, 12 * 3600 + 30 * 60)
        self.assertGreater(penalty, 0)
        self.assertIn("傍晚", message)

    def test_v24_07_unknown_hours_and_closed_day_are_distinguished(self):
        """V24-07：营业时间未知不能被判成闭馆；完整闭馆日要产生 CLOSED_DAY。"""
        unknown = [poi("U", "未知开放时间展馆", "sight", 60, openWindow={
            "kind": "unknown", "confidence": "low", "unknownReason": "missing_hours",
        })]
        unknown_day = solve_day(
            day_index=0,
            date_str=DATE,
            start=START,
            pois=unknown,
            edges=complete_edges(["U"]),
        )
        self.assertEqual("indeterminate", unknown_day["planningStatus"])
        self.assertEqual("skipped", unknown_day["hoursCheck"])

        closed_window = {
            "kind": "closed_day",
            "segments": [{
                "openTime": "00:00", "closeTime": "23:59",
                "weekdays": [1, 2, 3, 4, 5, 6],
            }],
            "weekCoverageComplete": True,
            "confidence": "high",
        }
        closed = [poi("C", "周一闭馆博物馆", "sight", 60, openWindow=closed_window)]
        closed_day = solve_day(
            day_index=0,
            date_str="2026-12-21",  # Monday
            start=START,
            pois=closed,
            edges=complete_edges(["C"]),
        )
        self.assertEqual("infeasible", closed_day["planningStatus"])
        self.assertIn("CLOSED_DAY", [v["code"] for v in closed_day["violations"]])


class V24TravelOverloadEval(unittest.TestCase):
    def test_long_walk_without_drive_is_surfaced_as_travel_overload(self):
        """超长步行且无打车方式时，应进入结构化路程过载冲突，而不是静默步行。"""
        poi_item = poi("FAR", "远郊景点", "sight", 60)
        day = solve_day(
            day_index=0,
            date_str=DATE,
            start=START,
            pois=[poi_item],
            edges=long_walk_edges(["FAR"]),
            taxi_allowed=False,
            walk_max_m=3000,
        )
        self.assertEqual("infeasible", day["planningStatus"])
        codes = [v["code"] for v in day["violations"]]
        self.assertIn("TRAVEL_OVERLOAD", codes)
        overload = next(v for v in day["violations"] if v["code"] == "TRAVEL_OVERLOAD")
        self.assertEqual("FAR", overload["poiId"])
        self.assertEqual(4000, overload["distanceM"])


class V24MustGoLodgingAdapterEval(unittest.TestCase):
    def _payload(self, items, selections=None, **overrides):
        payload = {
            "city": "普洱市",
            "startName": "普洱学院",
            "startLat": 22.77,
            "startLng": 100.96,
            "startDate": DATE,
            "dayCount": 2,
            "items": items,
            "selections": selections or {},
        }
        payload.update(overrides)
        return payload

    def test_v24_08_only_explicit_must_go_is_strong_constraint(self):
        """V24-08：普通选择不是必去；重复地点合并时必去标记取 OR。"""
        items = [
            {"poiKey": "sight:a", "domain": "sight", "name": "普通公园",
             "lat": 22.77, "lng": 100.96},
            {"poiKey": "sight:b", "domain": "sight", "name": "必去公园",
             "lat": 22.78, "lng": 100.97},
        ]
        req = build_solver_request(self._payload(
            items,
            {
                "sight:a": {"mustGo": False},
                "sight:b": {"mustGo": True},
            },
        ))
        must_map = {p["poiId"]: p["mustGo"] for p in req["pois"]}
        self.assertFalse(must_map["sight:a"])
        self.assertTrue(must_map["sight:b"])

        merged, _ = merge_pois([
            poi("A", "同名公园", mustGo=False),
            poi("B", "同名公园", mustGo=True),
        ])
        self.assertTrue(merged[0]["mustGo"])

    def test_v24_09_hotel_builds_cross_day_anchors_only_when_enabled(self):
        """V24-09：酒店未启用时明确报错；启用后生成跨日入住/退房锚点。"""
        sight = {
            "poiKey": "sight:1", "domain": "sight", "name": "公园",
            "lat": 22.77, "lng": 100.96,
        }
        hotel = {
            "poiKey": "hotel:1", "domain": "hotel", "name": "普洱酒店",
            "lat": 22.78, "lng": 100.97,
        }
        with self.assertRaises(TravelPlanningError) as ctx:
            build_solver_request(self._payload([sight, hotel]))
        self.assertEqual("LODGING_PLANNING_DISABLED", ctx.exception.code)

        req = build_solver_request(
            self._payload([sight, hotel]),
            lodging_enabled=True,
        )
        self.assertEqual(["hotel:1"], req["lodgingNights"])
        self.assertEqual("stay_checkin", req["dayAnchors"][0]["end"]["type"])
        self.assertEqual("stay", req["dayAnchors"][1]["start"]["type"])

    def test_v24_10_adapter_maps_profile_hours_and_meal_note(self):
        """V24-10：客户画像、餐饮备注和参考营业时间不能在 adapter 丢失。"""
        item = {
            "poiKey": "food:1",
            "domain": "food",
            "name": "本地菜馆",
            "lat": 22.77,
            "lng": 100.96,
            "openTime": "11:00-20:30",
        }
        req = build_solver_request(self._payload(
            [item],
            {"food:1": {"mealNote": "不要香菜", "stayMin": 75}},
            budgetLevel="premium",
            mobilityPreference="relaxed",
            withChildren=True,
        ))
        food = req["pois"][0]
        self.assertEqual("不要香菜", food["mealNote"])
        self.assertEqual(75, food["stayMin"])
        self.assertEqual(DATE, food["openWindow"]["startDate"])
        self.assertEqual("open_window", food["openWindow"]["kind"])
        self.assertEqual("premium", req["customerProfile"]["budgetLevel"])
        self.assertEqual("relaxed", req["customerProfile"]["mobility"])
        self.assertTrue(req["customerProfile"]["withChildren"])


if __name__ == "__main__":
    unittest.main()
