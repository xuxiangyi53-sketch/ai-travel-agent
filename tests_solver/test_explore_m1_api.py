import os
import unittest
from unittest.mock import patch

os.environ.setdefault("EXPLORE_SEARCH_RATE_PER_MIN", "0")

import app as original_app  # noqa: E402
from explore_web import routes_explore  # noqa: E402


class ExploreCatalogTest(unittest.TestCase):
    def setUp(self):
        self.client = original_app.app.test_client()

    def test_catalog_only_contains_enabled_m1_schema(self):
        resp = self.client.get("/api/explore/catalog")
        self.assertEqual(200, resp.status_code)
        data = resp.get_json()
        self.assertEqual("explore-catalog-v1", data["catalogVersion"])
        self.assertEqual(["sight", "food"], [x["key"] for x in data["categories"]])

        base_fields = {
            "key", "label", "selection", "support", "runtimeStatus",
            "source", "queryBehavior", "displayStyle", "tooltip",
        }
        for chip in data["chips"]:
            self.assertEqual(base_fields | {"group"}, set(chip.keys()))
            self.assertNotIn("selected", chip)
            self.assertNotIn("disabled", chip)
            self.assertIn(chip["runtimeStatus"], {
                "verified", "derived", "preference", "unverified", "stale", "unavailable"
            })

        sight = next(x for x in data["categories"] if x["key"] == "sight")
        food = next(x for x in data["categories"] if x["key"] == "food")
        self.assertEqual(3, len(sight["primaryGroups"]))
        self.assertEqual(4, len(food["primaryGroups"]))

    def test_explore_page_and_assets_are_mounted(self):
        page = self.client.get("/explore/")
        self.assertEqual(200, page.status_code)
        html = page.get_data(as_text=True)
        self.assertIn("本次路线清单", html)
        self.assertIn("/static/explore/store.js", html)
        self.assertIn("/static/explore/app.js", html)

        for asset in ("/static/explore/store.js", "/static/explore/app.js",
                      "/static/explore/bridge.js", "/static/explore/explore.css"):
            with self.client.get(asset) as resp:
                self.assertEqual(200, resp.status_code, asset)
                resp.get_data()


class ExploreSearchTest(unittest.TestCase):
    def setUp(self):
        self.client = original_app.app.test_client()
        routes_explore._RATE_BUCKETS.clear()
        routes_explore._SEARCH_CACHE.clear()

    def _amap_poi(self):
        return {
            "id": "B0FF123",
            "name": "洗马河公园",
            "address": "振兴大道",
            "location": "100.983,22.791",
            "adcode": "530800",
            "pname": "云南省",
            "cityname": "普洱市",
            "adname": "思茅区",
            "biz_ext": {"open_time": "08:00-18:00", "cost": "免费", "rating": "4.7"},
            "photos": [],
        }

    def test_search_validates_city_and_filter_limit(self):
        resp = self.client.post("/api/explore/search", json={"city": ""})
        self.assertEqual(400, resp.status_code)
        self.assertEqual("CITY_REQUIRED", resp.get_json()["error"])

        resp = self.client.post("/api/explore/search", json={
            "city": "普洱市", "category": "sight", "primaryKey": "nature",
            "facets": {"fee": "free", "environment": "outdoor"},
            "preferences": ["family", "couple"],
        })
        self.assertEqual(400, resp.status_code)
        self.assertEqual("INVALID_FILTERS", resp.get_json()["error"])

        resp = self.client.post("/api/explore/search", json={
            "city": "普洱市", "category": "sight", "primaryKey": "nature",
            "facets": {"unknownDim": "x"},
        })
        self.assertEqual(400, resp.status_code)
        self.assertEqual("INVALID_FILTERS", resp.get_json()["error"])

    def test_search_relaxes_preferences_and_maps_stable_ids(self):
        calls = []

        def fake_amap_get(path, params):
            calls.append(params)
            if "亲子" in params["keywords"]:
                return {"status": "1", "count": "0", "pois": []}
            return {"status": "1", "count": "1", "pois": [self._amap_poi()]}

        with patch.object(routes_explore, "_amap_get", side_effect=fake_amap_get):
            resp = self.client.post("/api/explore/search", json={
                "city": "普洱市",
                "adcode": "530800",
                "category": "sight",
                "primaryKey": "nature",
                "secondaryKey": "lake_mountain_sea",
                "facets": {"fee": "free"},
                "preferences": ["family"],
                "page": 1,
                "pageSize": 20,
            })

        self.assertEqual(200, resp.status_code)
        data = resp.get_json()
        self.assertTrue(data["relaxedFilters"]["applied"])
        self.assertEqual(["fee_free", "family"], data["relaxedFilters"]["removedPreferences"])
        self.assertIsNone(data["relaxedFilters"]["removedSecondary"])
        self.assertEqual(1, len(data["items"]))

        item = data["items"][0]
        self.assertEqual("amap:B0FF123", item["dedupeKey"])
        self.assertEqual("amap_B0FF123", item["solverPoiId"])
        self.assertEqual("ok", item["locationStatus"])
        self.assertEqual(4.7, item["rating"])
        self.assertEqual("mid", item["referenceHours"]["confidence"])
        self.assertIn("fetchedAt", item["referenceHours"])
        self.assertEqual("nature", item["classification"]["primaryKey"])
        self.assertTrue(any(c["key"] == "verified_rating" for c in item["chips"]))

    def test_page_size_is_clamped_instead_of_rejected(self):
        calls = []

        def fake_amap_get(path, params):
            calls.append(params)
            return {"status": "1", "count": "0", "pois": []}

        with patch.object(routes_explore, "_amap_get", side_effect=fake_amap_get):
            resp = self.client.post("/api/explore/search", json={
                "city": "普洱市", "category": "food", "primaryKey": "local_cuisine",
                "pageSize": 999,
            })
        self.assertEqual(200, resp.status_code)
        self.assertEqual(50, resp.get_json()["pageSize"])
        self.assertLessEqual(int(calls[0]["offset"]), 25)


if __name__ == "__main__":
    unittest.main()
