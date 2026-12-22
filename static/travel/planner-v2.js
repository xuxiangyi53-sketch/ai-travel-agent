/* 巷味旅行 /travel v2：分类筛选、收藏墓碑、本次选择、solver Day 结果。 */
(function (root, factory) {
  if (typeof module === "object" && module.exports) module.exports = factory();
  else root.XWYTravelPlanner = factory();
})(typeof self !== "undefined" ? self : this, function () {
  "use strict";

  const FAV_KEY = "xwy_favorites_v2";
  const SEL_KEY = "xwy_trip_selection_v2";
  const DRAFT_KEY = "xwy_travel_draft_v2";
  const OWNER_KEY = "xwy_plan_owner_v2";
  const OLD_FAV_KEYS = ["xwy_favorites_v1", "xwy_explore_favorites_v1"];
  const OLD_BASKET_KEYS = ["xwy_route_basket_v1"];
  const TOMBSTONE_MS = 30 * 24 * 3600 * 1000;

  const DOMAIN_LABEL = { sight: "景点", food: "美食", hotel: "住宿" };
  const DEFAULT_TRIP = {
    originCity: "普洱",
    city: "普洱市",
    adcode: "",
    startName: "普洱学院",
    startLat: 22.777,
    startLng: 100.966,
    startDate: "",
    dayCount: 2,
    walkMaxM: 3000,
    walkBudgetM: 6000,
    taxiAllowed: true,
    travelers: 2,
    budgetLevel: "comfortable",
    withChildren: false,
    withElderly: false,
    dietPreference: "any",
    mobilityPreference: "normal",
  };

  function nowIso() { return new Date().toISOString(); }
  function esc(value) {
    return String(value == null ? "" : value)
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
  }
  function num(value, fallback = null) {
    if (value === null || value === undefined || value === "") return fallback;
    const n = Number(value);
    return Number.isFinite(n) ? n : fallback;
  }
  function hashText(text) {
    let h = 0x811c9dc5;
    const s = String(text || "");
    for (let i = 0; i < s.length; i++) {
      h ^= s.charCodeAt(i);
      h = Math.imul(h, 16777619);
    }
    return (h >>> 0).toString(16).padStart(8, "0");
  }
  function fallbackPoiKey(item, domain) {
    const lat = num(item.lat), lng = num(item.lng);
    const coord = lat !== null && lng !== null ? `${lat.toFixed(5)},${lng.toFixed(5)}` : "";
    return `${domain}:fp:${hashText(`${item.name || ""}|${coord}|${item.address || ""}`)}`;
  }
  function ensurePoiKey(item, domain) {
    const d = item.domain || domain || "sight";
    if (item.poiKey) return String(item.poiKey);
    if (item.sourceId) return `${d}:${item.sourceId}`;
    const providerId = item.amapId || item.hotelId || item.meituanId || item.id || item.poiId;
    if (providerId) return `${d}:${d === "hotel" ? "rollinggo" : "amap"}:${providerId}`;
    return fallbackPoiKey(item, d);
  }
  function normalizeItem(raw, domain) {
    if (!raw || typeof raw !== "object") return null;
    const item = { ...raw };
    item.domain = item.domain || domain;
    item.poiKey = ensurePoiKey(item, item.domain);
    if (!item.sourceId) item.sourceId = item.poiKey.split(":").slice(1).join(":");
    if (!item.taxonomy || typeof item.taxonomy !== "object") {
      item.taxonomy = {
        domain: item.domain, primaryCode: null, secondaryCode: null,
        facets: {}, featureTags: [], status: "unknown", taxonomyVersion: "travel-taxonomy-v1",
      };
    }
    if (!item.image) {
      for (const key of ["cover", "coverUrl", "imageUrl", "photoUrl", "photo_url", "thumbnail", "thumb"]) {
        if (typeof item[key] === "string" && item[key]) { item.image = item[key]; break; }
      }
    }
    if (!item.image && Array.isArray(item.images) && item.images[0]) {
      item.image = typeof item.images[0] === "string" ? item.images[0] : (item.images[0].url || item.images[0].imageUrl);
    }
    if (!item.image && Array.isArray(item.photos) && item.photos[0]) {
      item.image = typeof item.photos[0] === "string" ? item.photos[0] : (item.photos[0].url || item.photos[0].imageUrl);
    }
    const lat = num(item.lat), lng = num(item.lng);
    if (lat !== null && lng !== null) item.location = `${lng},${lat}`;
    return item;
  }

  function readJSON(storage, key, fallback) {
    try {
      const raw = storage.getItem(key);
      if (!raw) return fallback;
      return JSON.parse(raw);
    } catch (err) {
      try { storage.setItem(`${key}__corrupt_${Date.now()}`, storage.getItem(key) || ""); } catch {}
      return fallback;
    }
  }
  function writeJSON(storage, key, value) {
    try { storage.setItem(key, JSON.stringify(value)); return true; }
    catch { return false; }
  }

  function createFavoritesStore(storage) {
    let data = readJSON(storage, FAV_KEY, { version: 2, records: {} });
    if (!data || typeof data !== "object" || !data.records) data = { version: 2, records: {} };

    function persist() { writeJSON(storage, FAV_KEY, data); }
    function activeList() {
      return Object.values(data.records)
        .filter(r => r && r.poiKey && !r.deletedAt)
        .sort((a, b) => String(b.favoriteAt || "").localeCompare(String(a.favoriteAt || "")));
    }
    function has(key) {
      const r = data.records[key];
      return Boolean(r && !r.deletedAt);
    }
    function upsert(item) {
      const poiKey = item.poiKey || ensurePoiKey(item, item.domain);
      const old = data.records[poiKey] || {};
      const ts = nowIso();
      data.records[poiKey] = {
        poiKey,
        domain: item.domain || old.domain || "sight",
        name: item.name || old.name || "未命名地点",
        snapshot: item,
        favoriteAt: old.favoriteAt || ts,
        updatedAt: ts,
        deletedAt: null,
      };
      persist();
      return data.records[poiKey];
    }
    function remove(key) {
      const old = data.records[key] || { poiKey: key };
      const ts = nowIso();
      data.records[key] = {
        ...old,
        updatedAt: ts,
        deletedAt: ts,
        favoriteAt: old.favoriteAt || ts,
        snapshot: old.snapshot || null,
      };
      persist();
    }
    function mergeRecord(incoming) {
      if (!incoming || !incoming.poiKey) return;
      const old = data.records[incoming.poiKey];
      if (!old) { data.records[incoming.poiKey] = incoming; return; }
      const oldDeleted = old.deletedAt ? Date.parse(old.deletedAt) : 0;
      const newDeleted = incoming.deletedAt ? Date.parse(incoming.deletedAt) : 0;
      const oldUpdated = Date.parse(old.updatedAt || old.favoriteAt || 0) || 0;
      const newUpdated = Date.parse(incoming.updatedAt || incoming.favoriteAt || 0) || 0;
      const oldAliveTime = Math.max(oldUpdated, oldDeleted);
      const newAliveTime = Math.max(newUpdated, newDeleted);
      if (newDeleted && newDeleted >= oldAliveTime) data.records[incoming.poiKey] = incoming;
      else if (oldDeleted && oldDeleted >= newAliveTime) return;
      else if (newUpdated >= oldUpdated) data.records[incoming.poiKey] = incoming;
    }
    function mergeRemote(raw) {
      const remote = typeof raw === "string" ? JSON.parse(raw) : raw;
      const records = remote?.records || (Array.isArray(remote) ? remote : []);
      const list = Array.isArray(records) ? records : Object.values(records);
      list.forEach(mergeRecord);
      gc(); persist();
    }
    function gc() {
      const cutoff = Date.now() - TOMBSTONE_MS;
      for (const [key, r] of Object.entries(data.records)) {
        if (r.deletedAt && Date.parse(r.deletedAt) < cutoff) delete data.records[key];
      }
    }
    gc();
    return { list: activeList, has, upsert, remove, mergeRemote, _raw: () => data };
  }

  function createSelectionStore(storage) {
    let data = readJSON(storage, SEL_KEY, { version: 2, items: {}, trip: {} });
    if (!data || typeof data !== "object" || !data.items) data = { version: 2, items: {}, trip: {} };
    data.trip = { ...DEFAULT_TRIP, ...(data.trip || {}) };
    function persist() { writeJSON(storage, SEL_KEY, data); }
    return {
      list() { return Object.values(data.items).filter(x => x && x.poiKey); },
      has(key) { return Boolean(data.items[key]); },
      get(key) { return data.items[key] || null; },
      add(item, patch = {}) {
        const poiKey = item.poiKey || ensurePoiKey(item, item.domain);
        const old = data.items[poiKey] || {};
        data.items[poiKey] = {
          poiKey,
          domain: item.domain || old.domain || "sight",
          name: item.name || old.name || "",
          selectedAt: old.selectedAt || nowIso(),
          mustGo: old.mustGo || false,
          stayMin: num(old.stayMin, null) || num(item.stayMin, null) || (item.domain === "food" ? 90 : item.domain === "hotel" ? 0 : 120),
          mealPreference: "auto",
          mealSlot: null,
          mealNote: old.mealNote || "",
          dayIndex: null,
          ...patch,
        };
        persist();
        return data.items[poiKey];
      },
      update(key, patch) {
        if (!data.items[key]) return;
        data.items[key] = { ...data.items[key], ...patch };
        persist();
      },
      remove(key) { delete data.items[key]; persist(); },
      clear() { data.items = {}; persist(); },
      trip() { return { ...data.trip }; },
      updateTrip(patch) { data.trip = { ...data.trip, ...patch }; persist(); return data.trip; },
      _raw: () => data,
    };
  }

  function migrateLegacy(storage, favorites, selection) {
    const migrated = readJSON(storage, "xwy_v2_migration_done", {});
    if (migrated.favorites && migrated.selection) return;
    let favCount = 0, basketCount = 0;
    for (const key of OLD_FAV_KEYS) {
      const old = readJSON(storage, key, null);
      const items = Array.isArray(old) ? old : (old?.items || old?.favorites || []);
      for (const raw of items) {
        const item = normalizeItem(raw, raw.category === "food" ? "food" : raw.domain || "sight");
        if (item && !favorites.has(item.poiKey)) { favorites.upsert(item); favCount++; }
      }
    }
    for (const key of OLD_BASKET_KEYS) {
      const old = readJSON(storage, key, null);
      const items = Array.isArray(old) ? old : (old?.items || old?.basket || []);
      for (const raw of items) {
        const item = normalizeItem(raw, raw.category === "food" ? "food" : raw.domain || "sight");
        if (item && !selection.has(item.poiKey)) { selection.add(item); basketCount++; }
      }
    }
    writeJSON(storage, "xwy_v2_migration_done", { ...migrated, favorites: true, selection: true, at: nowIso(), favCount, basketCount });
  }

  function taxonomyLabels(item, catalog) {
    const tax = item.taxonomy || {};
    const domain = item.domain || "sight";
    const conf = catalog?.domains?.[domain];
    let primary = item.primaryCategoryName;
    let secondary = item.secondaryCategoryName;
    if ((!primary || !secondary) && conf) {
      for (const p of conf.primary || []) {
        if (p.code === tax.primaryCode) {
          primary = primary || p.label;
          for (const s of p.secondary || []) if (s.code === tax.secondaryCode) secondary = secondary || s.label;
        }
      }
    }
    return [primary, secondary].filter(Boolean);
  }

  function optionLabel(catalog, domain, groupKey, code) {
    const group = catalog?.domains?.[domain]?.filters?.find(g => g.key === groupKey);
    const opt = group?.options?.find(o => o.code === code || o.label === code);
    return opt?.label || code;
  }

  function matchFacetValue(item, groupKey, value, catalog) {
    const tax = item.taxonomy || {};
    if (groupKey === "feature") {
      const tags = tax.featureTags || [];
      return tags.some(t => t === value || optionLabel(catalog, item.domain, "feature", t) === value);
    }
    const actual = tax.facets?.[groupKey];
    const allowed = Array.isArray(actual) ? actual : [actual];
    return allowed.includes(value);
  }

  function matchFilters(item, query, catalog, ignoreGroup = null) {
    const tax = item.taxonomy || {};
    const q = query || {};
    const primaries = q.primary || [];
    const secondaries = q.secondary || [];
    if (primaries.length && !primaries.includes(tax.primaryCode)) return false;
    if (secondaries.length && !secondaries.includes(tax.secondaryCode)) return false;

    const selected = q.filters || {};
    let hasFacetFilter = false;
    for (const [groupKey, values] of Object.entries(selected)) {
      if (groupKey === ignoreGroup) continue;
      const vals = (Array.isArray(values) ? values : [values]).filter(v => v !== null && v !== undefined && v !== "");
      if (!vals.length) continue;
      hasFacetFilter = true;
      if (!vals.some(v => matchFacetValue(item, groupKey, v, catalog))) return false;
    }
    if (!primaries.length && !secondaries.length) return true;
    // 选了具体大类/二级后，未分类卡片不进入结果；只选标签时允许命中可靠推断标签的卡片。
    return Boolean(tax.primaryCode);
  }

  function extractDomains(cards) {
    const out = { sight: [], food: [], hotel: [] };
    if (!cards) return out;
    const consume = (domain, block) => {
      const items = Array.isArray(block) ? block : block?.items;
      if (!Array.isArray(items)) return;
      items.forEach(raw => {
        const item = normalizeItem(raw, domain);
        if (item) out[domain].push(item);
      });
    };
    if (Array.isArray(cards.cards)) {
      for (const b of cards.cards) {
        const type = String(b.type || b.domain || "");
        if (/sight|景点|attraction/i.test(type)) consume("sight", b);
        if (/food|美食|restaurant/i.test(type)) consume("food", b);
        if (/hotel|住宿/i.test(type)) consume("hotel", b);
      }
    }
    consume("sight", cards.sights);
    consume("food", cards.foods);
    consume("hotel", cards.hotels);
    return out;
  }

  function hhmm(sec) {
    const n = num(sec);
    if (n === null) return "";
    const h = Math.floor(n / 3600), m = Math.round((n % 3600) / 60);
    return `${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}`;
  }

  function compactHoursText(text) {
    const raw = String(text || "").trim();
    const range = raw.match(/\d{1,2}:\d{2}(?::\d{2})?\s*[-–—~至到]\s*\d{1,2}:\d{2}(?::\d{2})?/);
    const compact = (range ? range[0] : raw).replace(/\s*[-–—~至到]\s*/, "–").replace(/\s+/g, "");
    return compact.length > 18 ? `${compact.slice(0, 18)}…` : compact;
  }

  function planItemTime(it) {
    // 只有 solver 基于营业时间/路段推算出的时间才展示；
    // 原始到达估算在营业时间未知时不能伪装成确定行程。参考时间需在卡片上再次标注。
    const leave = num(it.leaveAtSec);
    const effectiveArrive = num(it.effectiveArriveSec);
    const reference = it.hoursReferenceOnly === true;
    if (leave !== null) return { label: reference ? "参考出发" : "出发", text: hhmm(leave) };
    if (effectiveArrive !== null) return { label: reference ? "参考到达" : "到达", text: hhmm(effectiveArrive) };
    return null;
  }

  function transportKind(mode, number) {
    const no = String(number || "").toUpperCase();
    if (mode === "飞机") {
      if (/^[A-Z0-9]{2}\d/.test(no)) return "直飞";
      return "航班";
    }
    if (/^G/.test(no)) return "高铁";
    if (/^D/.test(no)) return "动车";
    if (/^C/.test(no)) return "城际";
    if (/^Z/.test(no)) return "直达";
    if (/^[TK]/.test(no)) return "普快";
    return "火车";
  }

  function transportPriceText(value) {
    const price = num(value);
    if (price === null) return "";
    return Number.isInteger(price) ? String(price) : price.toFixed(1);
  }

  function buildTransportTracks(railGroups = [], flightGroups = []) {
    const buckets = new Map();
    const rank = direction => String(direction || "").includes("返") ? 1 : 0;
    const ensure = (direction, mode, query) => {
      const key = `${rank(direction)}|${mode}`;
      if (!buckets.has(key)) {
        buckets.set(key, {
          key,
          direction: query?.label || direction,
          mode,
          origin: query?.origin || "",
          destination: query?.destination || "",
          date: query?.date || "",
          items: [],
        });
      }
      return buckets.get(key);
    };

    railGroups.forEach(group => {
      if (group.error || !group.data) return;
      const q = group.query || {};
      const bucket = ensure(q.label, "火车", q);
      (group.data.trains || []).slice(0, 40).forEach(t => {
        bucket.items.push({
          no: t.trainNo || "—",
          kind: transportKind("火车", t.trainNo),
          departTime: t.departTime || "--:--",
          arriveTime: t.arriveTime || "--:--",
          departStation: t.fromStation || "",
          arriveStation: t.toStation || "",
          duration: t.duration || "—",
          chips: (t.seats || []).slice(0, 6).map(s => {
            const count = /^\d+$/.test(String(s.count || "")) ? `${s.count} 张` : (s.count || "");
            const seatPrice = transportPriceText(s.price);
            return {
              label: s.type || "席别",
              value: [seatPrice ? `¥${seatPrice}` : "", count].filter(Boolean).join(" · "),
            };
          }),
          price: Number.isFinite(Number(t.price)) ? Number(t.price) : null,
          priceText: Number.isFinite(Number(t.price)) ? "" : "票价待确认",
          source: "12306",
          bookingUrl: "https://kyfw.12306.cn/otn/leftTicket/init",
          note: t.canBuy === false ? "当前暂不可购" : "",
        });
      });
    });

    flightGroups.forEach(group => {
      if (group.error || !group.data) return;
      const q = group.query || {};
      const bucket = ensure(q.label, "飞机", q);
      (group.data.flights || []).slice(0, 30).forEach(f => {
        bucket.items.push({
          no: f.flightNo || "—",
          kind: transportKind("飞机", f.flightNo),
          departTime: f.departTime || "--:--",
          arriveTime: f.arriveTime || "--:--",
          departStation: f.fromStation || "",
          arriveStation: f.toStation || "",
          duration: f.duration || "—",
          chips: [
            f.airline ? { label: f.airline, value: "" } : null,
            f.aircraft ? { label: f.aircraft, value: "" } : null,
          ].filter(Boolean),
          price: Number.isFinite(Number(f.price)) ? Number(f.price) : null,
          priceText: f.price ? "" : "价格待查",
          source: group.data.source || "同程旅行",
          bookingUrl: group.data.bookingUrl || "",
          note: group.data.note || "",
        });
      });
    });

    const timeMinutes = value => {
      const match = String(value || "").match(/(\d{1,2}):(\d{2})/);
      return match ? Number(match[1]) * 60 + Number(match[2]) : Number.MAX_SAFE_INTEGER;
    };

    Array.from(buckets.values()).forEach(bucket => {
      if (bucket.mode === "飞机") {
        bucket.items.sort((a, b) => {
          const priceA = Number.isFinite(a.price) ? a.price : Number.MAX_SAFE_INTEGER;
          const priceB = Number.isFinite(b.price) ? b.price : Number.MAX_SAFE_INTEGER;
          return priceA - priceB || timeMinutes(a.departTime) - timeMinutes(b.departTime);
        });
      } else {
        bucket.items.sort((a, b) => timeMinutes(a.departTime) - timeMinutes(b.departTime));
      }
    });

    return Array.from(buckets.values())
      .filter(bucket => bucket.items.length)
      .sort((a, b) => {
        const modeRank = mode => mode === "火车" ? 0 : 1;
        return rank(a.direction) - rank(b.direction) || modeRank(a.mode) - modeRank(b.mode);
      });
  }

  function recommendScore(item) {
    if (!item || typeof item !== "object") return null;
    let value = num(
      item.scoreInfo?.total
      ?? item.recommendScore
      ?? item.recommendationScore
      ?? item.recommend_score,
    );
    if (value === null) return null;
    // 兼容旧 5 分制推荐分；高德 rating 不直接参与 70 分推荐阈值。
    if (value > 0 && value <= 5) value *= 20;
    return value;
  }

  function poiFacts(item = {}, remote = {}) {
    const domain = item.domain || "sight";
    const feeType = item.feeInfo?.type
      || item.taxonomy?.facets?.fee
      || "unknown";
    const reservationStatus = item.reservationInfo?.status
      || (item.taxonomy?.featureTags?.includes("reservation_required") ? "required" : "unknown");
    const structuredHours = item.hoursInfo && typeof item.hoursInfo === "object" ? item.hoursInfo : {};
    const openTime = String(
      remote.openTime || item.openTime || structuredHours.text || structuredHours.displayText || ""
    ).trim();
    const allDay = structuredHours.status === "all_day"
      || /24\s*小时|全天开放|全天候|全天营业/i.test(openTime);
    const hoursReferenceOnly = structuredHours.referenceOnly === true && !allDay;
    const lateMatch = openTime.match(/((?:最晚|最迟|停止|截止)[^，,；;。)]{0,30}(?:入园|入场|进入|检票|接待)?)/);
    const feeLabel = {
      free: "免费",
      paid: "收费",
      unknown: "费用待确认",
    }[feeType] || "费用待确认";
    const reservationLabel = {
      required: "需预约",
      available: "可预约",
      none: "无需预约",
      unknown: "预约政策待确认",
    }[reservationStatus] || "预约政策待确认";
    return {
      domain,
      feeType,
      feeLabel,
      feeNote: item.feeInfo?.note || item.ticketNote || "",
      reservationStatus,
      reservationLabel,
      reservationNote: item.reservationInfo?.note || "",
      openTime,
      hoursStatus: allDay
        ? "all_day"
        : (structuredHours.status === "scheduled" && openTime)
          ? "scheduled"
          : (!openTime ? "unknown" : "scheduled"),
      hoursReferenceOnly,
      lateEntry: lateMatch?.[1] || structuredHours.lateEntry || "",
      bookingHints: Array.isArray(remote.bookingHints) ? remote.bookingHints.slice(0, 8) : [],
      ticketSourceUrl: item.ticketSourceUrl || item.feeInfo?.sourceUrl || "",
      reservationSourceUrl: item.reservationSourceUrl || item.reservationInfo?.sourceUrl || "",
    };
  }

  function bookingLinks(item = {}, city = "") {
    const name = String(item.name || "").trim();
    if (!name) return [];
    const place = [city, name].filter(Boolean).join(" ");
    const query = encodeURIComponent(`${place} 门票 预约 开放时间 官方`);
    const ticketQuery = encodeURIComponent(`${place} 门票`);
    const amapId = item.amapId
      || (String(item.poiKey || "").includes(":amap:") ? String(item.poiKey).split(":amap:")[1] : "");
    const links = [
      { key: "web", label: "官方/网页核验", url: `https://www.baidu.com/s?wd=${query}` },
      { key: "amap", label: "高德地点页", url: amapId ? `https://www.amap.com/place/${encodeURIComponent(amapId)}` : `https://www.amap.com/search?query=${encodeURIComponent(place)}` },
      { key: "ctrip", label: "携程门票", url: `https://you.ctrip.com/searchsite/?query=${ticketQuery}` },
      { key: "meituan", label: "美团票务", url: `https://www.meituan.com/s/${encodeURIComponent(place)}/` },
    ];
    return links.filter(link => /^https:\/\//.test(link.url));
  }

  function visibleCatalogItems(items, options = {}) {
    const minScore = Number.isFinite(Number(options.minScore)) ? Number(options.minScore) : 70;
    const limit = Number.isFinite(Number(options.limit)) ? Number(options.limit) : 100;
    return (Array.isArray(items) ? items : []).filter(item => {
      const score = recommendScore(item);
      return score === null || score >= minScore;
    }).slice(0, limit);
  }

  function splitDetailList(value) {
    if (Array.isArray(value)) {
      return value.map(v => typeof v === "object" ? (v.name || v.label || "") : v).map(v => String(v).trim()).filter(Boolean);
    }
    return String(value || "").split(/[,，、;；\n]/).map(v => v.trim()).filter(Boolean);
  }

  function buildPoiGuide(item = {}, remote = {}) {
    const domain = item.domain || "sight";
    const primary = item.primaryCategoryName || "";
    const secondary = item.secondaryCategoryName || "";
    const category = [primary, secondary].filter(Boolean).join(" · ");
    const localTags = splitDetailList(item.tags);
    const remoteTags = splitDetailList(remote.tags);
    const typeTags = splitDetailList(remote.keyTag || remote.type);
    const tags = [...new Set([...remoteTags, ...localTags, ...typeTags])].slice(0, 24);
    const projects = Array.isArray(remote.children) ? remote.children : [];
    const events = Array.isArray(remote.events) ? remote.events : [];

    const playMap = {
      nature: "适合安排散步观景、亲近山水植被和拍照；步道、观景台与开放情况以现场公告为准。",
      history: "适合看历史建筑、寺庙古迹、街区肌理或博物馆展陈；若有讲解、特展或预约要求，建议提前确认。",
      theme_park: "适合按游乐项目、动物场馆或亲子场馆安排；项目开放、身高限制、排队和预约以现场为准。",
      city_leisure: "适合城市漫步、地标打卡、公园绿道休闲和夜景拍照，也可顺路衔接周边餐饮。",
      rural_pastoral: "适合田园观光、采摘、花海和村寨漫步；采摘季节、花期和营业时间建议提前确认。",
      ice_snow_wellness: "适合滑雪、温泉、避暑或康养放松；装备、票务、场次和开放时间建议提前确认。",
      night_tour_show: "适合夜市、灯光秀或实景演出；演出场次、票价、天气影响和预约要求建议提前确认。",
    };
    const foodTip = "可优先参考下方真实返回的菜品/门店标签；口味、辣度、排队和售罄情况以门店实际供应为准。";
    const fallbackSight = "可结合分类标签、营业时间和地址安排漫步、观景或打卡；数据源未返回的内部项目与票价不做臆测。";
    const summary = domain === "food"
      ? foodTip
      : (playMap[item.taxonomy?.primaryCode] || fallbackSight);

    return { category, tags, projects, events, summary };
  }

  function compareByScoreThenName(a, b) {
    const sa = recommendScore(a);
    const sb = recommendScore(b);
    if (sa === null && sb !== null) return 1;
    if (sa !== null && sb === null) return -1;
    if (sa !== null && sb !== null && sb !== sa) return sb - sa;
    return String(a?.name || "").localeCompare(String(b?.name || ""), "zh-Hans-CN");
  }

  function rankCatalogItems(items, options = {}) {
    return visibleCatalogItems(items, options).sort(compareByScoreThenName);
  }

  function rankSavedItems(items) {
    return (Array.isArray(items) ? items : []).slice().sort(compareByScoreThenName);
  }

  const DEFAULT_PROFILE = {
    travelers: 2,
    budgetLevel: "comfortable",
    withChildren: false,
    withElderly: false,
    dietPreference: "any",
    mobility: "normal",
  };

  function normalizeProfile(input = {}) {
    const bool = value => value === true || value === "true" || value === "on" || value === 1;
    return {
      travelers: Math.max(1, Math.round(num(input.travelers, DEFAULT_PROFILE.travelers) || DEFAULT_PROFILE.travelers)),
      budgetLevel: ["economy", "comfortable", "premium"].includes(input.budgetLevel) ? input.budgetLevel : DEFAULT_PROFILE.budgetLevel,
      withChildren: bool(input.withChildren),
      withElderly: bool(input.withElderly),
      dietPreference: ["any", "mild", "spicy", "vegetarian"].includes(input.dietPreference) ? input.dietPreference : "any",
      mobility: ["relaxed", "normal", "active"].includes(input.mobility || input.mobilityPreference)
        ? (input.mobility || input.mobilityPreference)
        : "normal",
    };
  }

  function profileText(item = {}) {
    const taxonomy = item.taxonomy || {};
    const values = [
      item.name, item.domain, item.category, item.categories, item.tags, item.featureTags,
      item.cuisine, item.description, item.address,
      taxonomy.primaryCode, taxonomy.secondaryCode, taxonomy.primaryName, taxonomy.secondaryName,
      taxonomy.facets ? Object.values(taxonomy.facets) : [],
    ];
    return values.flat(Infinity).filter(Boolean).join(" ").toLowerCase();
  }

  function profileFit(item, profileInput = {}) {
    const profile = normalizeProfile(profileInput);
    const text = profileText(item);
    const reasons = [];
    let bonus = 0;
    const matches = patterns => patterns.some(re => re.test(text));

    if (profile.withChildren && matches([/亲子|儿童|小孩|乐园|动物|水族|科普|游乐|公园|室内/])) {
      bonus += 6;
      reasons.push("适合亲子");
    }
    if (profile.withElderly && matches([/公园|博物馆|展览|老街|古镇|观景|休闲|散步|寺庙|湖/])) {
      bonus += 4;
      reasons.push("节奏较平缓");
    }
    if (profile.dietPreference === "mild" && matches([/清淡|粤|茶餐厅|粥|粉|家常菜|素食|菌|汤/])) {
      bonus += 5;
      reasons.push("口味较清淡");
    }
    if (profile.dietPreference === "spicy" && matches([/辣|火锅|串串|川菜|渝菜|黔菜|烧烤/])) {
      bonus += 5;
      reasons.push("偏香辣");
    }
    if (profile.dietPreference === "vegetarian" && matches([/素食|素菜|菌菇|沙拉|轻食/])) {
      bonus += 8;
      reasons.push("有素食相关标签");
    }

    const price = num(item.cost ?? item.avgPrice ?? item.price ?? item.ticketPrice);
    if (profile.budgetLevel === "economy" && price !== null) {
      if (price <= 50) { bonus += 3; reasons.push("花费较低"); }
      else if (price >= 180) bonus -= 4;
    }
    if (profile.mobility === "relaxed" && matches([/爬山|登山|徒步|步道|索道|峡谷/])) {
      bonus -= 3;
      reasons.push("步行强度可能较高");
    }
    return { bonus: Math.round(bonus * 10) / 10, reasons: [...new Set(reasons)].slice(0, 2) };
  }

  function recommendFillers(options = {}) {
    const candidates = Array.isArray(options.candidates) ? options.candidates : [];
    const exclude = options.excludeIds instanceof Set ? options.excludeIds : new Set(options.excludeIds || []);
    const profile = normalizeProfile(options.profile || {});
    const anchor = Array.isArray(options.anchor) ? options.anchor : null;
    const preferredDomain = options.domain || null;
    const limit = Math.max(1, num(options.limit, 4) || 4);

    return candidates
      .filter(item => item && item.poiKey && !exclude.has(item.poiKey) && item.domain !== "hotel")
      .map(item => {
        const base = recommendScore(item);
        const score = base === null ? 70 : base;
        const fit = profileFit(item, profile);
        const coord = itemCoord(item);
        const distanceM = anchor && coord ? haversineM(anchor, coord) : null;
        const distancePenalty = distanceM === null ? 0 : Math.min(10, distanceM / 1000 * 0.8);
        const domainBonus = preferredDomain && item.domain === preferredDomain ? 2 : 0;
        return {
          item,
          score: Math.round((score + fit.bonus + domainBonus - distancePenalty) * 10) / 10,
          distanceM,
          reasons: fit.reasons,
        };
      })
      .filter(x => x.score >= 60)
      .sort((a, b) => {
        if (b.score !== a.score) return b.score - a.score;
        if (a.distanceM !== null && b.distanceM !== null && a.distanceM !== b.distanceM) return a.distanceM - b.distanceM;
        return String(a.item.name || "").localeCompare(String(b.item.name || ""), "zh-Hans-CN");
      })
      .slice(0, limit);
  }

  function isLunchDinnerCandidate(item = {}) {
    const text = profileText(item);
    const substantialMeal = /火锅|烧烤|烤肉|烤串|串串|川菜|渝菜|中餐|饭店|酒楼|餐厅|米饭|炒饭|盖饭|面食|米粉|米线|面条|家常菜|炒菜|烤鱼|牛蛙|干锅|西餐|牛排|披萨/.test(text);
    const breakfastOnly = /早餐|早点|豆浆|油条|包子|生煎|锅贴|粥/.test(text) && !substantialMeal;
    const snackOnly = /咖啡|奶茶|果茶|饮品|饮料|甜品|蛋糕|面包|烘焙|冰淇淋/.test(text) && !substantialMeal;
    return !breakfastOnly && !snackOnly;
  }

  function autoFillPlan(options = {}) {
    const selected = Array.isArray(options.selected) ? options.selected : [];
    const candidates = Array.isArray(options.candidates) ? options.candidates : [];
    const dayCount = Math.max(1, Math.min(3, Math.floor(num(options.dayCount, 1) || 1)));
    const profile = normalizeProfile(options.profile || {});
    const dismissed = options.dismissedIds instanceof Set ? options.dismissedIds : new Set(options.dismissedIds || []);
    const anchor = Array.isArray(options.anchor) ? options.anchor : null;

    const activities = selected.filter(item => {
      const domain = item.domain || item.kind;
      return domain !== "hotel" && item.kind !== "hotel";
    });
    const foodCount = activities.filter(item =>
      (item.domain || item.kind) === "food" && isLunchDinnerCandidate(item)
    ).length;
    const sightCount = activities.filter(item => (item.domain || item.kind) === "sight").length;
    const targetFood = dayCount * 2;
    const targetSights = dayCount * 2;
    const excluded = new Set([
      ...activities.map(item => item.poiKey || item.poiId).filter(Boolean),
      ...dismissed,
    ]);
    const additions = [];

    function fill(domain, count, reason) {
      if (count <= 0) return;
      let pool = domain
        ? candidates.filter(item => (item.domain || item.kind) === domain)
        : candidates;
      if (domain === "food") {
        const mealPool = pool.filter(isLunchDinnerCandidate);
        if (mealPool.length) pool = [...mealPool, ...pool.filter(item => !isLunchDinnerCandidate(item))];
      }
      const recs = recommendFillers({
        candidates: pool,
        excludeIds: excluded,
        anchor,
        domain,
        profile,
        limit: count,
      });
      recs.forEach(rec => {
        excluded.add(rec.item.poiKey);
        additions.push({ ...rec, autoReason: reason });
      });
    }

    fill("food", Math.max(0, targetFood - foodCount), "补足午餐/晚餐");
    fill("sight", Math.max(0, targetSights - sightCount), "补足每日景点（2–3 个）");
    return additions;
  }

  function itemCoord(item = {}) {
    const lat = num(item.lat ?? item.latitude);
    const lng = num(item.lng ?? item.longitude);
    if (lat !== null && lng !== null && Math.abs(lat) <= 90 && Math.abs(lng) <= 180) return [lng, lat];
    const loc = item.location || item.coordinate;
    if (Array.isArray(loc) && loc.length >= 2) {
      const a = num(loc[0]);
      const b = num(loc[1]);
      if (a !== null && b !== null) return Math.abs(a) <= 90 && Math.abs(b) <= 180 ? [b, a] : [a, b];
    }
    if (loc && typeof loc === "object") {
      const la = num(loc.lat), ln = num(loc.lng);
      if (la !== null && ln !== null) return [ln, la];
    }
    if (typeof loc === "string" && loc.includes(",")) {
      const [a, b] = loc.split(",").map(Number);
      if (Number.isFinite(a) && Number.isFinite(b)) return Math.abs(a) <= 90 && Math.abs(b) <= 180 ? [b, a] : [a, b];
    }
    return null;
  }

  function mealCoverage(day = {}) {
    const items = (day.items || []).filter(it => it.kind !== "hotel");
    const food = items.filter(it => it.kind === "food");
    if (!food.length) return { hasFood: false, timesKnown: false, lunch: false, dinner: false };
    const minutes = value => {
      const sec = num(value);
      return sec === null ? null : Math.floor(sec / 60);
    };
    const intervals = food.map(it => {
      const arrive = minutes(it.effectiveArriveSec ?? it.arriveAtSec);
      const leave = minutes(it.leaveAtSec);
      if (arrive === null && leave === null) return null;
      return { start: arrive ?? leave, end: leave ?? (arrive + 90) };
    }).filter(Boolean);
    if (!intervals.length) return { hasFood: true, timesKnown: false, lunch: false, dinner: false };
    const overlaps = (start, end, from, to) => start <= to && end >= from;
    return {
      hasFood: true,
      timesKnown: true,
      lunch: intervals.some(x => overlaps(x.start, x.end, 11 * 60, 14 * 60)),
      dinner: intervals.some(x => overlaps(x.start, x.end, 17 * 60, 20 * 60 + 30)),
    };
  }

  function dayGapHint(day = {}, options = {}) {
    const items = (day.items || []).filter(it => it.kind !== "hotel");
    const minItems = Math.max(1, num(options.minItems, 3) || 3);
    if (!items.length) {
      return { code: "empty", domain: null, title: "这一天还没有安排", reason: "可从下方按当前偏好补入地点，再重新求解。" };
    }
    const meal = mealCoverage(day);
    if (!meal.hasFood) {
      return { code: "no_food", domain: "food", title: "可补一个用餐点", reason: "当前日期没有餐厅或小吃安排。" };
    }
    if (meal.timesKnown && !meal.lunch) {
      return { code: "missing_lunch", domain: "food", title: "午餐时段可能为空", reason: "可补一家靠近上午或下午行程的餐厅。" };
    }
    if (meal.timesKnown && !meal.dinner) {
      return { code: "missing_dinner", domain: "food", title: "晚餐时段可能为空", reason: "可补一家晚餐或小吃点。" };
    }
    if (items.length < minItems) {
      return { code: "sparse", domain: null, title: "行程较宽松", reason: `当前只有 ${items.length} 个活动点，可按距离和偏好补位。` };
    }
    return null;
  }

  function findMissingPlanPois(request = {}, plan = {}) {
    const requested = (request.items || []).filter(i => {
      const domain = i.domain || i.kind;
      return domain !== "hotel" && i.kind !== "hotel";
    });
    const scheduled = new Set();
    (plan.days || []).forEach(day => (day.items || []).forEach(it => {
      if (it.poiId) scheduled.add(it.poiId);
    }));
    const missing = requested.filter(i => !scheduled.has(i.poiId || i.poiKey));
    return {
      all: missing,
      must: missing.filter(i => i.mustGo || i.selection?.mustGo || request.selections?.[i.poiKey || i.poiId]?.mustGo),
      optional: missing.filter(i => !(i.mustGo || i.selection?.mustGo || request.selections?.[i.poiKey || i.poiId]?.mustGo)),
    };
  }

  function makeCostLine(input = {}) {
    const qty = Math.max(0, num(input.qty, 1) ?? 1);
    const unit = num(input.unit);
    const known = input.status !== "unknown" && unit !== null && Number.isFinite(qty);
    return {
      category: input.category || "other",
      label: String(input.label || "费用项"),
      note: String(input.note || ""),
      qty,
      unit: known ? unit : null,
      amount: known ? unit * qty : null,
      status: known ? "known" : "unknown",
    };
  }

  function summarizeCost(lines = []) {
    const categoryLabels = {
      ticket: "门票/玩乐",
      food: "餐饮",
      localTransit: "市内交通",
      intercity: "城际交通",
      other: "其他",
    };
    const groups = {};
    let knownTotal = 0;
    let unknownCount = 0;
    for (const raw of lines) {
      const line = raw && Object.prototype.hasOwnProperty.call(raw, "amount")
        ? raw
        : makeCostLine(raw);
      const category = line.category || "other";
      if (!groups[category]) {
        groups[category] = { category, label: categoryLabels[category] || "其他", amount: 0, count: 0 };
      }
      groups[category].count += 1;
      const amount = line.amount;
      if (typeof amount === "number" && Number.isFinite(amount)) {
        groups[category].amount += amount;
        knownTotal += amount;
      } else {
        unknownCount += 1;
      }
    }
    return {
      total: Math.round(knownTotal * 100) / 100,
      unknownCount,
      groups: Object.values(groups).sort((a, b) => a.label.localeCompare(b.label, "zh-Hans-CN")),
    };
  }

  function transitFare(summary) {
    const fare = num(summary?.fare);
    return fare !== null && Number.isFinite(fare) ? fare : null;
  }

  function formatDistance(distanceM) {
    const value = num(distanceM);
    if (value === null) return "";
    return value >= 1000 ? `${(value / 1000).toFixed(1)}km` : `${Math.round(value)}m`;
  }

  function formatDuration(durationSec) {
    const value = num(durationSec);
    if (value === null) return "";
    return `${Math.max(1, Math.round(value / 60))}分钟`;
  }

  function legMetricText(leg) {
    if (!leg || leg.status === "not_computed") return "交通待确认";
    const parts = [formatDistance(leg.distanceM), formatDuration(leg.durationSec)].filter(Boolean);
    return parts.length ? parts.join(" · ") : "路线计算中";
  }

  function validLngLat(coord) {
    return Array.isArray(coord)
      && Number.isFinite(Number(coord[0])) && Number.isFinite(Number(coord[1]))
      && Math.abs(Number(coord[0])) <= 180 && Math.abs(Number(coord[1])) <= 90;
  }

  function haversineM(origin, destination) {
    if (!validLngLat(origin) || !validLngLat(destination)) return null;
    const radius = 6371000;
    const toRad = degrees => degrees * Math.PI / 180;
    const dLat = toRad(Number(destination[1]) - Number(origin[1]));
    const dLng = toRad(Number(destination[0]) - Number(origin[0]));
    const lat1 = toRad(Number(origin[1]));
    const lat2 = toRad(Number(destination[1]));
    const a = Math.sin(dLat / 2) ** 2
      + Math.cos(lat1) * Math.cos(lat2) * Math.sin(dLng / 2) ** 2;
    return Math.round(2 * radius * Math.asin(Math.sqrt(a)));
  }

  function connectorMetric(options = {}) {
    const leg = options.leg;
    const distance = num(leg?.distanceM);
    const duration = num(leg?.durationSec);
    if (distance !== null || duration !== null) {
      const modeText = leg?.approved === "drive" ? "驾车" : leg?.approved === "transit" ? "公交" : "步行";
      const distanceText = formatDistance(distance);
      const durationText = formatDuration(duration);
      const parts = [distanceText, durationText].filter(Boolean);
      return {
        modeText,
        distanceText,
        durationText,
        text: `${modeText} ${parts.join(" · ")}`,
        estimated: false,
      };
    }
    const straight = haversineM(options.origin, options.destination);
    if (straight !== null) {
      const walkSec = straight / 4000 * 3600;
      const distanceText = formatDistance(straight);
      const durationText = `步行约${formatDuration(walkSec).replace("分钟", "分")}`;
      return {
        modeText: "直线",
        distanceText,
        durationText,
        text: `直线 ${distanceText} · ${durationText}`,
        estimated: true,
      };
    }
    return { modeText: "", distanceText: "", durationText: "待确认", text: "交通待确认", estimated: false };
  }

  function routeMapUrl(options = {}) {
    const origin = Array.isArray(options.origin) ? options.origin : null;
    const destination = Array.isArray(options.destination) ? options.destination : null;
    const originName = String(options.originName || "起点").slice(0, 40);
    const destinationName = String(options.destinationName || "终点").slice(0, 40);
    const modeMap = { drive: "car", driving: "car", taxi: "car", walk: "walk", walking: "walk", bicycle: "ride", bicycling: "ride", transit: "bus", bus: "bus", subway: "bus" };
    const mode = modeMap[String(options.mode || "").toLowerCase()] || "car";
    if (validLngLat(origin) && validLngLat(destination)) {
      const params = new URLSearchParams({
        from: `${Number(origin[0])},${Number(origin[1])},${originName}`,
        to: `${Number(destination[0])},${Number(destination[1])},${destinationName}`,
        mode,
        coordinate: "gaode",
        callnative: "0",
        src: "xwyTravel",
      });
      return `https://uri.amap.com/navigation?${params.toString()}`;
    }
    const params = new URLSearchParams({
      "from[name]": originName,
      "to[name]": destinationName,
      type: mode === "bus" ? "bus" : mode,
    });
    return `https://www.amap.com/dir?${params.toString()}`;
  }

  function transitSummary(route) {
    if (!route || route.status !== "success") return null;
    const rides = (route.steps || []).filter(s => s.mode === "subway" || s.mode === "bus");
    const labels = rides.map(s => {
      const kind = s.line_kind || (s.mode === "subway" ? "地铁" : "公交");
      const line = String(s.line || "").replace(/\s*\([^)]*\)\s*$/, "").trim();
      const fromTo = s.from && s.to ? `${s.from}→${s.to}` : "";
      return [kind, line, fromTo].filter(Boolean).join(" ");
    }).filter(Boolean);
    const durationSec = num(route.duration_seconds);
    return {
      text: [...new Set(labels)].join("；") || "公交/地铁路线已生成",
      fare: num(route.fare_yuan),
      durationMin: durationSec === null ? null : Math.round(durationSec / 60),
      transfers: num(route.transfers, 0),
      subwayCount: Number(route.subway_count || 0),
      busCount: Number(route.bus_count || 0),
    };
  }

  const CN_DAY_INDEX = { 一: 0, 二: 1, 三: 2, 1: 0, 2: 1, 3: 2 };

  function normalizeCommandText(value) {
    return String(value || "").toLowerCase().replace(/[\s·\-_—、，。,.!?！？（）()]/g, "");
  }

  function parseCommandDay(text) {
    const match = String(text || "").match(/第\s*([0-9一二三四])\s*天/);
    return match && Object.prototype.hasOwnProperty.call(CN_DAY_INDEX, match[1])
      ? CN_DAY_INDEX[match[1]]
      : null;
  }

  function commandItemName(item) {
    return normalizeCommandText(item?.name || item?.poiName || item?.title || "");
  }

  function findCommandPoi(text, items, dayIndex = null) {
    const normalized = normalizeCommandText(text);
    const scoped = dayIndex === null
      ? items
      : items.filter(item => item.dayIndex === dayIndex || item.scheduledDayIndex === dayIndex);
    let best = null;
    for (const item of scoped) {
      const name = commandItemName(item);
      if (name.length < 2 || !normalized.includes(name)) continue;
      // 长名称优先，避免“公园”误匹配“湿地公园”和“森林公园”中的短词。
      if (!best || name.length > commandItemName(best).length) best = item;
    }
    return best;
  }

  function commandHour(item) {
    const sec = Number(item?.effectiveArriveSec ?? item?.arriveAtSec);
    return Number.isFinite(sec) ? new Date(sec * 1000).getHours() : null;
  }

  function isCommandMainMeal(item) {
    const domain = item?.domain || item?.kind;
    return domain === "food" && (
      typeof isLunchDinnerCandidate === "function" ? isLunchDinnerCandidate(item) : true
    );
  }

  function findCommandMeal(days, dayIndex, slot) {
    const indexes = dayIndex === null ? days.map((_, i) => i) : [dayIndex];
    for (const di of indexes) {
      const day = days[di];
      const meals = (Array.isArray(day) ? day : day?.items || [])
        .filter(isCommandMainMeal)
        .map(item => ({ ...item, dayIndex: di }));
      if (!meals.length) continue;
      if (slot === "lunch") {
        return meals.find(item => {
          const h = commandHour(item);
          return h === null || h < 15;
        }) || meals[0];
      }
      if (slot === "dinner") {
        return [...meals].reverse().find(item => {
          const h = commandHour(item);
          return h === null || h >= 15;
        }) || meals[meals.length - 1];
      }
      return meals[meals.length - 1];
    }
    return null;
  }

  function lightFoodScore(item) {
    const haystack = [
      item?.name, item?.cuisine, item?.category, item?.primaryCategoryName,
      item?.secondaryCategoryName, item?.mealNote,
      Array.isArray(item?.featureTags) ? item.featureTags.join(" ") : "",
      Array.isArray(item?.tags) ? item.tags.join(" ") : "",
    ].join(" ").toLowerCase();
    if (/火锅|烧烤|炸|辣|重油|烤肉|汉堡|炸鸡/.test(haystack)) return -1;
    let score = 0;
    if (/清淡|轻食|低脂|少油|不辣|健康/.test(haystack)) score += 5;
    if (/粥|蒸|汤|粉|面|素食|蔬菜|米线|馄饨/.test(haystack)) score += 2;
    return score;
  }

  function findLightReplacement(context, target) {
    const selectedIds = new Set((context.items || []).map(item => item.poiKey || item.poiId));
    const pool = [
      ...(context.candidates || []),
      ...(context.items || []),
    ].filter(item => {
      const id = item?.poiKey || item?.poiId;
      return id && id !== (target?.poiKey || target?.poiId) && !selectedIds.has(id)
        && (item.domain === "food" || item.kind === "food")
        && (isCommandMainMeal(item) || lightFoodScore(item) > 0);
    });
    return pool
      .map(item => ({ item, score: lightFoodScore(item) }))
      .filter(x => x.score > 0)
      .sort((a, b) => b.score - a.score || String(a.item.name).localeCompare(String(b.item.name), "zh-CN"))[0]
      ?.item || null;
  }

  function parseTravelCommand(rawText, context = {}) {
    const text = String(rawText || "").trim();
    if (!text) return { type: "empty", shouldRegenerate: false, message: "请输入想修改的内容。" };

    const dayIndex = parseCommandDay(text);
    const items = context.items || [];
    const days = context.days || [];

    const wantsLightMeal = /清淡|不辣|少油|健康|轻食/.test(text);
    const wantsReplace = /换|改成|换成|不想吃|不吃/.test(text);
    if (wantsReplace && wantsLightMeal && /晚餐|晚饭|午餐|中饭|早餐/.test(text)) {
      const slot = /午餐|中饭/.test(text) ? "lunch" : /早餐/.test(text) ? "breakfast" : "dinner";
      if (slot === "breakfast") {
        return { type: "unsupported", shouldRegenerate: false, message: "当前 solver 主要保证午餐和晚餐，暂不支持自动替换早餐。" };
      }
      const target = findCommandMeal(days, dayIndex, slot);
      if (!target) {
        return { type: "no_target", shouldRegenerate: false, message: "没有在当前行程里找到要替换的正餐；请先生成路线，或说明具体餐厅名称。" };
      }
      const replacement = findLightReplacement(context, target);
      if (!replacement) {
        return {
          type: "no_candidate",
          shouldRegenerate: false,
          targetPoiId: target.poiId || target.poiKey,
          message: "当前候选池没有明确的清淡正餐，不能编造餐厅；可手动加入一家清淡餐厅后再让我替换。",
        };
      }
      return {
        type: "replace_meal",
        shouldRegenerate: true,
        dayIndex: target.dayIndex ?? dayIndex,
        removePoiId: target.poiId || target.poiKey,
        addPoi: replacement,
        message: `将用候选池中的「${replacement.name}」替换「${target.name || "原正餐"}」，并按原日期重新求解。`,
      };
    }

    const stayMatch = text.match(/(\d{1,3})\s*分钟/);
    if (stayMatch && /缩短|减少|改成|调整|停留|玩|逛/.test(text)) {
      const target = findCommandPoi(text, items, dayIndex);
      const stayMin = Math.max(20, Math.min(300, Number(stayMatch[1])));
      if (target) {
        return {
          type: "stay_override",
          shouldRegenerate: true,
          poiId: target.poiKey || target.poiId,
          stayMin,
          message: `把「${target.name}」停留时间调整为 ${stayMin} 分钟并重新求解。`,
        };
      }
    }

    if (/去掉|删除|移除|不想去|不去|取消/.test(text)) {
      const target = findCommandPoi(text, items, dayIndex);
      if (target) {
        return {
          type: "remove",
          shouldRegenerate: true,
          poiId: target.poiKey || target.poiId,
          dayIndex,
          message: dayIndex === null
            ? `将删除「${target.name}」并重新求解。`
            : `将从第 ${dayIndex + 1} 天相关安排中删除「${target.name}」并重新求解。`,
        };
      }
    }

    return {
      type: "unsupported",
      shouldRegenerate: false,
      message: "目前可直接执行：去掉某个点、把某个点停留改为 N 分钟、把某天午/晚餐换成候选池里的清淡餐厅。其他修改请返回页面手动调整。",
    };
  }

  function describePlanNetworkError(err, online) {
    if (online === false) return "网络不可用，请检查 Wi-Fi/网络连接后重试。";
    const rawMessage = String(err?.message || "");
    if (err?.name === "TypeError" || /failed to fetch|networkerror|load failed|connection/i.test(rawMessage)) {
      return "本地服务或网络不可用，请确认本地服务已启动后重试。";
    }
    return rawMessage || "请求失败，请稍后重试。";
  }

  const api = {
    FAV_KEY, SEL_KEY, DRAFT_KEY, DEFAULT_TRIP, DOMAIN_LABEL,
    createFavoritesStore, createSelectionStore, migrateLegacy, extractDomains,
    matchFilters, matchFacetValue, taxonomyLabels, optionLabel, ensurePoiKey, hhmm, esc, num,
    transportKind, transportPriceText, buildTransportTracks, recommendScore, poiFacts, bookingLinks, visibleCatalogItems, buildPoiGuide,
    compareByScoreThenName, rankCatalogItems, rankSavedItems, normalizeProfile, profileFit, recommendFillers,
    autoFillPlan, isLunchDinnerCandidate, itemCoord, mealCoverage, dayGapHint, findMissingPlanPois, makeCostLine, summarizeCost, transitSummary, transitFare,
    formatDistance, formatDuration, legMetricText, connectorMetric, haversineM, routeMapUrl,
    compactFlowHours: compactHoursText,
    planItemTime,
    parseTravelCommand,
    describePlanNetworkError,
  };

  if (typeof window === "undefined" || typeof document === "undefined") return api;

  function initBrowser() {
    const X = api;
    const storage = window.localStorage;
    const favorites = X.createFavoritesStore(storage);
    const selection = X.createSelectionStore(storage);
    X.migrateLegacy(storage, favorites, selection);
    const AUTO_DISMISS_KEY = "xwy_auto_dismiss_v1";
    function readAutoDismissed() {
      const saved = readJSON(storage, AUTO_DISMISS_KEY, []);
      return new Set(Array.isArray(saved) ? saved.filter(Boolean) : []);
    }
    function persistAutoDismissed(keys) {
      writeJSON(storage, AUTO_DISMISS_KEY, [...keys].slice(-200));
    }
    function removeSelected(key) {
      const current = selection.get(key);
      if (current?.autoFilled) {
        const dismissed = readAutoDismissed();
        dismissed.add(key);
        persistAutoDismissed(dismissed);
      }
      selection.remove(key);
    }

    const state = {
      view: "candidates",
      domain: "sight",
      query: { sight: emptyQuery(), food: emptyQuery(), hotel: emptyQuery() },
      domains: { sight: [], food: [], hotel: [] },
      catalog: null,
      favChecked: new Set(),
      plan: null,
      pollTimer: null,
      generating: false,
      commandMessage: "",
      commandBusy: false,
      railKey: "",
      flightKey: "",
      railLoading: false,
      flightLoading: false,
      railGroups: [],
      flightGroups: [],
      railErrors: [],
      flightErrors: [],
      transitCache: new Map(),
      transitLoading: new Set(),
      error: "",
      originalBootGlobe: null,
      weather: null,
    };
    function emptyQuery() { return { primary: [], secondary: [], filters: {} }; }

    let root = null;
    function q() { return state.query[state.domain]; }
    function itemsForView() {
      if (state.view === "favorites") {
        return favorites.list().map(r => r.snapshot || { ...r, domain: r.domain, name: r.name });
      }
      if (state.view === "selection") return selection.list().map(s => ({ ...(findSnapshot(s.poiKey) || {}), ...s }));
      return state.domains[state.domain] || [];
    }
    function findSnapshot(key) {
      for (const d of Object.values(state.domains)) {
        const hit = d.find(i => i.poiKey === key);
        if (hit) return hit;
      }
      const fav = favorites.list().find(r => r.poiKey === key);
      return fav?.snapshot || null;
    }

    async function loadCatalog() {
      try {
        const res = await fetch("/static/travel/taxonomy-v1.json", { cache: "no-cache" });
        state.catalog = await res.json();
      } catch { state.catalog = { domains: {} }; }
    }

    function imageUrl(item) {
      const url = item.image || item.coverUrl || item.cover || item.imageUrl || item.photoUrl || item.photo_url || "";
      return url ? `/api/photo?url=${encodeURIComponent(url)}` : "";
    }

    function filterBar() {
      const conf = state.catalog?.domains?.[state.domain];
      if (!conf) return '<div class="xwy-empty">分类配置加载中…</div>';
      const query = q();
      const sourceItems = state.view === "favorites"
        ? X.rankSavedItems(favorites.list().map(r => r.snapshot || { ...r, domain: r.domain }))
        : X.rankCatalogItems(state.domains[state.domain] || []);
      const cloneQuery = () => JSON.parse(JSON.stringify(query));
      const countPrimary = code => sourceItems.filter(i => {
        const qq = cloneQuery();
        qq.primary = code ? [code] : [];
        qq.secondary = [];
        return X.matchFilters(i, qq, state.catalog);
      }).length;
      const countSecondary = code => sourceItems.filter(i => {
        const qq = cloneQuery();
        qq.secondary = code ? [code] : [];
        return X.matchFilters(i, qq, state.catalog, "secondary");
      }).length;
      const countFacet = (groupKey, code) => sourceItems.filter(i => {
        const qq = cloneQuery();
        return X.matchFilters(i, qq, state.catalog, groupKey) && X.matchFacetValue(i, groupKey, code, state.catalog);
      }).length;

      const secondaries = [];
      for (const p of conf.primary || []) {
        if (!query.primary.length || query.primary.includes(p.code)) secondaries.push(...(p.secondary || []));
      }
      const chip = (group, value, label, active, disabled = false, count = null) => {
        const empty = count === 0 && !active;
        return `<button type="button" class="xwy-chip${active ? " on" : ""}${empty ? " is-empty" : ""}" data-filter-group="${group}" data-filter-value="${X.esc(value)}" ${disabled ? "disabled" : ""} title="${empty ? "当前数据中暂无符合此项的地点" : ""}">${X.esc(label)}${count === null ? "" : ` ${count}`}</button>`;
      };
      const selectedCount = Object.values(query.filters).reduce((n, v) => n + (Array.isArray(v) ? v.length : v ? 1 : 0), 0);
      const hasQuery = query.primary.length || query.secondary.length || selectedCount;
      return `<div class="xwy-filters">
        <div class="xwy-filter-row"><span class="xwy-filter-label">大类</span><div class="xwy-chips">
          ${chip("primary", "", "全部", !query.primary.length, false, countPrimary(""))}
          ${(conf.primary || []).map(p => chip("primary", p.code, p.label, query.primary.includes(p.code), countPrimary(p.code) === 0 && !query.primary.includes(p.code), countPrimary(p.code))).join("")}
        </div></div>
        <div class="xwy-filter-row"><span class="xwy-filter-label">二级</span><div class="xwy-chips">
          ${query.primary.length ? `
            ${chip("secondary", "", "不限", !query.secondary.length)}
            ${secondaries.map(s => chip("secondary", s.code, s.label, query.secondary.includes(s.code), countSecondary(s.code) === 0 && !query.secondary.includes(s.code), countSecondary(s.code))).join("")}
          ` : '<small class="xwy-meta" style="align-self:center">先选一个或多个大类；不选二级也可以直接看结果。</small>'}
        </div></div>
        <div class="xwy-filter-row"><span class="xwy-filter-label">标签</span><div class="xwy-chips">
          ${(conf.filters || []).flatMap(g => (g.options || []).map(o => {
            const vals = query.filters[g.key] || [];
            const active = Array.isArray(vals) ? vals.includes(o.code) : vals === o.code;
            const count = countFacet(g.key, o.code);
            const maxDisabled = !active && selectedCount >= 3 && g.selection !== "single";
            const zeroDisabled = count === 0 && !active;
            return chip(g.key, o.code, o.label, active, maxDisabled || zeroDisabled, count);
          })).join("")}
          <small class="xwy-meta" style="align-self:center">数字为当前其他条件下的数量；暂无结果的筛选项会自动隐藏。</small>
          ${hasQuery ? '<button type="button" class="xwy-mini" data-act="clear-filters">清空筛选</button>' : ""}
        </div></div>
      </div>`;
    }

    function cardHtml(item, options = {}) {
      const labels = X.taxonomyLabels(item, state.catalog);
      const faved = favorites.has(item.poiKey);
      const selected = selection.has(item.poiKey);
      const img = imageUrl(item);
      const meta = item.address || item.openTime || item.price || item.cost || item.distance || "";
      const fallbackChar = X.esc((item.name || "巷").trim().slice(0, 1));
      const index = Number(options.index || 0);
      const score = X.recommendScore(item);
      const scoreText = score === null ? "" : `推荐 ${score.toFixed(1)}`;

      if (item.domain === "sight" || item.domain === "food") {
        return `<article class="xwy-card xwy-media-card" data-poi="${X.esc(item.poiKey)}" data-checked="${options.checked ? "true" : "false"}" style="--i:${index}">
          ${options.checkHtml || ""}
          <div class="xwy-cover xwy-media-cover" data-act="detail" role="button" tabindex="0" aria-label="查看 ${X.esc(item.name || "地点")} 详情">
            <span class="xwy-cover-fallback">${fallbackChar}</span>
            ${img
              ? `<img class="xwy-cover-img" src="${X.esc(img)}" alt="${X.esc(item.name || "地点封面")}" loading="${index < 8 ? "eager" : "lazy"}" decoding="async" onerror="this.remove()">`
              : ""}
            ${scoreText ? `<span class="xwy-score-badge">${X.esc(scoreText)}</span>` : ""}
            <div class="xwy-media-shade"></div>
            <h4 class="xwy-media-title">${X.esc(item.name || "未命名")}</h4>
          </div>
          <div class="xwy-card-body xwy-media-body">
            <div class="xwy-card-actions xwy-media-actions">
              <button type="button" class="xwy-icon-btn${faved ? " active" : ""}" data-act="fav" aria-label="${faved ? "取消收藏" : "收藏"}" title="收藏">${faved ? "♥" : "♡"}</button>
              <button type="button" class="xwy-icon-btn" data-act="detail" aria-label="查看详情" title="详情">i</button>
              <button type="button" class="xwy-icon-btn xwy-add-btn${selected ? " active selected" : ""}" data-act="select" aria-label="${selected ? "移出本次规划" : "加入本次规划"}" title="${selected ? "已加入，点击移出" : "加入本次规划"}">${selected ? "✓" : "＋"}</button>
            </div>
          </div>
        </article>`;
      }

      return `<article class="xwy-card xwy-standard-card" data-poi="${X.esc(item.poiKey)}" data-checked="${options.checked ? "true" : "false"}" style="--i:${index}">
        ${options.checkHtml || ""}
        <div class="xwy-cover">
          <span class="xwy-cover-fallback">${fallbackChar}</span>
          ${img
            ? `<img class="xwy-cover-img" src="${X.esc(img)}" alt="${X.esc(item.name || "地点封面")}" loading="${index < 8 ? "eager" : "lazy"}" decoding="async" onerror="this.remove()">`
            : ""}
          <span class="xwy-domain">${X.DOMAIN_LABEL[item.domain] || "地点"}</span>
        </div>
        <div class="xwy-card-body">
          <h4>${X.esc(item.name || "未命名")}</h4>
          <div class="xwy-tax">${labels.map(l => `<span>${X.esc(l)}</span>`).join("")}</div>
          <p class="xwy-meta">${X.esc(meta || "地址和时间以详情为准")}</p>
          <div class="xwy-card-actions">
            <button type="button" class="xwy-icon-btn${faved ? " active" : ""}" data-act="fav" aria-label="收藏">${faved ? "♥" : "♡"}</button>
            <button type="button" class="xwy-mini" data-act="detail">详情</button>
            <button type="button" class="xwy-mini primary" data-act="select">${selected ? "已加入 ✓" : "加入本次"}</button>
          </div>
        </div>
      </article>`;
    }

    function candidatesHtml() {
      const domainTabs = Object.keys(X.DOMAIN_LABEL).map(d => {
        const n = state.domains[d]?.length || 0;
        return `<button type="button" class="${state.domain === d ? "on" : ""}" data-domain="${d}">${X.DOMAIN_LABEL[d]}<span class="count">${n}</span></button>`;
      }).join("");
      const all = X.rankCatalogItems(state.domains[state.domain] || []);
      const filtered = all.filter(i => X.matchFilters(i, q(), state.catalog));
      return `<div class="xwy-v2-nav">${domainTabs}</div>${filterBar()}
        <div class="xwy-meta" style="margin:-6px 0 12px">显示 ${filtered.length} / ${all.length} 个；不选标签即看当前分类全部地点。</div>
        ${filtered.length ? `<div class="xwy-grid">${filtered.map((i, index) => cardHtml(i, { index })).join("")}</div>` : '<div class="xwy-empty">当前筛选下没有地点。<br>减少一个标签，或切换大类看看。</div>'}
        ${selectionHtml({ embedded: true })}`;
    }

    function favoritesHtml() {
      const domain = state.domain;
      const all = X.rankSavedItems(favorites.list().map(r => r.snapshot || { ...r, domain: r.domain }));
      const filtered = all.filter(i => (i.domain || "sight") === domain && X.matchFilters(i, q(), state.catalog));
      return `<div class="xwy-v2-nav">
          ${Object.keys(X.DOMAIN_LABEL).map(d => `<button type="button" class="${domain === d ? "on" : ""}" data-domain="${d}">${X.DOMAIN_LABEL[d]}</button>`).join("")}
        </div>${filterBar()}
        <div class="xwy-card-actions" style="margin:0 0 12px">
          <label class="xwy-check"><input type="checkbox" data-act="check-all" ${filtered.length && filtered.every(i => state.favChecked.has(i.poiKey)) ? "checked" : ""}>全选当前筛选 ${filtered.length} 个</label>
          <button class="xwy-mini" data-act="map-filtered">地图看这 ${filtered.length} 个</button>
          <button class="xwy-mini primary" data-act="add-checked">加入本次规划</button>
        </div>
        ${filtered.length ? `<div class="xwy-grid">${filtered.map((i, index) => {
          const checked = state.favChecked.has(i.poiKey);
          const checkHtml = `<label class="xwy-check xwy-card-check" data-act="fav-check-wrap"><input type="checkbox" data-act="fav-check" ${checked ? "checked" : ""} aria-label="选择 ${X.esc(i.name || "地点")}"></label>`;
          return cardHtml(i, { index, checkHtml, checked });
        }).join("")}</div>` : '<div class="xwy-empty">还没有符合筛选的收藏。<br>在候选卡片详情里点爱心，收藏会长期保留。</div>'}
        ${selectionHtml({ embedded: true })}`;
    }

    function selectionHtml(options = {}) {
      const embedded = Boolean(options.embedded);
      const items = X.rankSavedItems(selection.list().map(s => ({ ...(findSnapshot(s.poiKey) || {}), ...s })));
      const trip = selection.trip();
      const hotels = items.filter(i => i.domain === "hotel");
      const activities = items.filter(i => i.domain !== "hotel");
      const lodgingBlocked = hotels.length && (Number(trip.dayCount) < 2 || hotels.length > 1);
      const lodgingHint = !hotels.length
        ? "餐厅默认自动判断餐段，小吃/饮品按 30 分钟、正餐按 90 分钟估算。"
        : Number(trip.dayCount) < 2
          ? "住宿至少需要 2 天 1 晚；一日游可先保留酒店选择，把天数改成 2 天后生成。"
          : hotels.length > 1
            ? "当前版本一次规划先支持一家住宿覆盖全程；多家酒店换住需要明确入住/退房日期。"
            : "住宿会作为当天最后返回点和次日出发锚点，不再伪装成普通景点。";
      return `<section id="xwySelectionDock" class="xwy-selection-dock${embedded ? " is-embedded" : ""}">
        <div class="xwy-selection-head">
          <div><p class="xwy-v2-kicker">CURRENT PLAN</p><h3>本次规划 · ${items.length} 个地点</h3></div>
          <span class="xwy-selection-hint">${embedded ? "选好后直接在下方生成" : "本次清单只服务这一次规划"}</span>
        </div>
        <div class="xwy-note">收藏夹不会因移除本次选择而删除。${X.esc(lodgingHint)}</div>
        <div class="xwy-trip-grid">
          <div class="xwy-field"><label>城市</label><input data-trip="city" value="${X.esc(trip.city)}"></div>
          <div class="xwy-field"><label>出发地</label><input data-trip="startName" value="${X.esc(trip.startName)}"></div>
          <div class="xwy-field"><label>出发日期</label><input data-trip="startDate" type="date" value="${X.esc(trip.startDate)}"></div>
          <div class="xwy-field"><label>天数</label><select data-trip="dayCount">${[1,2,3].map(n => `<option value="${n}" ${Number(trip.dayCount)===n?"selected":""}>${n} 天</option>`).join("")}</select></div>
          <div class="xwy-field"><label>出行人数</label><input data-trip="travelers" type="number" min="1" step="1" value="${X.num(trip.travelers, 2)}"></div>
          <div class="xwy-field"><label>消费档次</label><select data-trip="budgetLevel">
            <option value="economy" ${trip.budgetLevel === "economy" ? "selected" : ""}>省钱优先</option>
            <option value="comfortable" ${(!trip.budgetLevel || trip.budgetLevel === "comfortable") ? "selected" : ""}>舒适均衡</option>
            <option value="premium" ${trip.budgetLevel === "premium" ? "selected" : ""}>品质优先</option>
          </select></div>
          <div class="xwy-field"><label>饮食偏好</label><select data-trip="dietPreference">
            <option value="any" ${(!trip.dietPreference || trip.dietPreference === "any") ? "selected" : ""}>无特殊限制</option>
            <option value="mild" ${trip.dietPreference === "mild" ? "selected" : ""}>清淡/亲子</option>
            <option value="spicy" ${trip.dietPreference === "spicy" ? "selected" : ""}>香辣口味</option>
            <option value="vegetarian" ${trip.dietPreference === "vegetarian" ? "selected" : ""}>素食倾向</option>
          </select></div>
          <div class="xwy-field"><label>步行强度</label><select data-trip="mobilityPreference">
            <option value="relaxed" ${trip.mobilityPreference === "relaxed" ? "selected" : ""}>少走路/老人小孩</option>
            <option value="normal" ${(!trip.mobilityPreference || trip.mobilityPreference === "normal") ? "selected" : ""}>适中</option>
            <option value="active" ${trip.mobilityPreference === "active" ? "selected" : ""}>可暴走</option>
          </select></div>
        </div>
        <details class="xwy-trip-advanced">
          <summary>起点坐标与步行求解参数</summary>
          <div class="xwy-trip-grid">
            <div class="xwy-field"><label>纬度</label><input data-trip="startLat" type="number" step="0.000001" value="${trip.startLat ?? ""}"></div>
            <div class="xwy-field"><label>经度</label><input data-trip="startLng" type="number" step="0.000001" value="${trip.startLng ?? ""}"></div>
            <div class="xwy-field"><label>步行上限（米）</label><input data-trip="walkMaxM" type="number" value="${trip.walkMaxM}"></div>
            <div class="xwy-field"><label>步行预算（米）</label><input data-trip="walkBudgetM" type="number" value="${trip.walkBudgetM}"></div>
          </div>
        </details>
        <div class="xwy-profile-checks">
          <label class="xwy-check"><input type="checkbox" data-trip="withChildren" ${trip.withChildren ? "checked" : ""}>亲子同行</label>
          <label class="xwy-check"><input type="checkbox" data-trip="withElderly" ${trip.withElderly ? "checked" : ""}>老人同行</label>
          <label class="xwy-check"><input type="checkbox" data-trip="taxiAllowed" ${trip.taxiAllowed ? "checked" : ""}>长距离时允许打车</label>
        </div>
        <div class="xwy-list">
          ${items.map(s => {
            const snap = findSnapshot(s.poiKey) || {};
            const img = imageUrl(snap);
            return `<div class="xwy-row" data-poi="${X.esc(s.poiKey)}">
              <div class="xwy-thumb" style="${img ? `background-image:url('${X.esc(img)}')` : ""}"></div>
              <div class="xwy-row-main"><h5>${X.esc(s.name)}${s.autoFilled ? '<em class="xwy-auto-tag">智能补入</em>' : ""}</h5><p>${X.DOMAIN_LABEL[s.domain] || "地点"} · ${X.esc(s.autoFilled ? (s.autoReason || "按当前偏好补位") : (snap.address || "地址待确认"))}</p></div>
              <div class="xwy-row-side">
                ${s.domain !== "hotel" ? `<label class="xwy-check"><input type="checkbox" data-sel="mustGo" ${s.mustGo ? "checked" : ""}>必去</label>
                <label class="xwy-check">停留<input class="xwy-num" type="number" min="15" max="360" step="5" data-sel="stayMin" value="${s.stayMin}">分</label>
                ${(s.domain === "food" || s.kind === "food") ? `<input class="xwy-num" style="width:150px" data-sel="mealNote" placeholder="用餐备注" value="${X.esc(s.mealNote || "")}">` : ""}` : '<span class="xwy-leg">住宿锚点</span>'}
                <button class="xwy-mini" data-act="remove-sel">移除</button>
              </div>
            </div>`;
          }).join("")}
        </div>
        ${!items.length ? '<div class="xwy-empty">本次规划还是空的。去候选或收藏夹勾选地点后加入。</div>' : ""}
        ${state.error ? `<div class="xwy-error" style="margin-top:12px">${X.esc(state.error)}</div>` : ""}
        <div class="xwy-card-actions" style="margin-top:14px">
          <button class="xwy-mini" data-act="map-selection" ${!activities.length ? "disabled" : ""}>地图只看本次已选地点</button>
        </div>
        <button class="xwy-generate" style="margin-top:10px" data-act="generate" ${state.generating || !activities.length || lodgingBlocked ? "disabled" : ""}>
          ${state.generating ? "正在求解…" : `生成 Day1${Number(trip.dayCount)>1 ? `/Day${Number(trip.dayCount)}` : ""} 路线`}
        </button>
      </section>`;
    }

    function conflictMessage(conflict) {
      if (typeof conflict === "string") return conflict;
      const code = conflict?.code || "";
      const fallback = conflict?.message || code || "存在时间冲突";
      const advice = {
        STATION_OVERTIME: "当日停留和路程超过时间预算，可增加天数、减少点位、缩短停留，或返回调整出发时间。",
        DAY_CAPACITY_EXCEEDED: "当天可容纳的活动点不足，建议增加一天、减少点位或缩短每个点的停留时间。",
        START_TIME_PASSED: "今天可游玩时间不足，已自动建议改到明天；也可以返回修改出发日期。",
        MUST_GO_SHRINK_CONFIRM_REQUIRED: "必去点需要缩短停留才能排入，系统不会擅自压缩，请返回调整停留或确认修改。",
      }[code];
      return advice ? `${fallback}：${advice}` : fallback;
    }

    function resultDiagnostics(result) {
      const lines = [];
      if (result.failureMessage) lines.push(result.failureMessage);
      if (result.fatalReason) lines.push(`求解中断原因：${result.fatalReason}`);
      if (Array.isArray(result.searchLimitations) && result.searchLimitations.length) {
        lines.push(`搜索限制：${result.searchLimitations.join("、")}`);
      }
      (result.days || []).forEach((day, di) => {
        const conflicts = Array.isArray(day.conflicts) ? day.conflicts : [];
        const unknowns = Array.isArray(day.unknowns) ? day.unknowns : [];
        const mealWarnings = Array.isArray(day.mealWarnings)
          ? day.mealWarnings
          : (day.items || []).map(it => it.mealWarning).filter(Boolean);
        const visitWarnings = Array.isArray(day.visitWarnings)
          ? day.visitWarnings
          : (day.items || []).map(it => it.visitWarning).filter(Boolean);
        conflicts.slice(0, 3).forEach(c => lines.push(`第${di + 1}天：${conflictMessage(c)}`));
        mealWarnings.slice(0, 2).forEach(w => {
          if (w?.detail) lines.push(`第${di + 1}天餐段建议：${w.detail}`);
        });
        visitWarnings.slice(0, 2).forEach(w => {
          if (w?.detail) lines.push(`第${di + 1}天游览时段：${w.detail}`);
        });
        if (!conflicts.length && unknowns.length) lines.push(`第${di + 1}天有 ${unknowns.length} 项营业时间或交通耗时待确认，因此只给出候选顺序。`);
      });
      return [...new Set(lines.filter(Boolean))].slice(0, 6);
    }

    function missingPoisHtml() {
      const missing = X.findMissingPlanPois(state.lastRequestBody || {}, state.plan || {});
      if (!missing.all.length) return "";
      const nameOf = item => item.name || item.poiName || item.poiKey || item.poiId || "未命名地点";
      const names = items => items.map(i => `<span>${X.esc(nameOf(i))}</span>`).join("");
      if (missing.must.length) {
        return `<section class="xwy-missing-panel is-must">
          <b>${missing.must.length} 个必去点未能确认排入</b>
          <div class="xwy-missing-names">${names(missing.must)}</div>
          <p>系统没有静默删除必去点。请增加天数、缩短停留、减少其他点位，或调整出发日期后重新求解；若确需压缩必去点停留，需要你明确确认。</p>
          <button type="button" class="xwy-mini primary" data-act="back-selection">返回调整天数/停留</button>
        </section>`;
      }
      return `<section class="xwy-missing-panel">
        <b>${missing.optional.length} 个备选点未排入</b>
        <div class="xwy-missing-names">${names(missing.optional)}</div>
        <p>可增加天数、缩短停留、减少同日点位，或把最想去的点标记为“必去”后重新求解。</p>
        <button type="button" class="xwy-mini" data-act="back-selection">返回调整选择</button>
      </section>`;
    }

    function isMappableResult(result) {
      if (!result || state.generating) return false;
      if (!["feasible", "indeterminate"].includes(result.planningStatus)) return false;
      return (result.days || []).some(day => (day.items || []).length > 0);
    }

    function resultPoiInfo(it) {
      const key = it?.poiId || it?.poiKey;
      const requested = (state.lastRequestItems || []).find(i => i.poiId === key || i.poiKey === key) || {};
      const snapshot = findSnapshot(key) || {};
      return { ...requested, ...snapshot, ...it, poiKey: key };
    }

    function coordOfPoi(id) {
      const body = state.lastRequestBody || {};
      if (id === "__start__" || id === "START") {
        const start = body.startLocation || body.originLocation || body.start;
        const loc = start?.location || start;
        if (Array.isArray(loc) && loc.length === 2) return loc;
        const lat = X.num(body.startLat ?? body.originLat);
        const lng = X.num(body.startLng ?? body.originLng);
        return lat !== null && lng !== null ? [lng, lat] : null;
      }
      const requested = (body.items || []).find(i => i.poiId === id || i.poiKey === id);
      const requestedLoc = requested?.location || requested?.coordinate;
      if (requestedLoc?.lat !== undefined && requestedLoc?.lng !== undefined) return [requestedLoc.lng, requestedLoc.lat];
      if (Array.isArray(requestedLoc)) return requestedLoc;
      const requestedLat = X.num(requested?.lat);
      const requestedLng = X.num(requested?.lng);
      if (requestedLat !== null && requestedLng !== null) return [requestedLng, requestedLat];
      const info = resultPoiInfo({ poiId: id });
      const loc = info.location || info.coordinate;
      if (loc?.lat !== undefined && loc?.lng !== undefined) return [loc.lng, loc.lat];
      if (Array.isArray(loc)) return loc;
      const lat = X.num(info.lat);
      const lng = X.num(info.lng);
      if (lat !== null && lng !== null) return [lng, lat];
      return null;
    }

    function resultDate(startDate, index) {
      if (!startDate) return "";
      const d = new Date(`${startDate}T00:00:00`);
      if (Number.isNaN(d.getTime())) return "";
      d.setDate(d.getDate() + index);
      const m = String(d.getMonth() + 1).padStart(2, "0");
      const day = String(d.getDate()).padStart(2, "0");
      return `${d.getFullYear()}-${m}-${day}`;
    }

    function transitKey(di, i) { return `${di}:${i}`; }

    function flowTime(it) {
      return planItemTime(it);
    }

    function flowHoursHtml(info, facts) {
      const domain = info.domain || info.kind;
      if (domain !== "sight") return "";
      if (facts.hoursStatus === "scheduled" && facts.openTime) {
        const text = compactHoursText(facts.openTime);
        const refBadge = facts.hoursReferenceOnly ? `<b class="xwy-hours-ref">时间参考</b>` : "";
        return `<em class="xwy-flow-hours${facts.hoursReferenceOnly ? " is-reference" : ""}" title="${X.esc(facts.hoursReferenceOnly ? `${facts.openTime}；仅参考，需以官方信息确认` : facts.openTime)}">${X.esc(text)}${refBadge}</em>`;
      }
      if (facts.hoursStatus === "unknown") {
        return `<em class="xwy-flow-hours is-unknown" title="当前数据源未返回可靠开放时间，出发前请通过官方渠道确认。">时间待确认</em>`;
      }
      return "";
    }

    function flowCardHtml(it) {
      const info = resultPoiInfo(it);
      const facts = X.poiFacts(info);
      const time = flowTime(it);
      const name = info.name || it.name || it.poiId || "未命名地点";
      const cover = imageUrl(info)
        ? `<img src="${X.esc(imageUrl(info))}" alt="${X.esc(name)}" loading="lazy" onerror="this.style.display='none'">`
        : `<span>${X.esc(name.slice(0, 1))}</span>`;
      const warning = it.visitWarning?.detail || it.mealWarning?.detail;
      const warnLabel = it.visitWarning?.detail ? "时段建议" : "餐段建议";
      const warnHtml = warning
        ? `<em class="xwy-flow-warn" title="${X.esc(warning)}">${warnLabel}</em>`
        : "";
      const hoursHtml = flowHoursHtml(info, facts);
      return `<article class="xwy-flow-card" data-poi="${X.esc(it.poiId)}">
        <button type="button" class="xwy-flow-main" data-act="detail" data-poi="${X.esc(it.poiId)}" title="查看 ${X.esc(name)} 详情">
          <div class="xwy-flow-cover">${cover}</div>
          <div class="xwy-flow-info">
            ${time ? `<time><i>${X.esc(time.label)}</i>${X.esc(time.text)}</time>` : ""}
            <h5>${X.esc(name)}</h5>
            ${hoursHtml}
            ${warnHtml}
          </div>
        </button>
      </article>`;
    }

    function flowConnectorHtml(di, destinationIndex, leg, fromIt, toIt) {
      const key = transitKey(di, destinationIndex);
      const cached = state.transitCache.get(key);
      const loading = state.transitLoading.has(key);
      const fromInfo = resultPoiInfo(fromIt);
      const toInfo = resultPoiInfo(toIt);
      const origin = coordOfPoi(fromIt.poiId);
      const destination = coordOfPoi(toIt.poiId);
      const city = state.lastRequestBody?.city || selection.trip().city || "";
      const metric = X.connectorMetric({ leg, origin, destination });
      const metricTitle = metric.estimated ? " solver 未给出实际路段，按两点直线距离和 4km/h 步行速度粗略估算；请以地图导航/公交方案为准。" : "";
      const mapUrl = X.routeMapUrl({
        origin,
        destination,
        originName: fromInfo.name || fromIt.poiId || "起点",
        destinationName: toInfo.name || toIt.poiId || "终点",
        mode: leg?.approved || leg?.requested || "walk",
      });
      const coords = origin && destination
        ? `data-olng="${origin[0]}" data-olat="${origin[1]}" data-dlng="${destination[0]}" data-dlat="${destination[1]}" data-city="${X.esc(city)}"`
        : "";
      let transitDetail = "";
      if (loading) {
        transitDetail = '<span class="xwy-transit-result">查询中…</span>';
      } else if (cached?.status === "success") {
        const summary = X.transitSummary(cached);
        transitDetail = summary
          ? `<span class="xwy-transit-result is-ok" title="${X.esc(summary.text)}">${X.esc(summary.text)}${summary.durationMin ? ` · ${summary.durationMin}分` : ""}</span>`
          : "";
      } else if (cached?.error) {
        transitDetail = `<span class="xwy-transit-result is-fail">${X.esc(cached.error)}</span>`;
      }
      return `<div class="xwy-flow-link">
        <span class="xwy-flow-arrow" aria-hidden="true">→</span>
        <span class="xwy-flow-metric"${metricTitle ? ` title="${X.esc(metricTitle.trim())}"` : ""}>
          ${metric.distanceText ? `<b><i>${X.esc(metric.modeText)}</i>${X.esc(metric.distanceText)}</b>` : ""}
          ${metric.durationText && metric.durationText !== "待确认" ? `<em>${X.esc(metric.durationText)}</em>` : ""}
        </span>
        <a class="xwy-flow-map" href="${X.esc(mapUrl)}" target="_blank" rel="noopener">地图看这段</a>
        ${origin && destination ? `<button type="button" class="xwy-text-btn" data-act="transit-query" data-day="${di}" data-index="${destinationIndex}" ${coords}>查公交/地铁</button>` : ""}
        ${transitDetail}
      </div>`;
    }

    function flowTrackHtml(day, di) {
      const items = day.items || [];
      const legs = day.legs || [];
      const nodes = [];
      items.forEach((it, i) => {
        nodes.push(flowCardHtml(it));
        if (i < items.length - 1) {
          nodes.push(flowConnectorHtml(di, i + 1, legs[i + 1], it, items[i + 1]));
        }
      });
      return `<div class="xwy-flow-track" data-flow-day="${di}">${nodes.join("")}</div>`;
    }

    function scheduledPoiIds() {
      const ids = new Set();
      (state.plan?.days || []).forEach(day => (day.items || []).forEach(it => {
        if (it.poiId) ids.add(it.poiId);
      }));
      return ids;
    }

    function recommendationHtml(day, di) {
      const hint = X.dayGapHint(day || {}, { minItems: 3 });
      if (!hint) return "";
      const trip = selection.trip();
      const exclude = new Set([
        ...selection.list().map(s => s.poiKey),
        ...scheduledPoiIds(),
      ]);
      const items = day?.items || [];
      const lastWithCoord = [...items].reverse().find(it => coordOfPoi(it.poiId));
      const anchor = lastWithCoord
        ? coordOfPoi(lastWithCoord.poiId)
        : (X.num(trip.startLng) !== null && X.num(trip.startLat) !== null
          ? [X.num(trip.startLng), X.num(trip.startLat)]
          : null);
      const profile = X.normalizeProfile(trip);
      const pool = [
        ...(state.domains.sight || []),
        ...(state.domains.food || []),
      ];
      const recs = X.recommendFillers({
        candidates: pool,
        excludeIds: exclude,
        anchor,
        domain: hint.domain,
        profile,
        limit: 4,
      });
      if (!recs.length) return "";
      const cards = recs.map(({ item, distanceM, reasons }) => {
        const name = item.name || item.poiKey || "未命名地点";
        const img = imageUrl(item);
        const score = X.recommendScore(item);
        const meta = [
          score === null ? "" : `推荐 ${Math.round(score)}`,
          distanceM === null ? "" : `约 ${X.formatDistance(distanceM)}`,
          reasons[0] || "",
        ].filter(Boolean).join(" · ");
        const cover = img
          ? `<img src="${X.esc(img)}" alt="${X.esc(name)}" loading="lazy" onerror="this.style.display='none'">`
          : `<span>${X.esc(name.slice(0, 1))}</span>`;
        return `<article class="xwy-filler-card" data-poi="${X.esc(item.poiKey)}">
          <button type="button" class="xwy-filler-main" data-act="detail" data-poi="${X.esc(item.poiKey)}">
            <div class="xwy-filler-cover">${cover}</div>
            <div class="xwy-filler-info"><b>${X.esc(name)}</b><span>${X.esc(meta)}</span></div>
          </button>
          <button type="button" class="xwy-mini primary xwy-filler-add" data-act="add-recommend" data-poi="${X.esc(item.poiKey)}">加入并重排</button>
        </article>`;
      }).join("");
      return `<div class="xwy-fillers">
        <div class="xwy-fillers-head"><b>${X.esc(hint.title)}</b><span>${X.esc(hint.reason)} 生成前会自动补足高分点；这里也可手动加位后重排。</span></div>
        <div class="xwy-filler-track" data-filler-day="${di}">${cards}</div>
      </div>`;
    }

    function commandPanelHtml() {
      const message = state.commandMessage
        ? `<p class="xwy-command-msg" role="status">${X.esc(state.commandMessage)}</p>`
        : "";
      return `<form class="xwy-command-bar" data-command-form>
        <label for="xwyCommandInput"><b>一句话调整</b><span>例如：去掉第二天的博物馆；把湿地公园停留改成 90 分钟；第二天晚餐换成清淡的。</span></label>
        <div class="xwy-command-row">
          <input id="xwyCommandInput" name="command" type="text" maxlength="120" placeholder="输入修改要求，系统会更新本次选择并重算" autocomplete="off">
          <button type="submit" class="xwy-mini primary" ${state.generating ? "disabled" : ""}>更新并重算</button>
        </div>
        ${message}
      </form>`;
    }

    function resultHtml() {
      if (state.generating && !state.plan) return `<div class="xwy-progress">正在查询距离、营业时间并枚举路线，通常需要 30–120 秒。结果生成前不会展示旧的全量地点地图…</div>${commandPanelHtml()}`;
      const result = state.plan;
      if (!result) return '<div class="xwy-empty">还没有生成结果。</div>';
      const statusMap = { feasible: "已找到符合当前规则的安排", infeasible: "当前规则下未找到可行安排", indeterminate: "营业时间/交通数据不完整，已给出候选顺序", failed: "规划失败", cancelled: "方案已取消" };
      const title = statusMap[result.planningStatus] || "规划结果";
      const diagnostics = resultDiagnostics(result);
      const mappable = isMappableResult(result);
      const requestedDays = Math.max(1, Number(state.lastRequestBody?.dayCount || selection.trip().dayCount || (result.days || []).length || 1));
      const startDate = state.lastRequestBody?.startDate || selection.trip().startDate;
      return `<div class="xwy-note"><b>${X.esc(title)}</b>${diagnostics.length ? `<br>${diagnostics.map(X.esc).join("<br>")}` : ""}</div>
        ${commandPanelHtml()}
        ${missingPoisHtml()}
        ${Array.from({ length: requestedDays }, (_, di) => {
          const day = (result.days || [])[di] || { items: [], legs: [] };
          const items = day.items || [];
          const activityCount = items.filter(it => it.kind !== "hotel").length;
          return `<section class="xwy-day">
            <div class="xwy-day-head"><span>第 ${di + 1} 天 · ${X.esc(day.date || resultDate(startDate, di))}</span><span>${activityCount ? `${X.esc(day.planningStatus || result.planningStatus || "")} · ${activityCount} 个活动点` : "暂未排入地点"}</span></div>
            <div class="xwy-timeline xwy-flow-timeline">
              ${items.length ? flowTrackHtml(day, di) : `<div class="xwy-day-empty"><p>这一天暂时没有可执行安排。</p><span>可能是选择的地点较少、营业时间受限，或路程/停留时间超过当日预算。</span><button type="button" class="xwy-mini primary" data-act="back-selection">继续添加地点</button></div>`}
            </div>
            ${recommendationHtml(day, di)}
          </section>`;
        }).join("")}
        <div class="xwy-card-actions" style="margin-top:14px">${result.retryable ? '<button class="xwy-mini primary" data-act="retry-plan">重试本次规划</button>' : ""}<button class="xwy-mini" data-act="back-selection">返回修改选择</button>${mappable ? '<button class="xwy-mini primary" data-act="show-map">查看 3D 地图与右侧栏</button>' : ""}</div>`;
    }

    function render() {
      if (!root) return;
      const nav = [
        ["candidates", "候选地点"], ["favorites", "收藏夹"], ["result", "规划结果"],
      ].map(([v, label]) => {
        const selectedCount = v === "candidates" ? selection.list().length : 0;
        return `<button type="button" class="${state.view === v ? "on" : ""}" data-view="${v}" ${selectedCount ? `aria-label="${label}，已选 ${selectedCount} 个"` : ""}>${label}${selectedCount ? ` <span class="count">${selectedCount}</span>` : ""}</button>`;
      }).join("");
      let body = "";
      if (state.view === "candidates") body = candidatesHtml();
      if (state.view === "favorites") body = favoritesHtml();
      if (state.view === "selection") body = selectionHtml();
      if (state.view === "result") body = resultHtml();
      root.innerHTML = `<div class="xwy-v2-head"><div><p class="xwy-v2-kicker">XIANGWEI TRAVEL PLANNER</p><h2 class="xwy-v2-title">先选地点，再生成路线</h2><p class="xwy-v2-sub">按分类、评分和标签筛选；加入本次规划后，在页面底部生成每日行程。</p></div></div>${weatherCardHtml()}<div class="xwy-v2-nav">${nav}</div>${body}`;
      document.body.classList.add("xwy-v2");
      const mappable = isMappableResult(state.plan);
      document.body.classList.toggle("xwy-result", state.view === "result" && mappable);
      if (!mappable && state.view === "result") document.body.classList.remove("xwy-map-active");
      if (!document.body.classList.contains("xwy-map-active") && !(state.view === "result" && mappable)) {
        publishFavoritesScope();
      }
      if (state.mapSyncTimer) clearTimeout(state.mapSyncTimer);
      state.mapSyncTimer = setTimeout(syncMapIfActive, 120);
      // 后台标签、WebView 或动画时间轴异常时，不能让卡片永久停在入场动画第 0 帧。
      if (state.motionTimer) clearTimeout(state.motionTimer);
      state.motionTimer = setTimeout(() => {
        root?.querySelectorAll(".xwy-card").forEach(card => {
          card.style.animation = "none";
          card.style.opacity = "1";
        });
      }, 1800);
      if (state.scrollSelection) {
        state.scrollSelection = false;
        setTimeout(() => root?.querySelector("#xwySelectionDock")?.scrollIntoView({ behavior: "smooth", block: "start" }), 80);
      }
    }

    function setView(view) {
      state.view = view;
      if (view !== "result") document.body.classList.remove("xwy-map-active");
      if (view === "favorites" || view === "candidates") state.favChecked.clear();
      render();
      root?.scrollIntoView({ behavior: "smooth", block: "start" });
    }

    function toggleMulti(arr, value) {
      const set = new Set(arr || []);
      if (value === "" || value === null || value === undefined) return [];
      set.has(value) ? set.delete(value) : set.add(value);
      return Array.from(set);
    }

    function onRootClick(e) {
      const viewBtn = e.target.closest("[data-view]");
      if (viewBtn) return setView(viewBtn.dataset.view);
      const domainBtn = e.target.closest("[data-domain]");
      if (domainBtn) { state.domain = domainBtn.dataset.domain; state.favChecked.clear(); return render(); }
      const filterBtn = e.target.closest("[data-filter-value]");
      if (filterBtn) {
        const group = filterBtn.dataset.filterGroup;
        const value = filterBtn.dataset.filterValue;
        const query = q();
        if (group === "primary") {
          query.primary = value ? toggleMulti(query.primary, value) : [];
          // 多选一级后保留仍属于任一所选一级的二级；回到“全部”时清空二级。
          const allowed = new Set();
          query.primary.forEach(pc => {
            state.catalog?.domains?.[state.domain]?.primary?.find(p => p.code === pc)?.secondary
              ?.forEach(s => allowed.add(s.code));
          });
          query.secondary = query.secondary.filter(code => allowed.has(code));
        } else if (group === "secondary") {
          query.secondary = value ? toggleMulti(query.secondary, value) : [];
        } else {
          const conf = state.catalog?.domains?.[state.domain]?.filters?.find(g => g.key === group);
          const current = query.filters[group];
          if (conf?.selection === "single") {
            query.filters[group] = current === value ? null : value;
          } else {
            const selected = new Set(Array.isArray(current) ? current : []);
            if (selected.has(value)) selected.delete(value);
            else {
              const total = Object.entries(query.filters).reduce((n, [k, v]) => n + (k === group ? 0 : Array.isArray(v) ? v.length : v ? 1 : 0), 0) + selected.size + 1;
              if (total > 3) { flashError("最多选择 3 个筛选条件"); return; }
              selected.add(value);
            }
            query.filters[group] = Array.from(selected);
          }
        }
        return render();
      }
      const actBtn = e.target.closest("[data-act]");
      if (!actBtn) return;
      const card = e.target.closest("[data-poi]");
      const key = card?.dataset.poi;
      const act = actBtn.dataset.act;
      if (act === "fav" && key) {
        const item = findSnapshot(key) || { poiKey: key, name: card.querySelector("h4")?.textContent || "" };
        favorites.has(key) ? favorites.remove(key) : favorites.upsert(item);
        render();
      }
      if (act === "select" && key) {
        const item = findSnapshot(key);
        if (!item) return flashError("地点数据缺失，请重新生成候选后再加入。");
        selection.has(key) ? removeSelected(key) : selection.add(item);
        render();
      }
      if (act === "detail" && key) openLegacyDetail(key);
      if (act === "remove-sel" && key) { removeSelected(key); render(); }
      if (act === "fav-check" && key) {
        if (actBtn.checked) state.favChecked.add(key); else state.favChecked.delete(key);
        if (card) card.dataset.checked = actBtn.checked ? "true" : "false";
      }
      if (act === "check-all") {
        const visible = favoritesListFiltered();
        if (actBtn.checked) visible.forEach(i => state.favChecked.add(i.poiKey));
        else state.favChecked.clear();
        render();
      }
      if (act === "add-checked") {
        let n = 0;
        state.favChecked.forEach(key => {
          const r = favorites.list().find(x => x.poiKey === key);
          if (r?.snapshot && !selection.has(key)) { selection.add(r.snapshot); n++; }
        });
        state.favChecked.clear();
        state.scrollSelection = n > 0;
        render();
        flashError(n ? `已加入 ${n} 个收藏地点，可在下方本次规划中调整。` : "请先勾选收藏地点。");
      }
      if (act === "add-recommend" && key) {
        if (state.generating) return;
        const item = findSnapshot(key);
        if (!item) return flashError("推荐地点数据缺失，请重新生成候选后再加入。");
        if (!selection.has(key)) selection.add(item);
        state.view = "result";
        generate();
      }
      if (act === "generate") generate();
      if (act === "retry-plan") generate();
      if (act === "back-selection") {
        state.view = "candidates";
        state.scrollSelection = true;
        render();
      }
      if (act === "transit-query") queryTransitRoute(actBtn);
      if (act === "show-map") showResultMap();
      if (act === "map-filtered") openFilteredMap();
      if (act === "map-selection") openSelectionMap();
      if (act === "clear-filters") {
        state.query[state.domain] = emptyQuery();
        render();
      }
    }

    function favoritesListFiltered() {
      return X.rankSavedItems(favorites.list().map(r => r.snapshot || { ...r, domain: r.domain }))
        .filter(i => (i.domain || "sight") === state.domain && X.matchFilters(i, q(), state.catalog));
    }

    function onRootInput(e) {
      const tripKey = e.target.dataset?.trip;
      if (tripKey) {
        let value = e.target.type === "checkbox" ? e.target.checked : e.target.value;
        if (["travelers", "walkMaxM", "walkBudgetM", "dayCount"].includes(tripKey)) value = Math.max(1, Number(value) || 1);
        selection.updateTrip({ [tripKey]: value });
        if (tripKey === "city") setLegacyField("destination", value);
        if (tripKey === "startDate") setLegacyField("date", value);
        if (tripKey === "dayCount") setLegacyField("days", value);
        return;
      }
      const selKey = e.target.dataset?.sel;
      const row = e.target.closest("[data-poi]");
      if (selKey && row) {
        const patch = { [selKey]: e.target.type === "checkbox" ? e.target.checked : e.target.value };
        if (selKey === "stayMin") patch[selKey] = num(e.target.value, 90);
        selection.update(row.dataset.poi, patch);
      }
    }

    function onRootChange(e) {
      if (e.target.dataset?.trip === "mobilityPreference") {
        const level = e.target.value;
        const presets = {
          relaxed: { walkMaxM: 1200, walkBudgetM: 2500, taxiAllowed: true },
          normal: { walkMaxM: 3000, walkBudgetM: 6000 },
          active: { walkMaxM: 5000, walkBudgetM: 10000 },
        };
        selection.updateTrip(presets[level] || presets.normal);
        render();
      }
    }

    async function queryTransitRoute(btn) {
      const day = Number(btn.dataset.day);
      const index = Number(btn.dataset.index);
      const key = transitKey(day, index);
      if (state.transitLoading.has(key)) return;
      const payload = {
        mode: "transit",
        city: btn.dataset.city || selection.trip().city || "",
        cityd: btn.dataset.city || selection.trip().city || "",
        origin: [Number(btn.dataset.olng), Number(btn.dataset.olat)],
        destination: [Number(btn.dataset.dlng), Number(btn.dataset.dlat)],
      };
      state.transitLoading.add(key);
      const scrollY = window.scrollY;
      const flowLeft = btn.closest(".xwy-flow-track")?.scrollLeft || 0;
      const restoreScroll = () => {
        window.scrollTo(0, scrollY);
        requestAnimationFrame(() => {
          root?.querySelector(`.xwy-flow-track[data-flow-day="${day}"]`)?.scrollTo({ left: flowLeft });
        });
      };
      render();
      restoreScroll();
      try {
        const resp = await fetch("/api/map-route", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        });
        const data = await resp.json();
        if (!resp.ok || data.error) throw new Error(data.error || "公交/地铁方案查询失败");
        state.transitCache.set(key, data);
      } catch (err) {
        state.transitCache.set(key, { status: "error", error: err.message || "查询失败" });
      } finally {
        state.transitLoading.delete(key);
        render();
        restoreScroll();
      }
    }

    function flashError(message) {
      state.error = message;
      const existing = root?.querySelector(".xwy-error");
      if (existing) existing.textContent = message;
      else render();
      if (state.errorTimer) clearTimeout(state.errorTimer);
      state.errorTimer = setTimeout(() => { state.error = ""; render(); }, 3200);
    }

    function findAnyItem(key) {
      const candidate = findSnapshot(key);
      if (candidate) return candidate;
      const favRecord = favorites.list().find(r => r.poiKey === key);
      const selected = selection.get(key);
      const favSnapshot = favRecord?.snapshot || (favRecord ? { ...favRecord } : null);
      if (favSnapshot) delete favSnapshot.snapshot;
      if (favSnapshot || selected) {
        return { ...(favSnapshot || {}), ...(selected || {}), poiKey: key };
      }
      return { poiKey: key, name: "地点详情" };
    }

    function poiInfoRows(item, remote) {
      const rows = [];
      const facts = X.poiFacts(item, remote);
      const address = remote.address || item.address || "";
      const phone = remote.tel || item.tel || "";
      const rating = remote.rating || item.rating || "";
      const score = X.recommendScore(item);
      if (score !== null) rows.push(["推荐指数", score.toFixed(1)]);
      if (rating) rows.push(["数据源评分", `${rating} 分`]);
      if (item.domain === "food") {
        const cost = remote.cost || item.cost || item.avgPrice;
        if (cost) rows.push(["人均", `¥${cost}`]);
      } else if (item.domain === "sight") {
        const price = item.feeInfo?.price || item.ticket || remote.cost;
        const feeText = facts.feeType === "free"
          ? "免费"
          : facts.feeType === "paid"
            ? `收费${price ? `，参考 ¥${price}` : ""}`
            : `待确认${price ? `，参考 ¥${price}` : ""}`;
        rows.push(["门票", facts.feeNote ? `${feeText}；${facts.feeNote}` : feeText]);
        rows.push(["预约", facts.reservationNote ? `${facts.reservationLabel}；${facts.reservationNote}` : facts.reservationLabel]);
      } else {
        const price = item.price || item.minPrice;
        if (price) rows.push(["参考房价", `¥${price}`]);
      }
      if (address) rows.push(["地址", address]);
      if (phone) rows.push(["电话", phone]);
      return rows;
    }

    function poiModalHtml(item, remote = null, loading = true, error = "") {
      const guide = X.buildPoiGuide(item, remote || {});
      const photos = (remote?.photos?.length ? remote.photos : (Array.isArray(item.images) ? item.images : [item.image]))
        .filter(Boolean).slice(0, 8);
      const desc = String(item.desc || item.description || item.intro || "")
        .replace(/<br\s*\/?>/gi, "\n").replace(/<[^>]+>/g, " ").replace(/\s+/g, " ").trim();
      const faved = favorites.has(item.poiKey);
      const selected = selection.has(item.poiKey);
      const title = item.name || "地点详情";
      const score = X.recommendScore(item);
      const facts = X.poiFacts(item, remote || {});
      const scoreInfo = item.scoreInfo && typeof item.scoreInfo === "object" ? item.scoreInfo : null;
      const scoreLabels = { reputation: "口碑", fit: "适配度", value: "费用", completeness: "信息完整度" };
      const scoreHtml = scoreInfo?.components ? `
        <section class="xwy-score-panel">
          <div class="xwy-score-head"><h4>推荐分构成</h4><b>${Number(scoreInfo.total || score || 0).toFixed(1)}</b></div>
          <div class="xwy-score-bars">
            ${Object.entries(scoreLabels).map(([key, label]) => {
              const value = Number(scoreInfo.components?.[key] || 0);
              const weight = Math.round((scoreInfo.weights?.[key] || 0) * 100);
              return `<div class="xwy-score-row">
                <span>${label}<em>${weight}%</em></span>
                <i><b style="width:${Math.max(0, Math.min(100, value))}%"></b></i>
                <strong>${value.toFixed(0)}</strong>
              </div>`;
            }).join("")}
          </div>
          <small>${scoreInfo.source === "dify_rubric" ? "由 Dify 四项评分按权重汇总" : scoreInfo.source === "mixed" ? "Dify 已返回部分子分，缺失项使用本地信息完整度规则补齐" : "当前为本地透明估算；重新生成后将使用 Dify 口碑、适配度、费用和信息完整度评分"}</small>
        </section>` : "";

      const bookingBadges = item.domain === "sight" ? `
        <div class="xwy-poi-badges">
          <i class="${facts.feeType}">${facts.feeLabel}</i>
          <i class="${facts.reservationStatus}">${facts.reservationLabel}</i>
        </div>` : "";
      const hoursHtml = item.domain === "sight" ? `
        <section class="xwy-poi-hours ${facts.hoursStatus}${facts.hoursReferenceOnly ? " is-reference" : ""}">
          <h4>${facts.hoursStatus === "all_day" ? "全天开放" : facts.hoursStatus === "scheduled" ? "开放时间" : "开放时间待确认"}${facts.hoursReferenceOnly ? "（参考）" : ""}</h4>
          ${facts.openTime ? `<p>${X.esc(facts.openTime)}</p>` : "<p>当前数据源未返回可靠开放时间，出发前请通过官方渠道确认。</p>"}
          ${facts.lateEntry ? `<b class="xwy-late-entry">${X.esc(facts.lateEntry)}</b>` : ""}
          ${facts.hoursReferenceOnly ? `<b class="xwy-hours-ref">时间参考，需官方确认</b>` : ""}
        </section>` : "";

      const city = item.cityName || item.city || selection.trip().city || "";
      const verifyLinks = X.bookingLinks(item, city);
      const safeHttp = url => /^https?:\/\//i.test(String(url || ""));
      const sourceLinks = [
        facts.ticketSourceUrl && facts.feeType !== "unknown" && safeHttp(facts.ticketSourceUrl)
          ? { label: "门票信息来源", url: facts.ticketSourceUrl } : null,
        facts.reservationSourceUrl && facts.reservationStatus !== "unknown" && safeHttp(facts.reservationSourceUrl)
          ? { label: "预约信息来源", url: facts.reservationSourceUrl } : null,
      ].filter(Boolean);
      const verifyHtml = item.domain === "sight" ? `
        <section class="xwy-booking-verify">
          <h4>门票 / 预约核验</h4>
          <p>实时票价、优惠票和预约名额可能变化；当前未返回结构化票务字段时，请通过官方渠道或票务平台确认，不按“免费/无需预约”处理。</p>
          ${facts.bookingHints.length ? `<div class="xwy-poi-chips">${facts.bookingHints.map(h => `<i>${X.esc(h)}</i>`).join("")}</div>` : ""}
          ${sourceLinks.length ? `<div class="xwy-verify-links">${sourceLinks.map(l => `<a href="${X.esc(l.url)}" target="_blank" rel="noopener">${X.esc(l.label)} ↗</a>`).join("")}</div>` : ""}
          <div class="xwy-verify-links">
            ${verifyLinks.map(l => `<a href="${X.esc(l.url)}" target="_blank" rel="noopener">${X.esc(l.label)} ↗</a>`).join("")}
          </div>
        </section>` : "";

      const projectHtml = guide.projects.length ? `
        <div class="xwy-poi-subgrid">
          ${guide.projects.map(p => `<div class="xwy-poi-subcard">
            <b>${X.esc(p.name)}</b>
            ${p.type ? `<span>${X.esc(p.type)}</span>` : ""}
            ${p.tag?.length ? `<div class="xwy-poi-chips">${p.tag.slice(0, 6).map(t => `<i>${X.esc(t)}</i>`).join("")}</div>` : ""}
            ${p.address ? `<small>${X.esc(p.address)}</small>` : ""}
          </div>`).join("")}
        </div>` : `<p class="xwy-poi-empty">当前数据源未返回单独的内部项目、收费小项或子地点；是否有演出、套餐、游乐项目和票务以官方/现场信息为准。</p>`;

      return `<div class="xwy-poi-panel" role="dialog" aria-modal="true" aria-label="${X.esc(title)}详情">
        <button type="button" class="xwy-poi-close" data-poi-close aria-label="关闭详情">×</button>
        <div class="xwy-poi-hero">
          ${imageUrl({ ...item, image: photos[0] }) ? `<img src="${X.esc(imageUrl({ ...item, image: photos[0] }))}" alt="${X.esc(title)}">` : `<span>${X.esc(title.slice(0, 1))}</span>`}
          <div class="xwy-poi-hero-shade"></div>
          <div class="xwy-poi-hero-text">
            ${guide.category ? `<span>${X.esc(guide.category)}</span>` : ""}
            <h3>${X.esc(title)}</h3>
            ${score !== null ? `<b>推荐指数 ${score.toFixed(1)}</b>` : ""}
          </div>
        </div>
        <div class="xwy-poi-body">
          ${loading ? '<div class="xwy-poi-loading">正在补充真实标签、菜品和照片…</div>' : ""}
          ${error ? `<div class="xwy-poi-notice">${X.esc(error)}</div>` : ""}
          ${bookingBadges}
          ${hoursHtml}
          ${verifyHtml}
          ${scoreHtml}

          <section>
            <h4>${item.domain === "food" ? "可以吃什么" : "可以玩什么 / 看什么"}</h4>
            <p>${X.esc(guide.summary)}</p>
            ${guide.tags.length ? `<div class="xwy-poi-chips">${guide.tags.map(t => `<i>${X.esc(t)}</i>`).join("")}</div>` : ""}
          </section>

          ${item.domain === "sight" ? `<section>
            <h4>内部项目 / 子地点</h4>
            ${projectHtml}
          </section>` : ""}

          ${guide.events.length ? `<section>
            <h4>活动与场次</h4>
            <div class="xwy-poi-subgrid">${guide.events.map(p => `<div class="xwy-poi-subcard"><b>${X.esc(p.name)}</b>${p.type ? `<span>${X.esc(p.type)}</span>` : ""}</div>`).join("")}</div>
          </section>` : ""}

          ${desc ? `<section><h4>地点介绍</h4><p class="xwy-poi-desc">${X.esc(desc)}</p></section>` : ""}
          ${item.amenities ? `<section><h4>配套与服务</h4><p>${X.esc(String(item.amenities).replace(/\s+/g, "、"))}</p></section>` : ""}

          <section>
            <h4>实用信息</h4>
            <dl class="xwy-poi-info">
              ${poiInfoRows(item, remote || {}).map(([k, v]) => `<div><dt>${X.esc(k)}</dt><dd>${X.esc(v)}</dd></div>`).join("")}
            </dl>
          </section>

          ${photos.length > 1 ? `<section>
            <h4>更多图片</h4>
            <div class="xwy-poi-photos">${photos.slice(1).map(u => `<img loading="lazy" src="${X.esc(imageUrl({ ...item, image: u }))}" alt="${X.esc(title)}图片">`).join("")}</div>
          </section>` : ""}

          <div class="xwy-poi-actions">
            <button type="button" class="xwy-mini${faved ? " primary" : ""}" data-poi-fav>${faved ? "已收藏 ♥" : "收藏 ♡"}</button>
            <button type="button" class="xwy-mini primary" data-poi-select>${selected ? "已加入本次 ✓" : "加入本次规划"}</button>
            ${item.bookingUrl ? `<a class="xwy-mini" href="${X.esc(item.bookingUrl)}" target="_blank" rel="noopener">预订/查看来源</a>` : ""}
          </div>
        </div>
      </div>`;
    }

    function closePoiModal() {
      const overlay = document.querySelector(".xwy-poi-overlay");
      if (!overlay) return;
      if (overlay._keyHandler) document.removeEventListener("keydown", overlay._keyHandler);
      overlay.remove();
      document.body.classList.remove("xwy-poi-open");
    }

    function openLegacyDetail(key) {
      const item = findAnyItem(key);
      if (!item?.poiKey) return;
      closePoiModal();

      const overlay = document.createElement("div");
      overlay.className = "xwy-poi-overlay";
      overlay.innerHTML = poiModalHtml(item, null, true);
      overlay.addEventListener("click", event => {
        if (event.target === overlay || event.target.closest("[data-poi-close]")) closePoiModal();
      });
      overlay._keyHandler = event => { if (event.key === "Escape") closePoiModal(); };
      document.addEventListener("keydown", overlay._keyHandler);

      const refreshActions = () => {
        const favBtn = overlay.querySelector("[data-poi-fav]");
        const selBtn = overlay.querySelector("[data-poi-select]");
        if (favBtn) {
          const faved = favorites.has(key);
          favBtn.textContent = faved ? "已收藏 ♥" : "收藏 ♡";
          favBtn.classList.toggle("primary", faved);
        }
        if (selBtn) {
          const selected = selection.has(key);
          selBtn.textContent = selected ? "已加入本次 ✓" : "加入本次规划";
          selBtn.classList.toggle("primary", true);
        }
      };
      overlay.querySelector("[data-poi-fav]")?.addEventListener("click", () => {
        const current = findAnyItem(key);
        favorites.has(key) ? favorites.remove(key) : favorites.upsert(current);
        render(); refreshActions();
      });
      overlay.querySelector("[data-poi-select]")?.addEventListener("click", () => {
        const current = findAnyItem(key);
        if (!current?.name) return flashError("地点数据缺失，请重新生成候选后再加入。");
        selection.has(key) ? removeSelected(key) : selection.add(current);
        render(); refreshActions();
      });

      document.body.appendChild(overlay);
      document.body.classList.add("xwy-poi-open");
      setTimeout(() => overlay.classList.add("xwy-anim-done"), 520);

      if (!String(item.amapId || "").startsWith("B") && !key.includes(":amap:")) {
        overlay.querySelector(".xwy-poi-loading")?.remove();
        return;
      }
      const amapId = item.amapId || (key.includes(":amap:") ? key.split(":amap:")[1] : "");
      fetch(`/api/travel/poi-detail?poiKey=${encodeURIComponent(key)}&amapId=${encodeURIComponent(amapId)}`, { cache: "no-store" })
        .then(res => res.json().then(data => ({ ok: res.ok, data })))
        .then(({ ok, data }) => {
          if (!document.body.contains(overlay)) return;
          const panel = overlay.querySelector(".xwy-poi-panel");
          if (!panel) return;
          panel.innerHTML = poiModalHtml(item, ok ? data : null, false, ok ? "" : (data.message || "实时详情暂时不可用，以下为卡片已有信息。"));
          panel.querySelector("[data-poi-close]")?.addEventListener("click", closePoiModal);
          panel.querySelector("[data-poi-fav]")?.addEventListener("click", () => {
            const current = findAnyItem(key);
            favorites.has(key) ? favorites.remove(key) : favorites.upsert(current);
            render(); refreshActions();
          });
          panel.querySelector("[data-poi-select]")?.addEventListener("click", () => {
            const current = findAnyItem(key);
            selection.has(key) ? removeSelected(key) : selection.add(current);
            render(); refreshActions();
          });
        })
        .catch(() => {
          const panel = overlay.querySelector(".xwy-poi-panel");
          if (!panel) return;
          panel.innerHTML = poiModalHtml(item, null, false, "网络异常，以下为卡片已有信息。");
          panel.querySelector("[data-poi-close]")?.addEventListener("click", closePoiModal);
        });
    }

    function localDateText(date = new Date()) {
      return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}-${String(date.getDate()).padStart(2, "0")}`;
    }

    function planningStartDate(trip = {}) {
      const todayText = localDateText();
      const dateText = String(trip.startDate || "").slice(0, 10);
      const validFuture = /^\d{4}-\d{2}-\d{2}$/.test(dateText) && dateText > todayText;
      // solver 当天 09:00 后不再接受当日开始；过期日期更会直接 PAST_DATE。
      const validToday = dateText === todayText && new Date().getHours() < 9;
      if (validFuture || validToday) return dateText;
      return localDateText(new Date(Date.now() + 86400000));
    }

    function friendlyPlanError(data, status) {
      const payload = data && typeof data === "object" ? data : {};
      const codes = Array.isArray(payload.details)
        ? payload.details.map(detail => typeof detail === "string" ? detail : detail?.code).filter(Boolean)
        : [];
      if (codes.includes("PAST_DATE") || codes.includes("START_TIME_PASSED")) {
        return "出发日期已过或当天可规划时间已结束，请把日期改成明天或更晚后重试。";
      }
      if (payload.error === "LODGING_PLANNING_DISABLED") {
        return payload.message || "住宿跨日排程尚未接入当前求解器；请先移除酒店，生成景点/美食路线。";
      }
      if (payload.error === "NO_ACTIVITY_POIS") {
        return "请至少选择一个景点或餐厅；酒店是住宿锚点，不能单独生成活动路线。";
      }
      if (payload.error === "START_INVALID") return "请补全出发地名称和有效坐标。";
      if (payload.error === "DAILY_SIGHT_LIMIT_EXCEEDED" || payload.error === "DAILY_QUOTA_NOT_MET") {
        return payload.message || "每日需包含午餐、晚餐和 2–3 个景点，请调整后重试。";
      }
      if (payload.error === "POI_LOCATION_MISSING") return payload.message || "有地点缺少坐标，暂时不能计算路线。";
      return payload.message || payload.error || `创建规划失败（HTTP ${status}）。`;
    }

    function buildRequest() {
      const trip = selection.trip();
      const startDate = planningStartDate(trip);
      if (startDate !== trip.startDate) selection.updateTrip({ startDate });
      const profile = X.normalizeProfile(trip);
      const startCoord = X.num(trip.startLng) !== null && X.num(trip.startLat) !== null
        ? [X.num(trip.startLng), X.num(trip.startLat)]
        : null;
      const autoAdditions = X.autoFillPlan({
        selected: selection.list(),
        candidates: [
          ...(state.domains.sight || []),
          ...(state.domains.food || []),
        ],
        dayCount: trip.dayCount,
        profile,
        dismissedIds: readAutoDismissed(),
        anchor: startCoord,
      });
      autoAdditions.forEach(({ item, autoReason }) => {
        if (!selection.has(item.poiKey)) {
          selection.add(item, { autoFilled: true, autoReason });
        }
      });

      const selected = selection.list();
      const items = selected.map(s => findSnapshot(s.poiKey) || s);
      const dayCount = Math.max(1, Math.min(3, Number(trip.dayCount) || 1));
      const activityItems = items.filter(i => i.domain !== "hotel" && i.kind !== "hotel");
      const sightCount = activityItems.filter(i => (i.domain || i.kind) === "sight").length;
      const foodCount = activityItems.filter(i =>
        (i.domain || i.kind) === "food" && X.isLunchDinnerCandidate(i)
      ).length;
      if (sightCount > dayCount * 3) {
        throw new Error(`每日景点最多 3 个；${dayCount} 天最多 ${dayCount * 3} 个，当前有 ${sightCount} 个。请减少景点或增加天数。`);
      }
      if (foodCount < dayCount * 2 || sightCount < dayCount * 2) {
        const missing = [];
        if (foodCount < dayCount * 2) missing.push(`${dayCount * 2 - foodCount} 个午餐/晚餐`);
        if (sightCount < dayCount * 2) missing.push(`${dayCount * 2 - sightCount} 个景点`);
        throw new Error(`候选地点不足，无法满足每日午餐、晚餐和 2–3 个景点；还缺：${missing.join("、")}。请手动补点后再生成。`);
      }
      const selections = {};
      selected.forEach(s => { selections[s.poiKey] = s; });
      const body = {
        ...trip,
        ...profile,
        startDate,
        dayCount,
        balanceDays: true,
        enforceDailyRules: true,
        dailyQuotas: { meals: 2, minSights: 2, maxSights: 3 },
        items,
        selections,
        customerProfile: profile,
        autoFilledKeys: autoAdditions.map(x => x.item.poiKey),
      };
      return body;
    }

    function ownerStore() { return readJSON(storage, OWNER_KEY, {}); }
    function saveOwner(pid, token) {
      const all = ownerStore(); all[pid] = token; writeJSON(storage, OWNER_KEY, all);
    }

    async function generate() {
      if (state.generating) return;
      state.error = "";
      state.generating = true;
      state.plan = null;
      setView("result");
      const controller = new AbortController();
      const requestTimeout = setTimeout(() => controller.abort(new Error("请求超时，请检查网络后重试。")), 120000);
      try {
        const body = buildRequest();
        state.lastRequestBody = body;
        state.lastRequestItems = body.items.filter(i => i.domain !== "hotel").map(i => {
          const s = body.selections[i.poiKey] || {};
          return { ...i, ...s };
        });
        const res = await fetch("/api/travel/plans", {
          method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
          signal: controller.signal,
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) {
          state.plan = { planningStatus: "failed", retryable: true, failureMessage: friendlyPlanError(data, res.status) };
          state.generating = false; render(); return;
        }
        saveOwner(data.planId, data.ownerToken);
        pollPlan(data.planId, data.ownerToken);
      } catch (err) {
        stopPolling();
        state.generating = false;
        state.plan = { planningStatus: "failed", retryable: true, failureMessage: describePlanNetworkError(err, typeof navigator !== "undefined" ? navigator.onLine : true) };
        render();
      } finally {
        clearTimeout(requestTimeout);
      }
    }

    function stopPolling() {
      if (state.pollTimer) {
        clearTimeout(state.pollTimer);
        state.pollTimer = null;
      }
    }

    async function pollPlan(pid, token) {
      stopPolling();
      const startedAt = Date.now();
      const maxWaitMs = 5 * 60 * 1000;
      let transientErrors = 0;
      const tick = async () => {
        let result = null;
        try {
          const res = await fetch(`/solver/plan/${pid}`, { headers: { "X-Plan-Owner": token }, cache: "no-store" });
          // solver 在排队/矩阵计算期间可能还没有 result.json；404 是“尚未完成”，不是创建失败。
          if (res.status === 404) {
            if (Date.now() - startedAt > maxWaitMs) throw new Error("求解超时，请稍后在本次清单中重试。");
            state.pollTimer = setTimeout(tick, 1500);
            return;
          }
          if (res.status === 403) throw new Error("方案归属校验失败，请重新生成。");
          if (!res.ok) throw new Error(`方案查询失败（${res.status}）`);
          result = await res.json();
        } catch (err) {
          // 只对网络/状态查询错误做有限重试；渲染异常不能靠重复请求恢复。
          transientErrors += 1;
          if (transientErrors < 4 && Date.now() - startedAt <= maxWaitMs) {
            state.pollTimer = setTimeout(tick, 2500);
            return;
          }
          stopPolling();
          state.generating = false;
          state.plan = { planningStatus: "failed", retryable: true, failureMessage: describePlanNetworkError(err, typeof navigator !== "undefined" ? navigator.onLine : true) };
          render();
          return;
        }

        transientErrors = 0;
        if (["feasible", "infeasible", "indeterminate", "failed", "cancelled"].includes(result.planningStatus)) {
          stopPolling();
          state.generating = false;
          state.plan = result;
          try {
            render();
          } catch (renderErr) {
            console.error("[xwy] 规划结果渲染失败", renderErr, result);
            state.plan = {
              ...result,
              planningStatus: "failed",
              failureMessage: `行程已生成，但结果卡片渲染失败：${renderErr?.message || renderErr}。请返回修改后重试。`,
            };
            try {
              render();
            } catch (_) {
              if (root) {
                root.innerHTML = `<div class="xwy-empty">
                  <b>结果页面渲染异常</b>
                  <p>${X.esc(renderErr?.message || String(renderErr))}</p>
                  <button type="button" class="xwy-mini primary" data-view="candidates">返回修改选择</button>
                </div>`;
              }
            }
          }
          if (state.plan === result && isMappableResult(result)) {
            try { showResultMap(); } catch (mapErr) { console.error("[xwy] 结果地图展示失败", mapErr); }
          }
          return;
        }
        if (Date.now() - startedAt > maxWaitMs) {
          stopPolling();
          state.generating = false;
          state.plan = { planningStatus: "failed", retryable: true, failureMessage: "求解超时，请稍后在本次清单中重试。" };
          render();
          return;
        }
        state.pollTimer = setTimeout(tick, 1500);
      };
      tick();
    }

    function stopFromItem(item, timeSlot = "") {
      const lng = num(item.lng);
      const lat = num(item.lat);
      if (lng === null || lat === null) return null;
      const type = item.domain === "food" ? "美食" : item.domain === "hotel" ? "住宿" : "景点";
      return {
        poiKey: item.poiKey,
        name: item.name || "未命名地点",
        type,
        location: [lng, lat],
        time_slot: timeSlot,
        address: item.address || "",
        photos: item.image ? [{ url: item.image }] : [],
      };
    }

    function buildMapPlan(items, scope = "selected") {
      const stops = (items || []).map(i => stopFromItem(i, i.timeSlot || "")).filter(Boolean);
      const mapPlan = {
        trip_summary: {
          destination_city: selection.trip().city,
          origin_city: selection.trip().startName,
          map_scope: scope,
        },
        sights: stops.filter(s => s.type === "景点"),
        foods: stops.filter(s => s.type === "美食"),
        hotels: stops.filter(s => s.type === "住宿"),
        days: [{ day: 1, date: selection.trip().startDate || "", stops }],
      };
      mapPlan.__xwyScope = true;
      mapPlan.__xwyScopeName = scope;
      return mapPlan;
    }

    function publishFavoritesScope() {
      if (document.body.classList.contains("xwy-map-active")) return window.__xwyMapPlan || null;
      if (state.view === "result" && isMappableResult(state.plan)) return window.__xwyMapPlan || null;
      const items = favorites.list().map(r => r.snapshot || { ...r, domain: r.domain, name: r.name });
      const mapPlan = buildMapPlan(items, "favorites_library");
      state.favoriteMapPlan = mapPlan;
      // 即使地图区块当前隐藏，也提前锁定数据源，防止旧 dpRestore/dpBootGlobe 回退到 Dify 全量卡片。
      window.__xwyMapPlan = mapPlan;
      return mapPlan;
    }

    function openMapItems(items, options = {}) {
      const scope = options.scope || "selected";
      const mapPlan = buildMapPlan(items, scope);
      if (!mapPlan.days[0].stops.length && !options.allowEmpty) {
        if (!options.silent) flashError("这些地点缺少坐标，暂时不能在地图上显示。");
        return null;
      }
      state.mapPlan = mapPlan;
      window.__xwyMapPlan = mapPlan;
      document.body.classList.add("xwy-map-active");
      if (options.result) document.body.classList.add("xwy-result");
      const mapSection = document.getElementById("dpMapSection");
      if (mapSection) mapSection.style.display = "";
      const boot = window.__xwyBootGlobe || state.originalBootGlobe || window.dpBootGlobe;
      setTimeout(() => {
        if (typeof boot === "function") boot(mapPlan);
        else flashError("地图模块还没准备好，请刷新页面后重试。");
        if (options.scroll !== false) mapSection?.scrollIntoView({ behavior: "smooth", block: "start" });
      }, 160);
    }

    function openFilteredMap() {
      openMapItems(favoritesListFiltered(), { scope: "filtered_favorites" });
    }

    function openSelectionMap(options = {}) {
      const items = selection.list()
        .filter(s => s.domain !== "hotel")
        .map(s => findSnapshot(s.poiKey) || s);
      openMapItems(items, { scope: "current_selection", ...options });
    }

    function showResultMap() {
      const result = state.plan;
      if (!result) return;
      const names = {};
      selection.list().forEach(s => { names[s.poiKey] = s; });
      const items = [];
      const days = (result.days || []).map((day, di) => ({
        day: di + 1,
        date: day.date,
        stops: (day.items || []).map(it => {
          const snap = findSnapshot(it.poiId) || {};
          const sel = names[it.poiId] || {};
          const merged = {
            ...snap, ...sel,
            poiKey: it.poiId || snap.poiKey,
            domain: it.kind === "hotel" ? "hotel" : (snap.domain || sel.domain || "sight"),
          };
          const timeSlot = `${X.hhmm(it.effectiveArriveSec || it.arriveAtSec)}-${X.hhmm(it.leaveAtSec)}`;
          items.push({ ...merged, timeSlot });
          return stopFromItem(merged, timeSlot);
        }).filter(Boolean),
      }));
      openMapItems(items, { scope: "solver_result", result: true });
      // 保留按天结构，供旧地图右侧 Day 切换使用。
      if (state.mapPlan) state.mapPlan.days = days;
    }

    function commandContext() {
      const selected = selection.list().map(s => ({ ...(findSnapshot(s.poiKey) || {}), ...s }));
      const scheduled = [];
      const days = (state.plan?.days || []).map((day, di) => {
        const items = (day.items || [])
          .filter(it => it.poiId && it.poiId !== "__start__" && it.kind !== "hotel")
          .map(it => {
            const merged = { ...resultPoiInfo(it), dayIndex: di, scheduledDayIndex: di };
            scheduled.push(merged);
            return merged;
          });
        return { dayIndex: di, items };
      });
      return {
        items: [...selected, ...scheduled],
        selected,
        days,
        candidates: [
          ...(state.domains.food || []),
          ...(state.domains.sight || []),
        ],
      };
    }

    async function onCommandSubmit(event) {
      event.preventDefault();
      if (state.generating) return;
      const form = event.target.closest?.("[data-command-form]") || event.target;
      const input = form?.elements?.command;
      const command = input?.value || "";
      const context = commandContext();
      let action = null;
      try {
        const resp = await fetch("/api/travel/patch", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ text: command, context }),
        });
        const patchResult = await resp.json();
        action = patchResult.action || X.parseTravelCommand(command, context);
      } catch {
        action = X.parseTravelCommand(command, context);
      }
      state.commandMessage = action.message;
      if (!action.shouldRegenerate) {
        render();
        return;
      }

      if (action.type === "remove" && action.poiId) {
        removeSelected(action.poiId);
      }
      if (action.type === "stay_override" && action.poiId) {
        selection.update(action.poiId, { stayMin: action.stayMin });
      }
      if (action.type === "replace_meal") {
        if (action.removePoiId) removeSelected(action.removePoiId);
        if (action.addPoi?.poiKey && !selection.has(action.addPoi.poiKey)) {
          selection.add(action.addPoi);
        }
      }
      if (input) input.value = "";
      state.view = "result";
      render();
      await generate();
    }

    function syncMapIfActive() {
      if (!document.body.classList.contains("xwy-map-active") || state.generating) return;
      if (state.view === "favorites") openMapItems(favoritesListFiltered(), { scroll: false, scope: "filtered_favorites", silent: true, allowEmpty: true });
      if (state.view === "selection") openSelectionMap({ silent: true, allowEmpty: true });
    }

    function bindCardTilt(scope) {
      if (!scope || scope.dataset.xwyTiltBound) return;
      scope.dataset.xwyTiltBound = "1";
      if (!window.matchMedia?.("(hover: hover) and (pointer: fine)").matches) return;
      let raf = 0;
      let current = null;
      const reset = card => {
        if (!card) return;
        card.classList.remove("tilting");
        card.style.transform = "";
      };
      scope.addEventListener("pointermove", event => {
        const card = event.target.closest?.(".xwy-card");
        if (!card) return;
        if (current && current !== card) reset(current);
        current = card;
        const rect = card.getBoundingClientRect();
        const px = (event.clientX - rect.left) / rect.width - 0.5;
        const py = (event.clientY - rect.top) / rect.height - 0.5;
        card.style.setProperty("--mx", `${((px + 0.5) * 100).toFixed(1)}%`);
        card.style.setProperty("--my", `${((py + 0.5) * 100).toFixed(1)}%`);
        if (raf) return;
        raf = requestAnimationFrame(() => {
          raf = 0;
          if (!card.isConnected) return;
          card.classList.add("tilting");
          card.style.transform = `perspective(900px) rotateX(${(-py * 10).toFixed(2)}deg) rotateY(${(px * 13).toFixed(2)}deg) translate3d(${(px * 5).toFixed(2)}px,${(py * 4 - 4).toFixed(2)}px,0) scale(1.025)`;
        });
      });
      scope.addEventListener("pointerout", event => {
        const card = event.target.closest?.(".xwy-card");
        if (card && (!event.relatedTarget || !card.contains(event.relatedTarget))) {
          if (current === card) current = null;
          reset(card);
        }
      });
    }

    function setLegacyField(id, value) {
      const el = document.getElementById(id);
      if (!el || value === undefined || value === null || value === "") return;
      el.value = value;
    }

    function syncLegacyTripForm(patch = {}) {
      const trip = { ...selection.trip(), ...patch };
      setLegacyField("origin", trip.originCity);
      setLegacyField("destination", trip.city);
      setLegacyField("date", trip.startDate);
      setLegacyField("days", trip.dayCount);
    }

    function extractTripBriefs(outputs) {
      const text = String(outputs?.itinerary_text || "");
      if (!text) return { weather: [], transport: [] };
      const sentences = text
        .split(/[\n。；;]/)
        .map(s => s.replace(/^[#\-\*\d\.\s]+/, "").trim())
        .filter(s => s.length >= 6 && s.length <= 220);
      const weather = [...new Set(sentences.filter(s =>
        /天气|气温|降水|降雨|下雨|阵雨|晴|多云|阴|雪|带伞|外套/.test(s)
      ))].slice(-3);
      const transport = [...new Set(sentences.filter(s =>
        /车次|航班|火车|高铁|动车|机票|车票|自驾|过路费|出发|返程/.test(s)
        && !/总花费|花费约|费用估算|预算估算|人均.*(?:花费|消费|预算)/.test(s)
      ))].slice(0, 4);
      return { weather, transport };
    }

    // 天气图标（复用 legacy wx 样式的 SVG 映射，v2 独立副本）
    const WX_ICONS = {
      sun: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"><circle cx="12" cy="12" r="4.2"/><path d="M12 2.6v2.2M12 19.2v2.2M2.6 12h2.2M19.2 12h2.2M5.4 5.4l1.6 1.6M17 17l1.6 1.6M18.6 5.4L17 7M7 17l-1.6 1.6"/></svg>',
      cloud: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M7 18h9.5a3.5 3.5 0 0 0 .3-7 5 5 0 0 0-9.6-1.2A3.6 3.6 0 0 0 7 18Z"/></svg>',
      overcast: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M6 15.5h9.5a3.2 3.2 0 0 0 .3-6.4 4.6 4.6 0 0 0-8.8-1A3.3 3.3 0 0 0 6 15.5Z"/><path d="M4.5 19h13"/></svg>',
      rain: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M7 14.5h9.3a3.3 3.3 0 0 0 .2-6.5 4.8 4.8 0 0 0-9.1-1.1A3.4 3.4 0 0 0 7 14.5Z"/><path d="M9 17.6l-.9 3M13 17.6l-.9 3M17 17.6l-.9 3"/></svg>',
      shower: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M7 13.8h9.3a3.3 3.3 0 0 0 .2-6.5 4.8 4.8 0 0 0-9.1-1.1A3.4 3.4 0 0 0 7 13.8Z"/><path d="M8.5 17l-1 2.2M12.5 17l-1 2.2M16.5 17l-1 2.2"/></svg>',
      storm: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M7 13.5h9.3a3.3 3.3 0 0 0 .2-6.5 4.8 4.8 0 0 0-9.1-1.1A3.4 3.4 0 0 0 7 13.5Z"/><path d="M13 15.5l-2.2 3.2h2.6l-1.4 3"/></svg>',
      snow: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"><path d="M12 3v18M4.2 7.5l15.6 9M19.8 7.5l-15.6 9"/><path d="M9.4 4.6L12 6.4l2.6-1.8M9.4 19.4L12 17.6l2.6 1.8"/></svg>',
      fog: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"><path d="M4 9h11M7 12.5h13M4 16h9M8 19.5h12"/></svg>',
      wind: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M3 8h9.5a2.8 2.8 0 1 0-2.8-2.8"/><path d="M3 12.5h13.5a2.8 2.8 0 1 1-2.8 2.8"/><path d="M3 17h7"/></svg>'
    };
    function wxIconKey(text) {
      const t = String(text || "");
      if (/雷/.test(t)) return "storm";
      if (/雪|冰雹/.test(t)) return "snow";
      if (/暴雨|大雨|中雨/.test(t)) return "rain";
      if (/阵雨|小雨|雨/.test(t)) return "shower";
      if (/雾|霾|沙|尘/.test(t)) return "fog";
      if (/风/.test(t)) return "wind";
      if (/阴/.test(t)) return "overcast";
      if (/多云|少云/.test(t)) return "cloud";
      if (/晴/.test(t)) return "sun";
      return "cloud";
    }
    function wxIcon(text) {
      const key = wxIconKey(text);
      return `<span class="wx-icon wx-icon-${key}" aria-hidden="true">${WX_ICONS[key]}</span>`;
    }
    function wxLevelClass(level) {
      if (level === "极佳" || level === "适合" || level === "很好" || level === "较可能") return "wx-j-good";
      if (level === "一般" || level === "尚可") return "wx-j-mid";
      if (level === "不适合" || level === "较难") return "wx-j-bad";
      return "wx-j-na";
    }
    function wxBadge(label, item) {
      if (!item) return "";
      const lv = item.level || "—";
      const sc = Number.isFinite(Number(item.score)) && Number(item.score) > 0 ? ` <b>${Number(item.score)}</b>` : "";
      return `<span class="wx-j ${wxLevelClass(lv)}">${esc(label)} ${esc(lv)}${sc}</span>`;
    }
    function wxDayCardHtml(d) {
      const trips = [wxBadge("观星", d.stargazing), wxBadge("日出", d.sunrise_view)];
      if (d.snow_mountain && d.snow_mountain.applicable) trips.push(wxBadge("日照金山", d.snow_mountain));
      const reasons = [].concat((d.stargazing && d.stargazing.reasons) || [], (d.sunrise_view && d.sunrise_view.reasons) || []).slice(0, 3);
      const detailBits = [
        d.cloud ? `<span>云量 ${esc(d.cloud)}%</span>` : "",
        d.pop ? `<span>降水 ${esc(d.pop)}%</span>` : "",
        d.vis ? `<span>能见度 ${esc(d.vis)}km</span>` : "",
        d.wind ? `<span>${esc(d.wind)}</span>` : "",
        d.sunrise ? `<span>日出 ${esc(d.sunrise)}</span>` : "",
        d.sunset ? `<span>日落 ${esc(d.sunset)}</span>` : "",
        d.moon_phase ? `<span>月相 ${esc(d.moon_phase)}</span>` : ""
      ].filter(Boolean).join("");
      const more = (detailBits || reasons.length)
        ? `<details class="wx-more"><summary>更多气象详情</summary>`
          + (detailBits ? `<div class="wx-chips">${detailBits}</div>` : "")
          + (reasons.length ? `<ul class="wx-reasons">${reasons.map(r => `<li>${esc(r)}</li>`).join("")}</ul>` : "")
          + `</details>`
        : "";
      const cond = [d.text_day, d.text_night && d.text_night !== d.text_day ? d.text_night : ""].filter(Boolean).join(" / ");
      return `<article class="wx-day dp-skin">
        <div class="wx-day-top"><span class="wx-date">${esc(d.date || "")}</span><span class="wx-week">${esc(d.weekday || "")}</span></div>
        <div class="wx-line"><p class="wx-cond">${wxIcon(d.text_day || "")}<span>${esc(cond || "—")}</span></p><div class="wx-temp">${esc(d.temp_min || "—")}~${esc(d.temp_max || "—")}<small>℃</small></div></div>
        <div class="wx-judge">${trips.join("")}</div>
        ${(d.tips && d.tips.length) ? `<div class="wx-tips">${d.tips.map(t => `<span>${esc(t)}</span>`).join("")}</div>` : ""}
        ${more}
      </article>`;
    }

    function weatherCardHtml() {
      const w = state.weather;
      if (!w || !w.available) return "";
      const verdict = w.trip_verdict || {};
      const days = Array.isArray(w.days) ? w.days : [];
      const advice = (w.advice_compact && w.advice_compact.length) ? w.advice_compact : (w.advice || []);
      const rec = w.recommendation || {};
      const recHtml = (rec.available && Array.isArray(rec.best) && rec.best.length)
        ? `<div class="wx-rec"><h4>推荐出行日期 · ${esc(rec.window || "")}</h4><div class="wx-rec-list">${rec.best.map(b =>
            `<span class="wx-rec-item"><b>${esc(b.date)}</b> ${esc(b.weekday || "")} · ${esc(b.text_day || "")} ${esc(b.temp_min || "")}~${esc(b.temp_max || "")}℃ · 观星${esc(b.stargazing || "")} / 日出${esc(b.sunrise_view || "")}</span>`
          ).join("")}</div></div>`
        : "";
      return `<section class="wx-section lg-glass xwy-weather">
        <div class="wx-head"><div><p class="wx-kicker">WEATHER · ${esc(w.location || "")}</p><h2>天气与观星 / 日出条件</h2></div>
        <span class="wx-verdict-badge wx-level-${esc(verdict.level || "未知")}">${esc(verdict.level || "未知")}</span></div>
        ${verdict.summary ? `<p class="wx-summary">${esc(verdict.summary)}</p>` : ""}
        ${w.window_only ? `<div class="wx-window-note">行程日期还没进入可查预报范围，下面是当前窗口的天气（作为参考，不代表行程当天）。</div>` : ""}
        ${days.length ? `<div class="wx-days">${days.map(wxDayCardHtml).join("")}</div>` : ""}
        ${recHtml}
        ${advice.length ? `<div class="wx-advice"><h4>出行建议</h4><ul>${advice.map(a => `<li>${esc(a)}</li>`).join("")}</ul></div>` : ""}
        <p class="wx-summary" style="font-size:11px;opacity:.55;margin-top:12px">天气数据来自和风天气；观星 / 日出评分为按云量、降水概率、能见度、月相计算的参考值。</p>
      </section>`;
    }

    function renderTripBriefs(outputs) {
      const box = document.getElementById("xwyTripBriefs");
      if (!box) return;
      const briefs = extractTripBriefs(outputs);
      const summary = outputs?.display_plan?.trip_summary || outputs?.trip_summary || {};
      const oldStart = String(summary.date_range || "").split(/至|~|—/)[0].trim();
      const currentStart = selection.trip().startDate;
      const cityKey = value => String(value || "").replace(/市$|地区$|自治州$|傣族.*$|白族.*$|彝族.*$/, "").trim();
      const oldCity = cityKey(outputs?.destination_city || outputs?.city || summary.destination_city || summary.city);
      const currentCity = cityKey(selection.trip().city);
      const cityChanged = oldCity && currentCity && oldCity !== currentCity
        && !oldCity.includes(currentCity) && !currentCity.includes(oldCity);
      const dateChanged = Boolean(oldStart && currentStart && oldStart !== currentStart);
      const blocks = [];
      if (cityChanged || dateChanged) {
        const reason = cityChanged
          ? `城市已从 ${X.esc(oldCity)} 切换到 ${X.esc(currentCity)}`
          : `日期已从 ${X.esc(summary.date_range || oldStart)} 调整为 ${X.esc(currentStart)}`;
        blocks.push(`<div class="xwy-brief is-warning"><b>旧方案未同步</b>${reason}。天气、总结和候选地点仍是上一次工作流结果；点击「生成候选与旅行方案」后会按当前信息重新获取，下方车次查询可单独使用。</div>`);
        box.innerHTML = blocks.join("");
        box.hidden = false;
        return;
      }
      if (briefs.weather.length) {
        blocks.push(`<div class="xwy-brief"><b>天气提示</b>${briefs.weather.map(X.esc).join("<br>")}</div>`);
      }
      if (briefs.transport.length) {
        blocks.push(`<div class="xwy-brief is-transport"><b>交通/车票提示</b>${briefs.transport.map(X.esc).join("<br>")}</div>`);
      }
      box.innerHTML = blocks.join("");
      box.hidden = !blocks.length;
    }

    function formatDateOffset(dateText, offsetDays) {
      const match = String(dateText || "").match(/^(\d{4})-(\d{2})-(\d{2})$/);
      if (!match) return dateText;
      const d = new Date(Number(match[1]), Number(match[2]) - 1, Number(match[3]));
      d.setDate(d.getDate() + offsetDays);
      const mm = String(d.getMonth() + 1).padStart(2, "0");
      const dd = String(d.getDate()).padStart(2, "0");
      return `${d.getFullYear()}-${mm}-${dd}`;
    }

    function railQueriesFromForm() {
      const origin = document.querySelector("#origin")?.value.trim() || selection.trip().originCity;
      const destination = document.querySelector("#destination")?.value.trim() || selection.trip().city;
      const startDate = document.querySelector("#date")?.value || selection.trip().startDate;
      const days = Math.max(1, Number(document.querySelector("#days")?.value || selection.trip().dayCount || 1));
      const scope = document.querySelector("#transportScope")?.value || "往返";
      const returnDate = formatDateOffset(startDate, days - 1);
      if (scope === "去程") return [{ label: "去程", origin, destination, date: startDate }];
      if (scope === "返程") return [{ label: "返程", origin: destination, destination: origin, date: returnDate }];
      return [
        { label: "去程", origin, destination, date: startDate },
        { label: "返程", origin: destination, destination: origin, date: returnDate },
      ];
    }

    function safeHttpUrl(url) {
      const value = String(url || "");
      return /^https?:\/\//i.test(value) ? X.esc(value) : "";
    }

    function transportCardHtml(item, index, group) {
      const price = item.price === null
        ? `<span class="dp-tk-price xwy-tk-muted">${X.esc(item.priceText || "以平台为准")}</span>`
        : `<span class="dp-tk-price"><small>¥</small>${X.esc(X.transportPriceText(item.price))}<small>起</small></span>`;
      const chipData = [
        item.date ? { label: item.date, value: "" } : null,
        ...(item.chips || []),
      ].filter(Boolean);
      const chips = chipData.map(chip =>
        `<span class="dp-tk-chip">${X.esc(chip.label)}${chip.value ? `<b>${X.esc(chip.value)}</b>` : ""}</span>`
      ).join("") || `<span class="dp-tk-chip none">${X.esc(item.source || "实时班次")}</span>`;
      const bookingUrl = safeHttpUrl(item.bookingUrl);
      return `<article class="dp-ticket dp-skin ${item.mode === "飞机" || group.mode === "飞机" ? "is-flight" : "is-train"}" style="--i:${index}">
        <div class="dp-tk-top">
          <span class="dp-tk-lane">${String(index + 1).padStart(2, "0")}</span>
          <span class="dp-tk-no">${X.esc(item.no)}</span>
          ${item.kind ? `<span class="dp-tk-type">${X.esc(item.kind)}</span>` : ""}
        </div>
        <div class="dp-tk-route">
          <div class="dp-tk-end"><b>${X.esc(item.departTime)}</b><i>${X.esc(item.departStation)}</i></div>
          <div class="dp-tk-mid"><em>${X.esc(item.duration)}</em></div>
          <div class="dp-tk-end"><b>${X.esc(item.arriveTime)}</b><i>${X.esc(item.arriveStation)}</i></div>
        </div>
        <div class="dp-tk-seats">${chips}</div>
        <div class="dp-tk-foot">
          ${price}
          ${bookingUrl ? `<a class="xwy-tk-book" href="${bookingUrl}" target="_blank" rel="noopener">${group.mode === "飞机" ? "预订" : "12306"} ↗</a>` : `<span class="dp-tk-src">${X.esc(item.source || "")}</span>`}
        </div>
      </article>`;
    }

    function renderIntercityTransport() {
      const box = document.getElementById("xwyIntercityResults");
      if (!box) return;
      const tracks = X.buildTransportTracks(state.railGroups, state.flightGroups);
      const loading = state.railLoading || state.flightLoading;
      const errors = [
        ...state.railErrors.map(message => ({ source: "12306", message })),
        ...state.flightErrors.map(message => ({ source: "机票", message })),
      ];

      if (!tracks.length) {
        const message = loading
          ? "正在查询火车余票和机票…"
          : errors.length
            ? errors.map(e => `${X.esc(e.source)}：${X.esc(e.message)}`).join("<br>")
            : "填写出发城市、目的地和日期后，可查询火车与机票。";
        box.innerHTML = `<section class="dp-rail lg-glass xwy-intercity">
          <div class="dp-rail-head"><h2>城际交通</h2><p>火车与航班按出发时间排列，余票和价格以官方/预订页为准。</p></div>
          <div class="xwy-transport-empty ${loading ? "is-loading" : ""}">${message}</div>
        </section>`;
        return;
      }

      const tabs = tracks.map((group, i) => `
        <button type="button" class="dp-rail-tab${i === 0 ? " on" : ""}" data-track="${i}">
          ${X.esc(group.direction)} · ${X.esc(group.mode)}<span style="opacity:.45;margin-left:6px">${group.items.length}</span>
        </button>`).join("");
      const panels = tracks.map((group, i) => `
        <div class="dp-track${i === 0 ? " on" : ""}" data-track="${i}" aria-label="${X.esc(group.origin)} → ${X.esc(group.destination)} ${X.esc(group.date)}">
          ${group.items.map((item, index) => transportCardHtml({ ...item, mode: group.mode, date: group.date }, index, group)).join("")}
        </div>`).join("");
      const notes = errors.length
        ? `<p class="xwy-transport-errors">${errors.map(e => `${X.esc(e.source)}：${X.esc(e.message)}`).join("；")}</p>`
        : "";

      box.innerHTML = `<section class="dp-rail lg-glass xwy-intercity">
        <div class="dp-rail-head"><h2>城际交通</h2><p>点击上方分组切换；上下浏览班次，悬停查看动效。</p></div>
        <div class="dp-rail-tabs">${tabs}</div>
        ${panels}
        ${notes}
      </section>`;

      const host = box.querySelector(".dp-rail");
      host?.querySelectorAll(".dp-rail-tab").forEach(tab => {
        tab.addEventListener("click", () => {
          host.querySelectorAll(".dp-rail-tab").forEach(x => x.classList.remove("on"));
          tab.classList.add("on");
          host.querySelectorAll(".dp-track").forEach(tr => tr.classList.toggle("on", tr.dataset.track === tab.dataset.track));
        });
      });
      if (typeof window.dpBindTicketMotion === "function") window.dpBindTicketMotion(host);
      window.setTimeout(() => host?.classList.add("xwy-anim-done"), 900);
    }

    async function searchRail(options = {}) {
      const queries = railQueriesFromForm().filter(q => q.origin && q.destination && /^\d{4}-\d{2}-\d{2}$/.test(q.date));
      if (!queries.length) {
        state.railGroups = [];
        state.railErrors = options.silent ? [] : ["请先填写出发城市、目的地和有效日期。"];
        renderIntercityTransport();
        return;
      }
      const key = JSON.stringify(queries);
      if (options.silent && state.railKey === key && state.railGroups.length) return;
      state.railKey = key;
      state.railLoading = true;
      state.railErrors = [];
      renderIntercityTransport();
      const results = await Promise.all(queries.map(async query => {
        try {
          const url = `/api/travel/rail-search?${new URLSearchParams({
            origin: query.origin, destination: query.destination, date: query.date,
          })}`;
          const res = await fetch(url, { cache: "no-store" });
          const data = await res.json().catch(() => ({}));
          if (!res.ok) return { query, error: data.message || `查询失败（HTTP ${res.status}）` };
          return { query, data };
        } catch (err) {
          return { query, error: err.message || "网络异常" };
        }
      }));
      state.railGroups = results;
      state.railErrors = results.filter(r => r.error).map(r => `${r.query.label} ${r.query.date}：${r.error}`);
      state.railLoading = false;
      renderIntercityTransport();
    }

    async function searchFlights(options = {}) {
      const queries = railQueriesFromForm().filter(q => q.origin && q.destination && /^\d{4}-\d{2}-\d{2}$/.test(q.date));
      if (!queries.length) {
        state.flightGroups = [];
        state.flightErrors = options.silent ? [] : ["请先填写出发城市、目的地和有效日期。"];
        renderIntercityTransport();
        return;
      }
      const key = `flight:${JSON.stringify(queries)}`;
      if (options.silent && state.flightKey === key && state.flightGroups.length) return;
      state.flightKey = key;
      state.flightLoading = true;
      state.flightErrors = [];
      renderIntercityTransport();
      const results = await Promise.all(queries.map(async query => {
        try {
          const url = `/api/travel/flight-search?${new URLSearchParams({
            origin: query.origin, destination: query.destination, date: query.date,
          })}`;
          const res = await fetch(url, { cache: "no-store" });
          const data = await res.json().catch(() => ({}));
          if (!res.ok) return { query, error: data.message || `查询失败（HTTP ${res.status}）` };
          return { query, data };
        } catch (err) {
          return { query, error: err.message || "网络异常" };
        }
      }));
      state.flightGroups = results;
      state.flightErrors = results.filter(r => r.error).map(r => `${r.query.label} ${r.query.date}：${r.error}`);
      state.flightLoading = false;
      renderIntercityTransport();
    }

    function searchIntercity() {
      searchRail();
      searchFlights();
    }

    function ensureTripDock() {
      const form = document.getElementById("travelForm");
      if (!form || form.dataset.xwyDocked === "1") return;
      const dock = document.createElement("section");
      dock.className = "xwy-trip-dock";
      dock.innerHTML = `<div class="xwy-trip-dock-head">
        <div>
          <p class="xwy-trip-dock-kicker">CITY · DATE · TICKETS</p>
          <h3>出发信息与城际交通</h3>
        </div>
        <p>先确认城市、日期、人数和程次；火车/机票可单独查询。生成候选后，在下方收藏、选点并求解每日路线。</p>
      </div>
      <div class="xwy-briefs" id="xwyTripBriefs" hidden></div>`;
      form.parentNode.insertBefore(dock, form);
      dock.appendChild(form);
      const rail = document.createElement("div");
      rail.className = "xwy-rail-panel";
      rail.innerHTML = `<div class="xwy-rail-actions">
        <button type="button" class="xwy-mini primary" data-act="intercity-search">查询火车 / 机票</button>
        <button type="button" class="xwy-mini" data-act="rail-search">只查火车</button>
        <button type="button" class="xwy-mini" data-act="flight-search">只查机票</button>
        <span>不重新跑 Dify，按上面的出发/到达/日期查询；票价和余票以官方/预订页为准。</span>
      </div>
      <div class="xwy-intercity-host" id="xwyIntercityResults"></div>`;
      dock.appendChild(rail);
      const status = document.getElementById("status");
      if (status) dock.appendChild(status);
      form.dataset.xwyDocked = "1";
      rail.querySelector('[data-act="intercity-search"]')?.addEventListener("click", searchIntercity);
      rail.querySelector('[data-act="rail-search"]')?.addEventListener("click", () => searchRail());
      rail.querySelector('[data-act="flight-search"]')?.addEventListener("click", () => searchFlights());
      renderIntercityTransport();
      syncLegacyTripForm();
    }

    function mount() {
      if (document.getElementById("xwyPlannerV2")) return;
      const host = document.querySelector(".dp-plan") || document.getElementById("result");
      if (!host) return;
      root = document.createElement("section");
      root.id = "xwyPlannerV2";
      root.className = "xwy-v2-root";
      const tabs = document.getElementById("dpTabs");
      if (tabs?.parentNode) tabs.parentNode.insertBefore(root, tabs.nextSibling);
      else host.prepend(root);
      root.addEventListener("click", onRootClick);
      root.addEventListener("input", onRootInput);
      root.addEventListener("change", onRootChange);
      root.addEventListener("submit", onCommandSubmit);
      bindCardTilt(root);
      publishFavoritesScope();
      window.addEventListener("storage", e => {
        if (e.key === FAV_KEY && e.newValue) { try { favorites.mergeRemote(JSON.parse(e.newValue)); render(); } catch {} }
      });
      render();
    }

    function cityMatches(a, b) {
      const norm = v => String(v || "").replace(/市|傣族|彝族|哈尼族|自治州|地区|盟/g, "").trim();
      const x = norm(a), y = norm(b);
      return Boolean(x && y && (x === y || x.includes(y) || y.includes(x)));
    }

    function destinationCenter(domains) {
      const pts = Object.values(domains).flat().map(i => ({ lat: X.num(i.lat), lng: X.num(i.lng) }))
        .filter(p => p.lat !== null && p.lng !== null && Math.abs(p.lat) <= 90 && Math.abs(p.lng) <= 180);
      if (!pts.length) return null;
      const median = key => pts.map(p => p[key]).sort((a, b) => a - b)[Math.floor(pts.length / 2)];
      return { lat: median("lat"), lng: median("lng") };
    }

    function onTravelData(data) {
      const outputs = data?.outputs || {};
      state.weather = (outputs.weather && outputs.weather.available) ? outputs.weather : null;
      state.domains = X.extractDomains(outputs.cards);
      // 景点/餐厅候选只保留推荐分 >=70 的前 100 条；收藏和本次已选不在这里删除。
      ["sight", "food"].forEach(domain => {
        state.domains[domain] = X.visibleCatalogItems(state.domains[domain], { minScore: 70, limit: 100 });
      });
      const trip = selection.trip();
      const cardTrip = outputs.cards?.trip || {};
      const summary = outputs.display_plan?.trip_summary || {};
      const origin = outputs.origin_city || cardTrip.origin || summary.origin_city || "";
      const destination = outputs.destination_city
        || cardTrip.destination
        || summary.destination_city
        || summary.destination
        || "";
      if (destination && !cityMatches(trip.city, destination)) {
        // 新 Dify 结果换城市时，旧城市的“普洱学院”等起点不能继续参与本地 solver，
        // 否则会产生上百公里打车腿。先用本批卡片坐标中位数作为城区起点，用户仍可在清单里改。
        const center = destinationCenter(state.domains);
        selection.updateTrip({
          city: destination,
          adcode: "",
          startName: `${destination}城区起点`,
          ...(center ? { startLat: center.lat, startLng: center.lng } : { startLat: null, startLng: null }),
        });
      } else if (!trip.city && destination) {
        selection.updateTrip({ city: destination });
      }
      if (origin) selection.updateTrip({ originCity: origin });
      ensureTripDock();
      syncLegacyTripForm();
      renderTripBriefs(outputs);
      searchRail({ silent: true }).catch(() => {});
      searchFlights({ silent: true }).catch(() => {});
      mount();
      setView("candidates");
    }

    async function bootstrapLastResult() {
      try {
        const res = await fetch("/api/travel-plan/last", { cache: "no-store" });
        if (!res.ok) return;
        const data = await res.json();
        const outputs = data?.result?.outputs;
        if (outputs?.cards) onTravelData({ outputs });
      } catch (err) {
        console.warn("xwy last result bootstrap failed", err);
      }
    }

    function observeTravelResult() {
      const host = document.getElementById("result") || document.body;
      const observer = new MutationObserver(() => {
        if (!document.getElementById("xwyPlannerV2") && document.querySelector(".dp-plan")) {
          mount();
        }
      });
      observer.observe(host, { childList: true, subtree: true });
    }

    async function init() {
      document.querySelectorAll("video").forEach(video => {
        try { video.pause(); video.removeAttribute("autoplay"); } catch {}
      });
      await loadCatalog();
      const initialStartDate = planningStartDate(selection.trip());
      if (initialStartDate !== selection.trip().startDate) {
        selection.updateTrip({ startDate: initialStartDate });
      }
      observeTravelResult();
      ensureTripDock();
      syncLegacyTripForm();
      mount();
      if (typeof window.dpApplyPlan === "function" && !window.__xwyWrappedApply) {
        const original = window.dpApplyPlan;
        window.dpApplyPlan = async function (...args) {
          const ret = await original.apply(this, args);
          try { onTravelData(args[0]); } catch (err) { console.error("xwy planner mount failed", err); }
          return ret;
        };
        window.__xwyWrappedApply = true;
      }
      // 不再把旧 dpBootGlobe 替换成空函数：模板内已有 __xwyMapPlan 数据源仲裁，
      // 且暴力替换会让收藏地图 hook 和旧地图异步恢复互相抢 window.dpPlan。
      // 页面内联恢复可能来自旧版 localStorage（没有 taxonomy）；先用它快速挂载，
      // 同时始终请求一次磁盘最近结果，用 Flask 归一化后的卡片覆盖旧结构。
      if (window.latestTravelOutputs?.cards) onTravelData({ outputs: window.latestTravelOutputs });
      bootstrapLastResult();
    }

    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
    else init();
  }

  initBrowser();

  return api;
});
