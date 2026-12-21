import unittest

from travel_cards_normalize import (
    CATALOG,
    build_source_and_poi_key,
    normalize_cards_json,
)
from travel_planning_adapter import TravelPlanningError, build_solver_request


class NormalizeCardsTest(unittest.TestCase):
    def test_catalog_is_7_7_6(self):
        self.assertEqual(len(CATALOG["domains"]["sight"]["primary"]), 7)
        self.assertEqual(len(CATALOG["domains"]["food"]["primary"]), 7)
        self.assertEqual(len(CATALOG["domains"]["hotel"]["primary"]), 6)

    def test_source_and_poi_key_are_layered(self):
        item = {"name": "倒生根公园", "amapId": "B0FFF", "location": "100.966,22.777"}
        source_id, poi_key = build_source_and_poi_key("sight", item)
        self.assertEqual(source_id, "amap:B0FFF")
        self.assertEqual(poi_key, "sight:amap:B0FFF")

    def test_normalize_envelope_and_meta(self):
        raw = {
            "cards": [
                {"type": "sights", "items": [
                    {"name": "太阳河森林公园", "location": "101.1,22.6", "tags": "森林 亲子"},
                    {"name": "未知地点", "location": "101.1,22.6"},
                ]},
                {"type": "foods", "items": [
                    {"name": "普洱米线", "cost": 18, "tags": "小吃"},
                ]},
                {"type": "hotels", "items": [
                    {"hotelId": "H1", "name": "普洱酒店", "price": 320},
                ]},
            ]
        }
        cards, meta = normalize_cards_json(raw)
        blocks = {b["type"]: b for b in cards["cards"]}
        sight = blocks["sights"]["items"][0]
        food = blocks["foods"]["items"][0]
        hotel = blocks["hotels"]["items"][0]

        self.assertTrue(sight["poiKey"].startswith("sight:"))
        self.assertEqual(sight["taxonomy"]["primaryCode"], "nature")
        self.assertIn("family", sight["taxonomy"]["featureTags"])
        self.assertEqual(food["taxonomy"]["primaryCode"], "snack_fastfood")
        self.assertEqual(food["stayMin"], 30)
        self.assertEqual(hotel["taxonomy"]["domain"], "hotel")
        self.assertEqual(meta["sourceItemCounts"], {"sight": 2, "food": 1, "hotel": 1})
        self.assertEqual(meta["classified"]["sight"], 1)
        self.assertEqual(meta["unknown"]["sight"], 1)
        self.assertIn(sight["sourceId"], meta["sourceIdToPoiKey"])

    def test_invalid_primary_does_not_500(self):
        raw = {"sights": {"items": [{
            "name": "测试", "taxonomy": {"primaryCode": "not-exist"},
        }]}}
        _, meta = normalize_cards_json(raw)
        self.assertTrue(any("TAXONOMY_INVALID_ENUM" in w for w in meta["warnings"]))
        self.assertEqual(meta["invalid"]["sight"], 1)

    def test_sparse_real_world_fields_derive_facets(self):
        raw = {"cards": [
            {"type": "sights", "items": [
                {"name": "曼听御花园景区", "ticket": 40, "tags": "4A景区", "location": "100.8,22.0"},
                {"name": "总佛寺", "tags": "寺庙", "location": "100.8,22.0"},
            ]},
            {"type": "foods", "items": [
                {"name": "本地傣味小吃店", "cost": 35, "tags": "小吃", "location": "100.8,22.0"},
            ]},
        ]}
        cards, _ = normalize_cards_json(raw)
        blocks = {b["type"]: b for b in cards["cards"]}
        paid, temple = blocks["sights"]["items"]
        food = blocks["foods"]["items"][0]

        self.assertEqual(paid["taxonomy"]["facets"]["fee"], "paid")
        self.assertEqual(paid["taxonomy"]["facets"]["environment"], "outdoor")
        self.assertEqual(temple["taxonomy"]["primaryCode"], "history")
        self.assertIn("dine_in", food["taxonomy"]["featureTags"])
        self.assertIn("local_specialty", food["taxonomy"]["featureTags"])
        self.assertEqual(food["taxonomy"]["facets"]["priceLevel"], "low")


class ScoreAndBookingFieldsTest(unittest.TestCase):
    def normalize_one(self, domain, item):
        raw = {"cards": [{"type": f"{domain}s", "items": [item]}]}
        if domain == "food":
            raw["cards"][0]["type"] = "foods"
        cards, _ = normalize_cards_json(raw)
        return cards["cards"][0]["items"][0]

    def test_missing_ticket_is_unknown_and_reservation_hours_are_structured(self):
        item = self.normalize_one("sight", {
            "name": "测试展馆",
            "openTime": "09:00-18:00 最晚进入17:00",
            "tips": "需提前预约",
        })
        self.assertEqual(item["feeInfo"]["type"], "unknown")
        self.assertNotIn("fee", item["taxonomy"]["facets"])
        self.assertEqual(item["reservationInfo"]["status"], "required")
        self.assertIn("reservation_required", item["taxonomy"]["featureTags"])
        self.assertEqual(item["hoursInfo"]["status"], "scheduled")
        self.assertTrue(item["hoursInfo"]["referenceOnly"])
        self.assertIn("最晚进入17:00", item["hoursInfo"]["lateEntry"])
        structured = self.normalize_one("sight", {
            "name": "结构化时段展馆",
            "openTime": "周一至周日 10:00-22:00",
        })
        all_day = self.normalize_one("sight", {
            "name": "全天公园",
            "openTime": "24小时营业",
        })
        self.assertFalse(structured["hoursInfo"]["referenceOnly"])
        self.assertEqual(all_day["hoursInfo"]["status"], "all_day")
        self.assertFalse(all_day["hoursInfo"]["referenceOnly"])

    def test_dify_subscores_aggregate_with_fixed_weights(self):
        item = self.normalize_one("sight", {
            "name": "评分测试景点",
            "scoreDetails": {
                "reputation": 80,
                "fit": 90,
                "value": 70,
                "completeness": 100,
            },
        })
        self.assertEqual(item["scoreInfo"]["source"], "dify_rubric")
        self.assertEqual(item["recommendScore"], 84.0)
        self.assertEqual(item["scoreInfo"]["components"]["reputation"], 80.0)

    def test_hotel_multi_filters_use_separate_facet_groups(self):
        item = self.normalize_one("hotel", {
            "name": "测试亲子商务酒店",
            "tags": "近地铁 停车场 免费取消",
            "amenities": "亲子房 会议室",
        })
        facets = item["taxonomy"]["facets"]
        self.assertIn("transport_convenient", facets["locationFeature"])
        self.assertIn("family", facets["crowd"])
        self.assertIn("business", facets["crowd"])
        self.assertIn("parking", facets["facility"])
        self.assertIn("free_cancellation", facets["feature"])

    def test_chinese_facets_and_feature_labels_are_canonicalized(self):
        item = self.normalize_one("food", {
            "name": "测试本地菜馆",
            "taxonomy": {
                "primaryCode": "local_cuisine",
                "facets": {"priceLevel": "中", "taste": "辣"},
                "featureTags": ["本地特色", "堂食", "排骨", "素菜"],
            },
        })
        facets = item["taxonomy"]["facets"]
        self.assertEqual(facets["priceLevel"], "mid")
        self.assertEqual(facets["taste"], "spicy")
        self.assertIn("local_specialty", item["taxonomy"]["featureTags"])
        self.assertIn("dine_in", item["taxonomy"]["featureTags"])
        self.assertNotIn("排骨", item["taxonomy"]["featureTags"])


class AdapterTest(unittest.TestCase):
    def payload(self, **overrides):
        item = {
            "poiKey": "sight:amap:1",
            "domain": "sight",
            "name": "倒生根公园",
            "lat": 22.777,
            "lng": 100.966,
            "address": "振兴大道",
            "taxonomy": {"primaryCode": "city_leisure", "secondaryCode": "park_greenway"},
        }
        data = {
            "city": "普洱市",
            "startName": "普洱学院",
            "startLat": 22.77,
            "startLng": 100.96,
            "startDate": "2026-12-16",
            "dayCount": 2,
            "items": [item],
            "selections": {"sight:amap:1": {"mustGo": True, "stayMin": 120}},
        }
        data.update(overrides)
        return data

    def test_core_request_and_anchors(self):
        req = build_solver_request(self.payload())
        self.assertEqual(req["dayCount"], 2)
        self.assertTrue(req["balanceDays"])
        self.assertEqual(req["pois"][0]["poiId"], "sight:amap:1")
        self.assertTrue(req["pois"][0]["mustGo"])
        self.assertEqual(len(req["dayAnchors"]), 2)
        self.assertEqual(req["mealWindow"]["preferredLunch"], ["11:30", "13:30"])

    def test_customer_profile_and_mobility_defaults_are_passed(self):
        req = build_solver_request(self.payload(
            travelers="4",
            budgetLevel="economy",
            dietPreference="mild",
            withChildren=True,
            withElderly=True,
            mobilityPreference="relaxed",
        ))
        self.assertEqual(req["travelers"], 4)
        self.assertEqual(req["customerProfile"], {
            "travelers": 4,
            "budgetLevel": "economy",
            "withChildren": True,
            "withElderly": True,
            "dietPreference": "mild",
            "mobility": "relaxed",
        })
        self.assertEqual(req["walkMaxM"], 1200)
        self.assertEqual(req["walkBudgetM"], 2500)

    def test_strict_daily_quota_rejects_missing_meals_and_sights(self):
        with self.assertRaises(TravelPlanningError) as ctx:
            build_solver_request(self.payload(dayCount=1, enforceDailyRules=True))
        self.assertEqual(ctx.exception.code, "DAILY_QUOTA_NOT_MET")
        self.assertEqual(ctx.exception.details["missingMeals"], 2)
        self.assertEqual(ctx.exception.details["missingSights"], 1)

    def test_snacks_do_not_satisfy_lunch_dinner_quota(self):
        snack = {
            "poiKey": "food:amap:tea", "domain": "food", "name": "奶茶甜品店",
            "lat": 22.77, "lng": 100.96,
        }
        with self.assertRaises(TravelPlanningError) as ctx:
            build_solver_request(self.payload(
                dayCount=1,
                enforceDailyRules=True,
                items=[self.payload()["items"][0], snack],
                selections={},
            ))
        self.assertEqual(ctx.exception.code, "DAILY_QUOTA_NOT_MET")
        self.assertEqual(ctx.exception.details["missingMeals"], 2)

    def test_strict_daily_sight_max(self):
        sights = []
        selections = {}
        for i in range(4):
            key = f"sight:amap:{i}"
            sights.append({
                "poiKey": key, "domain": "sight", "name": f"景点{i}",
                "lat": 22.77 + i * 0.001, "lng": 100.96 + i * 0.001,
            })
            selections[key] = {"stayMin": 90}
        with self.assertRaises(TravelPlanningError) as ctx:
            build_solver_request(self.payload(
                dayCount=1, enforceDailyRules=True, items=sights, selections=selections,
            ))
        self.assertEqual(ctx.exception.code, "DAILY_SIGHT_LIMIT_EXCEEDED")

    def test_daily_quotas_are_passed_to_solver(self):
        req = build_solver_request(self.payload())
        self.assertEqual(req["dailyQuotas"], {
            "meals": 2,
            "mainMeals": 2,
            "lunch": 1,
            "dinner": 1,
            "minSights": 2,
            "maxSights": 3,
        })

    def test_hotel_blocked_until_lodging_enabled(self):
        hotel = {"poiKey": "hotel:r:1", "domain": "hotel", "name": "酒店", "lat": 1, "lng": 1}
        with self.assertRaises(TravelPlanningError) as ctx:
            build_solver_request(self.payload(items=[
                self.payload()["items"][0], hotel
            ]))
        self.assertEqual(ctx.exception.code, "LODGING_PLANNING_DISABLED")
        self.assertEqual(ctx.exception.status_code, 409)

    def test_lodging_enabled_without_selected_hotel_skips_anchor(self):
        req = build_solver_request(self.payload(), lodging_enabled=True)
        self.assertEqual(req["lodging"], [])
        self.assertEqual(req["lodgingNights"], [])

    def test_lodging_enabled_builds_night_assignments(self):
        hotel = {"poiKey": "hotel:r:1", "domain": "hotel", "name": "告庄酒店", "lat": 22.0, "lng": 100.8}
        req = build_solver_request(
            self.payload(items=[self.payload()["items"][0], hotel]),
            lodging_enabled=True,
        )
        self.assertEqual(req["lodgingNights"], ["hotel:r:1"])
        self.assertEqual(req["lodging"][0]["kind"], "hotel")
        self.assertEqual(req["lodging"][0]["lat"], 22.0)
        self.assertEqual(req["dayAnchors"][0]["end"]["type"], "stay_checkin")
        self.assertEqual(req["dayAnchors"][1]["start"]["type"], "stay")

    def test_multiple_hotels_without_dates_need_explicit_stays(self):
        first = {"poiKey": "hotel:r:1", "domain": "hotel", "name": "酒店一", "lat": 22.0, "lng": 100.8}
        second = {"poiKey": "hotel:r:2", "domain": "hotel", "name": "酒店二", "lat": 22.1, "lng": 100.9}
        with self.assertRaises(TravelPlanningError) as ctx:
            build_solver_request(
                self.payload(items=[self.payload()["items"][0], first, second]),
                lodging_enabled=True,
            )
        self.assertEqual(ctx.exception.code, "STAY_MULTI_DATE_REQUIRED")

    def test_missing_coordinates(self):
        item = {"poiKey": "sight:fp:x", "domain": "sight", "name": "无坐标"}
        with self.assertRaises(TravelPlanningError) as ctx:
            build_solver_request(self.payload(items=[item]))
        self.assertEqual(ctx.exception.code, "POI_LOCATION_MISSING")

    def test_one_day_has_no_hotel_anchor(self):
        req = build_solver_request(self.payload(dayCount=1))
        self.assertEqual(req["dayAnchors"], [])

    def test_unknown_open_window_is_not_dropped(self):
        item = dict(self.payload()["items"][0])
        item["openWindow"] = {
            "kind": "unknown",
            "confidence": "low",
            "unknownReason": "missing_hours",
        }
        req = build_solver_request(self.payload(items=[item], selections={}))
        self.assertEqual(req["pois"][0]["openWindow"]["kind"], "unknown")

    def test_all_day_open_window_is_not_dropped(self):
        item = dict(self.payload()["items"][0])
        item["openWindow"] = {
            "kind": "all_day",
            "segments": [],
            "weekCoverageComplete": True,
            "confidence": "high",
        }
        req = build_solver_request(self.payload(items=[item], selections={}))
        self.assertEqual(req["pois"][0]["openWindow"]["kind"], "all_day")

    def test_reference_open_window_keeps_reference_only_flag(self):
        item = dict(self.payload()["items"][0])
        item["openTime"] = "09:00-17:00"
        req = build_solver_request(self.payload(items=[item], selections={}))
        window = req["pois"][0]["openWindow"]
        self.assertEqual("open_window", window["kind"])
        self.assertTrue(window["referenceOnly"])


if __name__ == "__main__":
    unittest.main()
