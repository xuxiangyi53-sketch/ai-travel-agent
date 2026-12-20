const assert = require("assert");
const X = require("../../static/explore/store.js");

class MemoryStorage {
  constructor() { this.map = new Map(); }
  getItem(key) { return this.map.has(key) ? this.map.get(key) : null; }
  setItem(key, value) { this.map.set(key, String(value)); }
  removeItem(key) { this.map.delete(key); }
}

class QuotaStorage extends MemoryStorage {
  constructor(mode = "once") {
    super();
    this.mode = mode;
    this.mainWrites = 0;
  }
  setItem(key, value) {
    if (key === X.KEYS.basket) {
      this.mainWrites += 1;
      if (this.mode === "always" || (this.mode === "once" && this.mainWrites === 1)) {
        const err = new Error("QuotaExceededError");
        err.name = "QuotaExceededError";
        throw err;
      }
    }
    super.setItem(key, value);
  }
}

async function main() {
  assert.strictEqual(X.isoWeekday("2026-12-20"), 7);
  assert.strictEqual(X.isoWeekday("2026-12-15"), 2);

  const window = X.buildOpenWindow({ openTime: "11:00", closeTime: "14:00" }, "2026-12-20");
  assert.deepStrictEqual(window.segments[0].weekdays, [7]);
  assert.strictEqual(window.confidence, "user");
  assert.strictEqual(X.buildOpenWindow({ openTime: "22:00", closeTime: "02:00" }, "2026-12-20"), null);

  assert.strictEqual(X.defaultStayMin("sight"), 120);
  assert.strictEqual(X.defaultStayMin("food"), 90);

  const fp1 = await X.manualFingerprint({ name: "巷口米干", category: "food", cityName: "普洱市" });
  const fp2 = await X.manualFingerprint({
    name: "巷口米干", category: "food", cityName: "普洱市",
    lat: 22.7, lng: 100.9, adcode: "530800",
  });
  assert.match(fp1, /^fp_[0-9a-f]{16}$/);
  assert.strictEqual(fp1, fp2);

  const manual = {
    provider: "manual", providerPoiId: null, tempFingerprint: fp1,
    dedupeKey: `manual:${fp1}`, solverPoiId: `tmp_${fp1}`,
    name: "巷口米干", category: "food", cityName: "普洱市",
    classification: { primaryKey: null, secondaryKey: null, facets: {}, preferences: [] },
  };
  const item = X.makeBasketItem(manual, { source: "manual" });
  assert.strictEqual(item.dedupeKey, `manual:${fp1}`);
  assert.strictEqual(item.solverPoiId, `tmp_${fp1}`);
  assert.strictEqual(item.stayMin, 90);
  assert.strictEqual(item.stayMinSource, "default");
  assert.strictEqual(item.dayIndex, null);

  const outCity = X.decorateItem(
    { ...item, adcode: "530100", lat: 25.0, lng: 102.7 },
    { name: "普洱市", adcode: "530800" }
  );
  assert.ok(outCity.blockers.includes("out_of_city"));

  const sameCityMissingCode = X.decorateItem(
    { ...item, adcode: null, lat: 22.7, lng: 100.9, cityName: "普洱市" },
    { name: "普洱市", adcode: "530800" }
  );
  assert.deepStrictEqual(sameCityMissingCode.blockers, []);
  assert.ok(sameCityMissingCode.warnings.includes("adcode_missing"));

  const unknownManual = X.decorateItem(
    { ...item, lat: null, lng: null, verificationState: "unknown" },
    { name: "普洱市", adcode: "530800" }
  );
  assert.ok(unknownManual.blockers.includes("missing_location"));
  assert.ok(!unknownManual.blockers.includes("unknown"));

  const storage = new MemoryStorage();
  const basket = new X.BasketStore(storage);
  const added = basket.add({
    dedupeKey: "amap:B1", solverPoiId: "amap_B1", providerPoiId: "B1",
    name: "洗马河公园", category: "sight", lat: 22.79, lng: 100.98,
    adcode: "530800", cityName: "普洱市",
  });
  assert.strictEqual(added.created, true);
  assert.strictEqual(basket.add({
    dedupeKey: "amap:B1", solverPoiId: "amap_B1", name: "洗马河公园",
    category: "sight", lat: 22.79, lng: 100.98,
  }).duplicate, true);

  basket.applyCapacity({
    unplacedPoiIds: ["amap_B1"],
    diagnostics: [{ poiId: "amap_B1", distanceM: 1200, staySec: 7200 }],
  });
  assert.strictEqual(basket.rawList()[0].capacityRejected, true);
  basket.update(added.item.basketItemId, { mealPeriod: "lunch" });
  assert.strictEqual(basket.rawList()[0].capacityRejected, true);
  basket.update(added.item.basketItemId, { stayMin: 60, stayMinSource: "user" });
  assert.strictEqual(basket.rawList()[0].capacityRejected, false);
  assert.strictEqual(basket.rawList()[0].lastCapacityDiagnostic, null);

  const favStorage = new MemoryStorage();
  const favs = new X.FavoritesStore(favStorage);
  const poi = {
    dedupeKey: "amap:F1", providerPoiId: "F1", name: "测试点", category: "sight",
    lat: 1, lng: 2, classification: { primaryKey: "nature" },
  };
  favs.upsert(poi);
  const oldSnapshot = JSON.parse(favStorage.getItem(X.KEYS.favorites));
  favs.remove("amap:F1");
  const reloaded = new X.FavoritesStore(favStorage);
  reloaded.mergeRemote(oldSnapshot);
  assert.strictEqual(reloaded.has("amap:F1"), false);

  const draft = X.createDraft({
    city: "普洱市", startName: "普洱学院", startLat: 22.7, startLng: 100.9,
    basketItemIds: [added.item.basketItemId], startDate: "2026-12-20",
  });
  assert.strictEqual(draft.dayCount, 1);
  assert.ok(X.isDraftValid(draft));
  assert.strictEqual(X.isDraftValid({ ...draft, expiresAt: "2000-01-01T00:00:00Z" }), false);

  basket.update(added.item.basketItemId, {
    hoursInput: { openTime: "11:00", closeTime: "14:00" },
  });
  const request = X.buildPlanRequest(draft, basket.rawList());
  assert.strictEqual(request.adcode, null);
  assert.strictEqual(request.start.adcode, null);
  assert.strictEqual(request.pois[0].dayIndex, null);
  assert.deepStrictEqual(request.pois[0].openWindow.segments[0].weekdays, [7]);
  for (const forbidden of ["mealPeriod", "basketItemId", "dedupeKey", "capacityRejected", "photoUrl", "photoSource"]) {
    assert.ok(!(forbidden in request.pois[0]), forbidden);
  }

  const photoPoi = {
    dedupeKey: "amap:PHOTO1", providerPoiId: "PHOTO1", name: "那柯里茶马驿站",
    category: "sight", lat: 23.1, lng: 101.0, adcode: "530800", cityName: "普洱市",
    photoUrl: "https://store.example.com/a.jpg?x=1", photoSource: "amap",
  };
  const photoFav = X.makeFavorite(photoPoi);
  assert.strictEqual(photoFav.photoUrl, photoPoi.photoUrl);
  assert.strictEqual(photoFav.photoSource, "amap");
  assert.strictEqual(photoFav.identity.photoUrl, photoPoi.photoUrl);
  const photoBasketItem = X.makeBasketItem(photoFav, { source: "favorite" });
  assert.strictEqual(photoBasketItem.photoUrl, photoPoi.photoUrl);
  assert.strictEqual(photoBasketItem.photoSource, "amap");
  const photoRequest = X.buildPlanRequest(
    X.createDraft({ city: "普洱市", startName: "起点", startLat: 22.7, startLng: 100.9, startDate: "2026-12-20" }),
    [photoBasketItem]
  );
  assert.ok(!("photoUrl" in photoRequest.pois[0]));
  assert.ok(!("photoSource" in photoRequest.pois[0]));

  assert.strictEqual(X.photoFieldsFromPoi({ photoUrl: "javascript:alert(1)" }).photoUrl, null);
  assert.strictEqual(X.photoFieldsFromPoi({ photoUrl: "data:image/png;base64,aaaa" }).photoUrl, null);
  assert.strictEqual(X.photoFieldsFromPoi({ photoUrl: "vbscript:msgbox(1)" }).photoUrl, null);
  assert.strictEqual(
    X.isSafePhotoUrl("/static/photos/a.jpg", "http://127.0.0.1:5050/explore/"),
    "http://127.0.0.1:5050/static/photos/a.jpg"
  );
  assert.strictEqual(
    X.photoFieldsFromPoi({ photoUrl: "https://example.com/a.jpg", photoSource: "unknown" }).photoSource,
    null
  );
  assert.strictEqual(
    X.photoFieldsFromPoi({ photoUrl: "https://store.is.autonavi.com/showpic/a.jpg" }).photoSource,
    "amap"
  );

  const photoMergeStorage = new MemoryStorage();
  const photoFavorites = new X.FavoritesStore(photoMergeStorage);
  photoFavorites.upsert(photoPoi);
  photoFavorites.upsert({ ...photoPoi, photoUrl: null, photoSource: null });
  assert.strictEqual(photoFavorites.list()[0].photoUrl, photoPoi.photoUrl);
  assert.strictEqual(photoFavorites.list()[0].photoSource, "amap");

  const quotaOnce = new QuotaStorage("once");
  const quotaBasket = new X.BasketStore(quotaOnce);
  quotaBasket.add(photoPoi);
  assert.strictEqual(quotaBasket.photoPersistDegraded, true);
  const persistedWithoutPhoto = JSON.parse(quotaOnce.getItem(X.KEYS.basket));
  assert.strictEqual(persistedWithoutPhoto.items[0].photoUrl, undefined);
  assert.strictEqual(quotaBasket.rawList()[0].photoUrl, photoPoi.photoUrl);

  const quotaAlways = new QuotaStorage("always");
  const alwaysBasket = new X.BasketStore(quotaAlways);
  assert.throws(
    () => alwaysBasket.add({ ...photoPoi, dedupeKey: "amap:PHOTO2", solverPoiId: "PHOTO2" }),
    (err) => err.code === "PHOTO_STORAGE_FULL"
  );

  const nonceStorage = new MemoryStorage();
  const nonce = X.createAutorunNonce();
  assert.strictEqual(X.consumeAutorunNonce(nonceStorage, nonce, { now: 1000 }).reason, "ready");
  assert.strictEqual(X.consumeAutorunNonce(nonceStorage, nonce, { now: 2000 }).reason, "already_consumed");
  assert.strictEqual(X.consumeAutorunNonce(nonceStorage, "bad nonce").reason, "invalid");
  const expiredNonce = X.createAutorunNonce();
  X.consumeAutorunNonce(nonceStorage, expiredNonce, { now: 0, ttl: 10 });
  assert.strictEqual(
    X.consumeAutorunNonce(nonceStorage, expiredNonce, { now: 100, ttl: 10 }).reason,
    "ready"
  );
  const brokenStorage = {
    getItem() { throw new Error("blocked"); },
    setItem() { throw new Error("blocked"); },
    removeItem() {},
  };
  assert.strictEqual(X.consumeAutorunNonce(brokenStorage, X.createAutorunNonce()).reason, "storage_error");

  const pendingStorage = new MemoryStorage();
  assert.strictEqual(X.readPendingPlan(pendingStorage, 1000), null);
  X.markPendingPlan(pendingStorage, { draftId: "draft_test", startedAt: 0 });
  assert.strictEqual(X.readPendingPlan(pendingStorage, 1000).status, "active");
  const stalePending = X.readPendingPlan(pendingStorage, X.PENDING_STALE_AFTER_MS + 1);
  assert.strictEqual(stalePending.status, "stale");
  assert.strictEqual(stalePending.stale, true);
  assert.ok(pendingStorage.getItem(X.PENDING_PLAN_KEY));
  X.clearPendingPlan(pendingStorage);
  assert.strictEqual(X.readPendingPlan(pendingStorage), null);

  console.log("explore store contract tests passed");
}

main().catch((err) => { console.error(err); process.exit(1); });
