/* 巷味旅行 M1 本地状态核心。
 * 同时可在浏览器和 Node 测试中加载；不依赖框架。
 */
(function (root, factory) {
  if (typeof module === "object" && module.exports) module.exports = factory();
  else root.XWYExplore = factory();
})(typeof self !== "undefined" ? self : this, function () {
  "use strict";

  const KEYS = {
    favorites: "xwy_favorites_v1",
    basket: "xwy_route_basket_v1",
    draft: "xwy_plan_draft_v1",
    corruptSuffix: "__corrupt_latest",
  };
  const DRAFT_TTL_MS = 24 * 60 * 60 * 1000;
  const TOMBSTONE_TTL_MS = 30 * 24 * 60 * 60 * 1000;
  const AUTORUN_NONCE_TTL_MS = DRAFT_TTL_MS;
  const PENDING_PLAN_KEY = "xwy_pending_plan_v1";
  const PENDING_STALE_AFTER_MS = 5 * 60 * 1000;
  const MAX_BASKET_ITEMS = 6;
  const MEAL_PERIODS = ["breakfast", "lunch", "afternoon_tea", "dinner", "night_snack"];
  const REQUEST_FIELDS = new Set([
    "city", "adcode", "startName", "startLat", "startLng", "startAdcode",
    "startDate", "dayCount", "taxiAllowed", "walkMaxM", "walkBudgetM",
    "lat", "lng", "adcode", "stayMin", "mustGo", "hoursInput", "dayIndex",
  ]);

  function nowIso() { return new Date().toISOString(); }
  function uid(prefix) {
    const rand = (globalThis.crypto && crypto.randomUUID)
      ? crypto.randomUUID().replace(/-/g, "")
      : `${Date.now().toString(36)}${Math.random().toString(36).slice(2, 12)}`;
    return `${prefix}_${rand}`;
  }
  function cmid() { return uid("cmid"); }
  function isNonEmptyString(v) { return typeof v === "string" && v.trim().length > 0; }
  function finiteNumber(v) {
    if (v === null || v === undefined || v === "") return null;
    const n = Number(v);
    return Number.isFinite(n) ? n : null;
  }
  function normalizeCityName(name) {
    return String(name || "").trim()
      .replace(/(壮族|彝族|哈尼族|傣族|白族|回族|苗族|瑶族)?自治州$/, "")
      .replace(/地区$|盟$|市$/, "");
  }
  function cityScopeCode(adcode, cityName) {
    const code = String(adcode || "").replace(/\D/g, "");
    if (/^(11|12|31|50)/.test(code)) return code.slice(0, 2);
    if (/^\d{6}$/.test(code)) return code.slice(0, 4);
    const name = String(cityName || "");
    if (/北京/.test(name)) return "11";
    if (/天津/.test(name)) return "12";
    if (/上海/.test(name)) return "31";
    if (/重庆/.test(name)) return "50";
    return null;
  }
  function isoWeekday(dateStr) {
    const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(dateStr || ""));
    if (!m) return null;
    const d = new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]));
    if (Number.isNaN(d.getTime())) return null;
    const jsDay = d.getDay();
    return jsDay === 0 ? 7 : jsDay;
  }
  function isValidHHMM(v) {
    return typeof v === "string" && /^([01]\d|2[0-3]):[0-5]\d$/.test(v);
  }
  function validHoursInput(hours) {
    if (!hours) return true;
    const o = hours.openTime, c = hours.closeTime;
    if (!o && !c) return true;
    if (!isValidHHMM(o) || !isValidHHMM(c)) return false;
    return o < c; // M1 不支持跨午夜
  }
  function buildOpenWindow(hoursInput, startDate) {
    if (!hoursInput || !hoursInput.openTime || !hoursInput.closeTime) return null;
    if (!validHoursInput(hoursInput)) return null;
    const weekday = isoWeekday(startDate);
    if (!weekday) return null;
    return {
      kind: "open_window",
      confidence: "user",
      weekCoverageComplete: true,
      source: "manual_input",
      segments: [{
        openTime: hoursInput.openTime,
        closeTime: hoursInput.closeTime,
        weekdays: [weekday],
      }],
    };
  }
  function defaultStayMin(category) { return category === "food" ? 90 : 120; }

  async function sha256Short(text) {
    const data = new TextEncoder().encode(text);
    if (globalThis.crypto && crypto.subtle) {
      const digest = await crypto.subtle.digest("SHA-256", data);
      return Array.from(new Uint8Array(digest))
        .map((b) => b.toString(16).padStart(2, "0")).join("").slice(0, 16);
    }
    // 仅用于非安全上下文/旧测试环境的稳定兜底；浏览器 localhost 通常有 subtle。
    let h1 = 0x811c9dc5, h2 = 0x1000193;
    for (const byte of data) {
      h1 = Math.imul(h1 ^ byte, 16777619);
      h2 = Math.imul(h2 + byte, 2246822519);
    }
    return (h1 >>> 0).toString(16).padStart(8, "0") + (h2 >>> 0).toString(16).padStart(8, "0");
  }

  async function manualFingerprint(input) {
    // 只使用创建时已稳定的语义字段；后续补坐标/adcode 不改变首次固化的指纹。
    const basis = [
      normalizeCityName(input.cityName),
      input.category,
      String(input.name || "").trim().toLocaleLowerCase("zh-CN"),
    ].join("|");
    return `fp_${await sha256Short(basis)}`;
  }

  function isSafePhotoUrl(value, baseUrl) {
    if (!isNonEmptyString(value)) return null;
    const raw = value.trim();
    if (/^(javascript|data|vbscript|file|blob):/i.test(raw)) return null;

    let base = baseUrl;
    if (!base && typeof location !== "undefined" && location?.href) base = location.href;
    try {
      const url = new URL(raw, base || "http://local.invalid/");
      if (url.protocol !== "http:" && url.protocol !== "https:") return null;
      if (!base && !/^https?:\/\//i.test(raw) && !raw.startsWith("//") && !raw.startsWith("/")) {
        return null;
      }
      return url.toString();
    } catch {
      return null;
    }
  }

  function photoFieldsFromPoi(poi) {
    const root = poi && typeof poi === "object" ? poi : {};
    const identity = root.identity && typeof root.identity === "object" ? root.identity : {};
    const source = { ...identity, ...root };
    const photoUrl = isSafePhotoUrl(source.photoUrl, source.photoBaseUrl);
    let photoSource = null;
    if (photoUrl) {
      let host = "";
      try { host = new URL(photoUrl).hostname; } catch { host = ""; }
      const fromAmapHost = /(^|\.)(amap|autonavi)\.com$/i.test(host);
      if (source.photoSource === "amap" || source.provider === "amap" || fromAmapHost) {
        photoSource = "amap";
      }
    }
    return { photoUrl, photoSource };
  }

  function pickPhotoFields(existing, candidate, candidateUpdatedAt) {
    const oldPhoto = photoFieldsFromPoi(existing || {});
    const nextPhoto = photoFieldsFromPoi(candidate || {});
    if (nextPhoto.photoUrl && !oldPhoto.photoUrl) return nextPhoto;
    if (!nextPhoto.photoUrl && oldPhoto.photoUrl) return oldPhoto;
    if (nextPhoto.photoUrl && oldPhoto.photoUrl) {
      const oldTime = new Date(existing?.updatedAt || 0).getTime() || 0;
      const nextTime = new Date(candidateUpdatedAt || candidate?.updatedAt || 0).getTime() || 0;
      return nextTime >= oldTime ? nextPhoto : oldPhoto;
    }
    return nextPhoto;
  }

  function identityFromPoi(poi) {
    return {
      name: poi.name,
      address: poi.address || null,
      lat: finiteNumber(poi.lat),
      lng: finiteNumber(poi.lng),
      adcode: poi.adcode || null,
      cityName: poi.cityName || null,
      ...photoFieldsFromPoi(poi),
    };
  }

  function classificationFromPoi(poi) {
    return poi.classification || {
      catalogVersion: "explore-catalog-v1",
      primaryKey: null,
      secondaryKey: null,
      facets: {},
      preferences: [],
    };
  }

  function makeFavorite(poi, source = "search") {
    const ts = nowIso();
    const provider = poi.provider || (poi.dedupeKey?.startsWith("manual:") ? "manual" : "amap");
    const dedupeKey = poi.dedupeKey;
    const verificationState = provider === "manual" && (poi.lat == null || poi.lng == null)
      ? "unknown" : "fresh";
    const verificationSource = provider === "manual"
      ? (poi.verificationSource || (poi.lat != null ? "user_manual_coordinates" : "user_input"))
      : "amap_text_search";
    return {
      schemaVersion: 1,
      favoriteId: poi.favoriteId || uid("fav"),
      clientMutationId: cmid(),
      provider,
      providerPoiId: poi.providerPoiId || null,
      tempFingerprint: poi.tempFingerprint || null,
      dedupeKey,
      category: inferCategory(poi),
      classification: classificationFromPoi(poi),
      identity: identityFromPoi(poi),
      ...photoFieldsFromPoi(poi),
      referenceHours: poi.referenceHours || null,
      verificationState,
      lastVerifiedAt: verificationState === "fresh" ? ts : null,
      verificationSource,
      createdAt: poi.createdAt || ts,
      updatedAt: ts,
    };
  }

  function inferCategory(poi) {
    if (poi.category === "food" || poi.kind === "food") return "food";
    const primary = classificationFromPoi(poi).primaryKey || "";
    return ["local_cuisine", "snack_fastfood", "hotpot_bbq", "dessert_drink"].includes(primary)
      ? "food" : "sight";
  }

  function makeBasketItem(poi, options = {}) {
    const ts = nowIso();
    const category = inferCategory(poi);
    const stayMin = finiteNumber(poi.stayMin) || defaultStayMin(category);
    const identity = poi.identity || poi;
    return {
      schemaVersion: 1,
      basketItemId: options.basketItemId || uid("bi"),
      favoriteId: options.favoriteId || poi.favoriteId || null,
      source: options.source || poi.source || "search_direct",
      provider: poi.provider || (poi.dedupeKey?.startsWith("manual:") ? "manual" : "amap"),
      providerPoiId: poi.providerPoiId || null,
      tempFingerprint: poi.tempFingerprint || null,
      dedupeKey: poi.dedupeKey,
      solverPoiId: poi.solverPoiId,
      category,
      classification: classificationFromPoi(poi),
      name: identity.name,
      address: identity.address || null,
      lat: finiteNumber(identity.lat),
      lng: finiteNumber(identity.lng),
      adcode: identity.adcode || null,
      cityName: identity.cityName || null,
      ...photoFieldsFromPoi(poi),
      referenceHours: poi.referenceHours || null,
      stayMin,
      stayMinSource: poi.stayMinSource || (finiteNumber(poi.stayMin) ? "user" : "default"),
      mustGo: Boolean(poi.mustGo),
      mealPeriod: MEAL_PERIODS.includes(poi.mealPeriod) ? poi.mealPeriod : null,
      mealPeriodNote: poi.mealPeriodNote || null,
      dayIndex: null,
      hoursInput: poi.hoursInput || null,
      verificationState: poi.verificationState || "fresh",
      lastVerifiedAt: poi.lastVerifiedAt || ts,
      verificationSource: poi.verificationSource || "amap_text_search",
      cityConfirmed: Boolean(poi.cityConfirmed),
      blockers: [],
      blockersDerivedAt: null,
      warnings: [],
      capacityRejected: false,
      lastCapacityDiagnostic: null,
      createdAt: poi.createdAt || ts,
      updatedAt: ts,
    };
  }

  function deriveWarnings(item) {
    const warnings = [];
    if (item.stayMinSource === "default") warnings.push("default_stay");
    const h = item.referenceHours;
    if (h && h.rawText && (
      h.weekCoverageComplete === false ||
      h.confidence === "low" ||
      h.kind === "unknown" ||
      !h.segments?.length
    )) warnings.push("reference_hours_unverified");
    if (item.mealPeriod || item.mealPeriodNote) warnings.push("meal_period_local_only");
    if (!cityScopeCode(item.adcode, item.cityName)) warnings.push("adcode_missing");
    return warnings;
  }

  function deriveBlockers(item, targetCity = null) {
    const blockers = [];
    const lat = finiteNumber(item.lat);
    const lng = finiteNumber(item.lng);
    if (lat == null || lng == null) blockers.push("missing_location");
    else if (lat < -90 || lat > 90 || lng < -180 || lng > 180) blockers.push("invalid_coordinates");

    if (item.hoursInput && !validHoursInput(item.hoursInput)) blockers.push("invalid_hours");

    if (targetCity && !item.cityConfirmed) {
      const targetScope = cityScopeCode(targetCity.adcode, targetCity.name);
      const itemScope = cityScopeCode(item.adcode, item.cityName);
      const targetName = normalizeCityName(targetCity.name);
      const itemName = normalizeCityName(item.cityName);
      if (targetScope && itemScope && targetScope !== itemScope) {
        blockers.push("out_of_city");
      } else if (targetName && itemName && targetName !== itemName) {
        blockers.push("out_of_city");
      } else if (
        (targetScope && !itemScope && itemName && targetName !== itemName) ||
        (!targetScope && targetName && itemName && targetName !== itemName)
      ) {
        blockers.push("out_of_city");
      } else {
        const sameName = targetName && itemName && targetName === itemName;
        const sameScope = targetScope && itemScope && targetScope === itemScope;
        if (!sameName && !sameScope) blockers.push("city_unverified");
      }
    }
    return [...new Set(blockers)];
  }

  function decorateItem(item, targetCity) {
    const blockers = deriveBlockers(item, targetCity);
    const warnings = deriveWarnings(item);
    return { ...item, blockers, warnings, blockersDerivedAt: nowIso() };
  }

  function findDuplicate(items, candidate, excludeId = null) {
    const cLat = finiteNumber(candidate.lat);
    const cLng = finiteNumber(candidate.lng);
    const cName = normalizeCityName(candidate.name || candidate.identity?.name);
    return items.find((x) => {
      if (excludeId && x.basketItemId === excludeId) return false;
      if (candidate.dedupeKey && x.dedupeKey === candidate.dedupeKey) return true;
      if (cLat == null || cLng == null || x.lat == null || x.lng == null) return false;
      const near = Math.abs(x.lat - cLat) < 0.001 && Math.abs(x.lng - cLng) < 0.001;
      const sameName = normalizeCityName(x.name) === cName;
      return near && sameName;
    }) || null;
  }

  function toSolverPoi(item, startDate) {
    const openWindow = buildOpenWindow(item.hoursInput, startDate);
    return {
      poiId: item.solverPoiId,
      name: item.name,
      lat: finiteNumber(item.lat),
      lng: finiteNumber(item.lng),
      adcode: item.adcode || null,
      kind: item.category === "food" ? "food" : "sight",
      stayMin: Number(item.stayMin),
      mustGo: Boolean(item.mustGo),
      dayIndex: null,
      openWindow,
    };
  }

  function buildPlanRequest(draft, items) {
    const startDate = draft.startDate;
    return {
      city: draft.city,
      adcode: draft.adcode || null,
      startDate,
      dayCount: 1,
      taxiAllowed: draft.taxiAllowed !== false,
      walkMaxM: Number(draft.walkMaxM || 3000),
      walkBudgetM: Number(draft.walkBudgetM || 6000),
      start: {
        name: draft.startName,
        lat: Number(draft.startLat),
        lng: Number(draft.startLng),
        adcode: draft.startAdcode || draft.adcode || null,
      },
      pois: items.map((x) => toSolverPoi(x, startDate)),
    };
  }

  function applyCapacityRejection(items, error) {
    const ids = new Set([
      ...(error?.unplacedPoiIds || []),
      ...(error?.diagnostics || []).map((d) => d.poiId),
    ]);
    const diagById = new Map((error?.diagnostics || []).map((d) => [d.poiId, d]));
    return items.map((item) => {
      if (!ids.has(item.solverPoiId)) return item;
      return {
        ...item,
        capacityRejected: true,
        lastCapacityDiagnostic: diagById.get(item.solverPoiId) || { poiId: item.solverPoiId },
        updatedAt: nowIso(),
      };
    });
  }

  function clearCapacity(items) {
    return items.map((x) => x.capacityRejected || x.lastCapacityDiagnostic
      ? { ...x, capacityRejected: false, lastCapacityDiagnostic: null, updatedAt: nowIso() }
      : x);
  }

  function requestPatchChanged(patch) {
    return Object.keys(patch || {}).some((key) => REQUEST_FIELDS.has(key));
  }

  function createDraft(params = {}, existing = null) {
    const ts = nowIso();
    if (existing && existing.draftId && new Date(existing.expiresAt).getTime() > Date.now()) {
      return {
        ...existing,
        ...params,
        draftVersion: 1,
        dayCount: 1,
        updatedAt: ts,
      };
    }
    return {
      draftVersion: 1,
      draftId: uid("draft"),
      city: params.city || "",
      adcode: params.adcode || null,
      startName: params.startName || "",
      startLat: finiteNumber(params.startLat),
      startLng: finiteNumber(params.startLng),
      startAdcode: params.startAdcode || params.adcode || null,
      startDate: params.startDate || defaultStartDate(),
      dayCount: 1,
      taxiAllowed: params.taxiAllowed !== false,
      walkMaxM: Number(params.walkMaxM || 3000),
      walkBudgetM: Number(params.walkBudgetM || 6000),
      basketItemIds: params.basketItemIds || [],
      createdAt: ts,
      updatedAt: ts,
      expiresAt: new Date(Date.now() + DRAFT_TTL_MS).toISOString(),
    };
  }

  function defaultStartDate() {
    const d = new Date();
    d.setDate(d.getDate() + 1);
    const y = d.getFullYear();
    const m = String(d.getMonth() + 1).padStart(2, "0");
    const day = String(d.getDate()).padStart(2, "0");
    return `${y}-${m}-${day}`;
  }

  function isDraftValid(draft) {
    return Boolean(draft?.draftId && draft.expiresAt &&
      new Date(draft.expiresAt).getTime() > Date.now());
  }

  function isQuotaExceededError(err) {
    if (!err) return false;
    return err.name === "QuotaExceededError" ||
      err.code === 22 || err.code === 1014 ||
      /quota|storage.*full|存储.*满/i.test(`${err.name || ""} ${err.message || ""}`);
  }

  function stripPhotoFieldsDeep(value) {
    if (Array.isArray(value)) return value.map(stripPhotoFieldsDeep);
    if (!value || typeof value !== "object") return value;
    const out = {};
    for (const [key, child] of Object.entries(value)) {
      if (key === "photoUrl" || key === "photoSource") continue;
      out[key] = stripPhotoFieldsDeep(child);
    }
    return out;
  }

  function writeCollectionJson(storage, key, value) {
    const text = JSON.stringify(value);
    try {
      storage.setItem(key, text);
      return { photoDegraded: false };
    } catch (firstError) {
      if (!isQuotaExceededError(firstError)) throw firstError;
      try {
        storage.setItem(key, JSON.stringify(stripPhotoFieldsDeep(value)));
        return { photoDegraded: true };
      } catch (secondError) {
        const error = new Error("本地存储已满，请删除部分收藏或清单后重试。");
        error.code = "PHOTO_STORAGE_FULL";
        error.cause = secondError;
        throw error;
      }
    }
  }

  function createAutorunNonce() { return uid("run"); }

  function autorunNonceKey(nonce) { return `xwy_autorun_nonce_${nonce}`; }

  function consumeAutorunNonce(storage, nonce, options = {}) {
    if (!isNonEmptyString(nonce) || !/^[A-Za-z0-9_-]{8,128}$/.test(nonce)) {
      return { consumed: false, reason: "invalid" };
    }
    const now = Number.isFinite(options.now) ? options.now : Date.now();
    const ttl = Number.isFinite(options.ttl) ? options.ttl : AUTORUN_NONCE_TTL_MS;
    const key = autorunNonceKey(nonce);
    try {
      const raw = storage.getItem(key);
      if (raw) {
        let consumedAt = NaN;
        try {
          const record = JSON.parse(raw);
          consumedAt = Number(record?.ts || record?.consumedAt);
          if (!Number.isFinite(consumedAt)) consumedAt = new Date(record?.consumedAt).getTime();
        } catch {
          consumedAt = Number(raw);
        }
        if (!Number.isFinite(consumedAt) || now - consumedAt <= ttl) {
          return { consumed: false, reason: "already_consumed" };
        }
      }
      storage.setItem(key, JSON.stringify({ version: 1, ts: now, consumedAt: new Date(now).toISOString() }));
      return { consumed: true, reason: "ready" };
    } catch (error) {
      return { consumed: false, reason: "storage_error", error };
    }
  }

  function pendingPlanStatus(pending, now = Date.now()) {
    if (!pending || typeof pending !== "object" || !isNonEmptyString(pending.draftId)) return null;
    const startedAt = Number(pending.startedAt) || new Date(pending.startedAt).getTime();
    if (!Number.isFinite(startedAt)) return null;
    const ageMs = Math.max(0, now - startedAt);
    const stale = ageMs >= PENDING_STALE_AFTER_MS;
    return {
      version: pending.version || 1,
      draftId: pending.draftId,
      startedAt,
      ageMs,
      stale,
      status: stale ? "stale" : "active",
    };
  }

  function markPendingPlan(storage, payload = {}) {
    if (!isNonEmptyString(payload.draftId)) {
      throw new Error("pending plan requires draftId");
    }
    const record = {
      version: 1,
      draftId: payload.draftId,
      startedAt: Number.isFinite(Number(payload.startedAt)) ? Number(payload.startedAt) : Date.now(),
    };
    storage.setItem(PENDING_PLAN_KEY, JSON.stringify(record));
    return pendingPlanStatus(record);
  }

  function readPendingPlan(storage, now = Date.now()) {
    try {
      const raw = storage.getItem(PENDING_PLAN_KEY);
      if (!raw) return null;
      return pendingPlanStatus(JSON.parse(raw), now);
    } catch {
      return null;
    }
  }

  function clearPendingPlan(storage) {
    storage.removeItem(PENDING_PLAN_KEY);
  }

  class LocalCollection {
    constructor(storage, key, tombstoneKey = null) {
      this.storage = storage || globalThis.localStorage;
      this.key = key;
      this.tombstoneKey = tombstoneKey || `${key.replace(/_v1$/, "")}_tombstones_v1`;
    }
    readRaw() { return this.storage.getItem(this.key); }
    writeRaw(text) { this.storage.setItem(this.key, text); }
    readJson(key) {
      const raw = this.storage.getItem(key);
      if (!raw) return null;
      return JSON.parse(raw);
    }
    writeJson(key, value) { this.storage.setItem(key, JSON.stringify(value)); }
    backupCorrupt(raw) {
      const payload = { corruptedAt: nowIso(), originalText: String(raw || "") };
      // 只有备份成功，调用方才可清除原文。
      this.writeJson(KEYS[this.key === KEYS.favorites ? "favorites" : "basket"] + KEYS.corruptSuffix, payload);
      return payload;
    }
    loadState(emptyState) {
      const raw = this.readRaw();
      if (!raw) return { ...emptyState, tombstones: this.loadTombstones() };
      try {
        const parsed = JSON.parse(raw);
        if (!parsed || typeof parsed !== "object") throw new Error("invalid root");
        parsed.tombstones = this.mergeTombstones(parsed.tombstones, this.loadTombstones());
        return parsed;
      } catch (err) {
        try {
          const backup = this.backupCorrupt(raw);
          this.storage.removeItem(this.key);
          return { ...emptyState, tombstones: this.loadTombstones(), corruptBackup: backup };
        } catch (backupErr) {
          return { ...emptyState, tombstones: this.loadTombstones(), corruptFatal: true, originalText: raw };
        }
      }
    }
    loadTombstones() {
      try {
        const value = this.readJson(this.tombstoneKey);
        return Array.isArray(value) ? value : [];
      } catch { return []; }
    }
    saveTombstones(items) {
      const cutoff = Date.now() - TOMBSTONE_TTL_MS;
      const valid = (items || []).filter((t) => new Date(t.deletedAt || t.updatedAt).getTime() > cutoff);
      this.writeJson(this.tombstoneKey, valid);
      return valid;
    }
    addTombstone(recordType, recordKey, existing = []) {
      const ts = nowIso();
      const tomb = {
        recordType,
        recordKey,
        deletedAt: ts,
        updatedAt: ts,
        clientMutationId: cmid(),
      };
      const all = [...existing.filter((t) => t.recordKey !== recordKey), tomb];
      return this.saveTombstones(all);
    }
  }

  class FavoritesStore extends LocalCollection {
    constructor(storage) {
      super(storage, KEYS.favorites, "xwy_favorites_tombstones_v1");
      this.state = this.loadState({ schemaVersion: 1, items: {} });
      if (Array.isArray(this.state.items)) {
        this.state.items = Object.fromEntries(this.state.items.map((x) => [x.dedupeKey, x]));
      }
      this.state.items = this.state.items || {};
    }
    list() { return Object.values(this.state.items).sort((a, b) => b.updatedAt.localeCompare(a.updatedAt)); }
    has(dedupeKey) { return Boolean(this.state.items[dedupeKey]); }
    upsert(poi) {
      const fav = makeFavorite(poi);
      const old = this.state.items[fav.dedupeKey];
      if (old && old.updatedAt > fav.updatedAt) return old;
      const merged = { ...(old || {}), ...fav, createdAt: old?.createdAt || fav.createdAt };
      Object.assign(merged, pickPhotoFields(old, fav, fav.updatedAt));
      this.state.items[fav.dedupeKey] = merged;
      this.persist();
      return this.state.items[fav.dedupeKey];
    }
    remove(dedupeKey) {
      delete this.state.items[dedupeKey];
      this.state.tombstones = this.addTombstone("favorite", dedupeKey, this.state.tombstones);
      this.persist();
    }
    persist() {
      this.state.tombstones = this.saveTombstones(this.state.tombstones);
      const result = writeCollectionJson(this.storage, this.key, {
        schemaVersion: 1,
        items: this.state.items,
        updatedAt: nowIso(),
      });
      this.photoPersistDegraded = result.photoDegraded;
    }
    mergeRemote(newState) {
      if (!newState) return;
      const remoteItems = Array.isArray(newState.items)
        ? Object.fromEntries(newState.items.map((x) => [x.dedupeKey, x]))
        : (newState.items || {});
      const tombs = this.mergeTombstones(this.state.tombstones, newState.tombstones);
      for (const [key, remote] of Object.entries(remoteItems)) {
        const local = this.state.items[key];
        const tomb = tombs.find((t) => t.recordKey === key);
        if (tomb && (!remote.updatedAt || tomb.updatedAt >= remote.updatedAt)) continue;
        if (!local || remote.updatedAt >= local.updatedAt) {
          const mergedRemote = { ...remote };
          if (local) Object.assign(mergedRemote, pickPhotoFields(local, remote, remote.updatedAt));
          this.state.items[key] = mergedRemote;
        }
      }
      for (const tomb of tombs) {
        const item = this.state.items[tomb.recordKey];
        if (item && tomb.updatedAt >= item.updatedAt) delete this.state.items[tomb.recordKey];
      }
      this.state.tombstones = tombs;
      this.persist();
    }
    mergeTombstones(a, b) {
      const map = new Map();
      [...(a || []), ...(b || [])].forEach((t) => {
        const old = map.get(t.recordKey);
        if (!old || String(t.updatedAt) > String(old.updatedAt)) map.set(t.recordKey, t);
      });
      return this.saveTombstones([...map.values()]);
    }
  }

  class BasketStore extends LocalCollection {
    constructor(storage) {
      super(storage, KEYS.basket, "xwy_basket_tombstones_v1");
      this.state = this.loadState({ schemaVersion: 1, items: [] });
      if (!Array.isArray(this.state.items)) this.state.items = [];
    }
    list(targetCity) {
      const items = [...this.state.items].sort((a, b) => a.createdAt.localeCompare(b.createdAt));
      return targetCity ? items.map((x) => decorateItem(x, targetCity)) : items;
    }
    rawList() { return this.state.items; }
    count() { return this.state.items.length; }
    add(poi, options = {}) {
      const duplicate = findDuplicate(this.state.items, poi);
      if (duplicate) return { item: duplicate, created: false, duplicate: true };
      if (this.state.items.length >= MAX_BASKET_ITEMS) {
        const err = new Error("单日最多 6 个点");
        err.code = "BASKET_FULL";
        throw err;
      }
      const item = makeBasketItem(poi, options);
      this.state.items.push(item);
      this.persist();
      return { item, created: true, duplicate: false };
    }
    update(basketItemId, patch) {
      const idx = this.state.items.findIndex((x) => x.basketItemId === basketItemId);
      if (idx < 0) return null;
      const requestChanged = requestPatchChanged(patch);
      const next = {
        ...this.state.items[idx],
        ...patch,
        updatedAt: nowIso(),
      };
      if (requestChanged) {
        next.capacityRejected = false;
        next.lastCapacityDiagnostic = null;
      }
      this.state.items[idx] = next;
      this.persist();
      return next;
    }
    remove(basketItemId) {
      const item = this.state.items.find((x) => x.basketItemId === basketItemId);
      this.state.items = this.state.items.filter((x) => x.basketItemId !== basketItemId);
      this.state.tombstones = this.addTombstone("basket_item", basketItemId, this.state.tombstones);
      if (item?.dedupeKey) {
        this.state.tombstones = this.addTombstone("basket_dedupe", item.dedupeKey, this.state.tombstones);
      }
      this.persist();
    }
    clear() {
      for (const item of this.state.items) {
        this.state.tombstones = this.addTombstone("basket_item", item.basketItemId, this.state.tombstones);
      }
      this.state.items = [];
      this.persist();
    }
    applyCapacity(error) {
      this.state.items = applyCapacityRejection(this.state.items, error);
      this.persist();
    }
    clearCapacity() {
      const changed = this.state.items.some((x) => x.capacityRejected || x.lastCapacityDiagnostic);
      if (!changed) return;
      this.state.items = clearCapacity(this.state.items);
      this.persist();
    }
    persist() {
      this.state.tombstones = this.saveTombstones(this.state.tombstones);
      const result = writeCollectionJson(this.storage, this.key, {
        schemaVersion: 1,
        items: this.state.items,
        updatedAt: nowIso(),
      });
      this.photoPersistDegraded = result.photoDegraded;
    }
    mergeRemote(remote) {
      if (!remote || !Array.isArray(remote.items)) return;
      const tombs = this.mergeTombstones(this.state.tombstones, remote.tombstones);
      const byId = new Map(this.state.items.map((x) => [x.basketItemId, x]));
      for (const remoteItem of remote.items) {
        const local = byId.get(remoteItem.basketItemId);
        const tomb = tombs.find((t) => t.recordKey === remoteItem.basketItemId || t.recordKey === remoteItem.dedupeKey);
        if (tomb && (!remoteItem.updatedAt || tomb.updatedAt >= remoteItem.updatedAt)) {
          byId.delete(remoteItem.basketItemId);
          continue;
        }
        if (!local || String(remoteItem.updatedAt) >= String(local.updatedAt)) {
          const mergedRemote = { ...remoteItem };
          if (local) Object.assign(mergedRemote, pickPhotoFields(local, remoteItem, remoteItem.updatedAt));
          byId.set(remoteItem.basketItemId, mergedRemote);
        }
      }
      this.state.items = [...byId.values()];
      this.state.tombstones = tombs;
      this.persist();
    }
    mergeTombstones(a, b) {
      const map = new Map();
      [...(a || []), ...(b || [])].forEach((t) => {
        const old = map.get(`${t.recordType}:${t.recordKey}`);
        if (!old || String(t.updatedAt) > String(old.updatedAt)) {
          map.set(`${t.recordType}:${t.recordKey}`, t);
        }
      });
      return this.saveTombstones([...map.values()]);
    }
  }

  class DraftStore {
    constructor(storage) {
      this.storage = storage || globalThis.localStorage;
      this.key = KEYS.draft;
    }
    get() {
      try { return JSON.parse(this.storage.getItem(this.key) || "null"); }
      catch { return null; }
    }
    save(draft) {
      this.storage.setItem(this.key, JSON.stringify(draft));
      return draft;
    }
    begin(params) { return this.save(createDraft(params)); }
    update(params) { return this.save(createDraft(params, this.get())); }
    valid() { return isDraftValid(this.get()); }
  }

  return {
    KEYS, MAX_BASKET_ITEMS, MEAL_PERIODS, DRAFT_TTL_MS,
    PENDING_PLAN_KEY, PENDING_STALE_AFTER_MS, AUTORUN_NONCE_TTL_MS,
    nowIso, uid, cmid, finiteNumber, normalizeCityName, cityScopeCode,
    isoWeekday, isValidHHMM, validHoursInput, buildOpenWindow, defaultStayMin,
    manualFingerprint, identityFromPoi, classificationFromPoi, inferCategory,
    isSafePhotoUrl, photoFieldsFromPoi, pickPhotoFields, writeCollectionJson,
    createAutorunNonce, consumeAutorunNonce,
    markPendingPlan, readPendingPlan, clearPendingPlan, pendingPlanStatus,
    makeFavorite, makeBasketItem, deriveBlockers, deriveWarnings, decorateItem,
    findDuplicate, toSolverPoi, buildPlanRequest, applyCapacityRejection,
    clearCapacity, requestPatchChanged, createDraft, defaultStartDate, isDraftValid,
    FavoritesStore, BasketStore, DraftStore, LocalCollection,
  };
});
