const test = require('node:test');
const assert = require('node:assert/strict');
const X = require('../static/travel/planner-v2.js');

function memStorage() {
  const m = new Map();
  return {
    getItem: k => (m.has(k) ? m.get(k) : null),
    setItem: (k, v) => m.set(k, String(v)),
    removeItem: k => m.delete(k),
  };
}

test('favorites tombstone wins over older snapshot update', () => {
  const s = memStorage();
  const fav = X.createFavoritesStore(s);
  fav.upsert({ poiKey: 'sight:a:1', domain: 'sight', name: 'A' });
  fav.remove('sight:a:1');
  fav.mergeRemote({
    records: {
      'sight:a:1': {
        poiKey: 'sight:a:1', domain: 'sight', name: 'A', deletedAt: null,
        favoriteAt: '2026-01-01T00:00:00.000Z', updatedAt: '2026-01-01T00:01:00.000Z',
      },
    },
  });
  assert.equal(fav.list().length, 0);
});

test('selection stores stay and meal defaults', () => {
  const sel = X.createSelectionStore(memStorage());
  sel.add({ poiKey: 'food:a:2', domain: 'food', name: '米线' });
  assert.equal(sel.get('food:a:2').stayMin, 90);
  sel.update('food:a:2', { mustGo: true, mealNote: '不吃香菜' });
  assert.equal(sel.get('food:a:2').mustGo, true);
  assert.equal(sel.get('food:a:2').mealNote, '不吃香菜');
});

test('multi-select primary uses OR and unknown is excluded after filtering', () => {
  const catalog = { domains: { sight: { filters: [] } } };
  const items = [
    { poiKey: '1', domain: 'sight', taxonomy: { primaryCode: 'nature', facets: {}, featureTags: [] } },
    { poiKey: '2', domain: 'sight', taxonomy: { primaryCode: 'history', facets: {}, featureTags: [] } },
    { poiKey: '3', domain: 'sight', taxonomy: { status: 'unknown', facets: {}, featureTags: [] } },
  ];
  const q = { primary: ['nature', 'history'], secondary: [], filters: {} };
  assert.deepEqual(items.filter(i => X.matchFilters(i, q, catalog)).map(i => i.poiKey), ['1', '2']);
});

test('feature tags use OR within same facet dimension', () => {
  const catalog = { domains: { sight: { filters: [{ key: 'feature', options: [] }] } } };
  const item = { taxonomy: { primaryCode: 'nature', facets: {}, featureTags: ['family'] } };
  assert.equal(X.matchFilters(item, {
    primary: [], secondary: [], filters: { feature: ['couple', 'family'] },
  }, catalog), true);
  assert.equal(X.matchFilters(item, {
    primary: [], secondary: [], filters: { feature: ['couple'] },
  }, catalog), false);
});

test('extract normalized cards from envelope', () => {
  const domains = X.extractDomains({
    cards: [
      { type: 'sights', items: [{ name: '公园', location: '100,22' }] },
      { type: 'hotels', items: [{ hotelId: 'H1', name: '酒店' }] },
    ],
  });
  assert.equal(domains.sight.length, 1);
  assert.equal(domains.hotel[0].domain, 'hotel');
  assert.match(domains.sight[0].poiKey, /^sight:/);
});

test('sight and restaurant catalog applies 70 score threshold and 100 limit', () => {
  const items = [
    { poiKey: 'a', recommendScore: 69.9 },
    { poiKey: 'b', recommendScore: 70 },
    { poiKey: 'c', recommendScore: 81 },
    { poiKey: 'd', rating: 4.9 },
  ];
  assert.deepEqual(X.visibleCatalogItems(items).map(i => i.poiKey), ['b', 'c', 'd']);
  assert.equal(X.recommendScore({ recommendScore: 4.8 }), 96);
  assert.equal(X.visibleCatalogItems(Array.from({ length: 120 }, (_, i) => ({ poiKey: String(i), recommendScore: 90 }))).length, 100);
});

test('recommend score prefers aggregated Dify scoreInfo', () => {
  assert.equal(X.recommendScore({
    recommendScore: 70.1,
    scoreInfo: { total: 86.4, components: {} },
  }), 86.4);
});

test('POI facts preserve unknown ticket and highlight timed entry', () => {
  const facts = X.poiFacts({
    domain: 'sight',
    openTime: '09:00-18:00，最晚进入17:00',
    feeInfo: { type: 'unknown' },
    reservationInfo: { status: 'required' },
  });
  assert.equal(facts.feeLabel, '费用待确认');
  assert.equal(facts.reservationLabel, '需预约');
  assert.equal(facts.hoursStatus, 'scheduled');
  assert.match(facts.lateEntry, /最晚进入17:00/);
});

test('POI facts flag reference-only hours and suppress it for all-day entries', () => {
  const reference = X.poiFacts({
    domain: 'sight',
    openTime: '09:00-18:00',
    hoursInfo: { status: 'scheduled', referenceOnly: true },
  });
  const allDay = X.poiFacts({
    domain: 'sight',
    openTime: '24小时营业',
    hoursInfo: { status: 'all_day', referenceOnly: true },
  });
  assert.equal(reference.hoursReferenceOnly, true);
  assert.equal(allDay.hoursReferenceOnly, false);
});

test('plan item time marks reference departure and arrival', () => {
  assert.equal(X.planItemTime({ leaveAtSec: 10 * 3600, hoursReferenceOnly: true }).label, '参考出发');
  assert.equal(X.planItemTime({ effectiveArriveSec: 9 * 3600, hoursReferenceOnly: true }).label, '参考到达');
  assert.equal(X.planItemTime({ leaveAtSec: 10 * 3600 }).label, '出发');
});

test('booking verification links include map, ticket and web search', () => {
  const links = X.bookingLinks({ name: '下浩里', poiKey: 'sight:amap:B0FFHS7UNC' }, '重庆');
  assert.equal(links.length, 4);
  assert.match(links.find(l => l.key === 'amap').url, /amap\.com\/place\/B0FFHS7UNC/);
  assert.match(links.find(l => l.key === 'ctrip').url, /ctrip\.com/);
  assert.match(links.find(l => l.key === 'web').url, /%E9%97%A8%E7%A5%A8/);
});

test('hotel multi-select facets match separate filter groups', () => {
  const catalog = { domains: { hotel: { filters: [] } } };
  const item = {
    taxonomy: {
      primaryCode: 'hotel',
      facets: { facility: ['parking'], crowd: ['family', 'couple'] },
      featureTags: [],
    },
  };
  assert.equal(X.matchFilters(item, {
    primary: [], secondary: [], filters: { facility: ['parking'], crowd: ['family'] },
  }, catalog), true);
  assert.equal(X.matchFilters(item, {
    primary: [], secondary: [], filters: { facility: ['pool'] },
  }, catalog), false);
});

test('POI guide separates dishes, child projects and honest missing project state', () => {
  const food = X.buildPoiGuide(
    { domain: 'food', tags: '火锅', taxonomy: { primaryCode: 'hotpot_bbq' } },
    { tags: '麻辣牛肉,冰汤圆,火锅' },
  );
  assert.deepEqual(food.tags, ['麻辣牛肉', '冰汤圆', '火锅']);
  assert.match(food.summary, /菜品/);

  const sight = X.buildPoiGuide(
    { domain: 'sight', primaryCategoryName: '主题乐园', taxonomy: { primaryCode: 'theme_park' } },
    { children: [{ name: '过山车', type: '游乐项目' }] },
  );
  assert.equal(sight.projects[0].name, '过山车');
  assert.match(sight.summary, /项目/);

  const empty = X.buildPoiGuide({ domain: 'sight', taxonomy: {} }, {});
  assert.deepEqual(empty.projects, []);
});

test('catalog and saved items rank by score descending with stable name tiebreak', () => {
  const items = [
    { poiKey: 'low', name: '低分', recommendScore: 71 },
    { poiKey: 'a', name: '乙', recommendScore: 90 },
    { poiKey: 'b', name: '甲', recommendScore: 90 },
    { poiKey: 'hidden', name: '隐藏', recommendScore: 60 },
  ];
  assert.deepEqual(X.rankCatalogItems(items).map(i => i.poiKey), ['b', 'a', 'low']);
  assert.deepEqual(X.rankSavedItems([{ poiKey: 'x', name: '无分' }, ...items]).map(i => i.poiKey), ['b', 'a', 'low', 'hidden', 'x']);
});

test('cost summary keeps unknown tickets out of known total and multiplies travelers', () => {
  const summary = X.summarizeCost([
    X.makeCostLine({ category: 'ticket', label: '门票', unit: 30, qty: 2 }),
    X.makeCostLine({ category: 'food', label: '午餐', unit: 40, qty: 2 }),
    X.makeCostLine({ category: 'ticket', label: '未知门票', status: 'unknown' }),
  ]);
  assert.equal(summary.total, 140);
  assert.equal(summary.unknownCount, 1);
  assert.equal(summary.groups.find(g => g.category === 'ticket').amount, 60);
});

test('transit summary extracts subway and bus rides, fare and duration', () => {
  const summary = X.transitSummary({
    status: 'success',
    duration_seconds: 1800,
    fare_yuan: 5,
    transfers: 1,
    steps: [
      { mode: 'walking', instruction: '步行' },
      { mode: 'subway', line_kind: '地铁', line: '2号线(环线)', from: '曾家岩', to: '临江门' },
      { mode: 'bus', line_kind: '公交', line: '181路', from: '临江门', to: '解放碑' },
    ],
  });
  assert.match(summary.text, /地铁 2号线 曾家岩→临江门/);
  assert.match(summary.text, /公交 181路 临江门→解放碑/);
  assert.equal(summary.fare, 5);
  assert.equal(summary.durationMin, 30);
});

test('transit fare only accepts finite known numbers', () => {
  assert.equal(X.transitFare(null), null);
  assert.equal(X.transitFare({}), null);
  assert.equal(X.transitFare({ fare: '' }), null);
  assert.equal(X.transitFare({ fare: '4.5' }), 4.5);
});

test('flow connector formats actual, estimated and unknown metrics', () => {
  assert.equal(X.connectorMetric({ leg: { approved: 'walk', distanceM: 2341, durationSec: 2718 } }).text, '步行 2.3km · 45分钟');
  assert.equal(X.connectorMetric({ leg: { approved: 'drive', distanceM: 4795, durationSec: 1207 } }).text, '驾车 4.8km · 20分钟');
  const estimated = X.connectorMetric({ origin: [106.55, 29.57], destination: [106.59, 29.56] });
  assert.equal(estimated.estimated, true);
  assert.match(estimated.text, /^直线 .* · 步行约.*分$/);
  assert.equal(X.connectorMetric({}).text, '交通待确认');
  const url = X.routeMapUrl({
    origin: [106.58, 29.56],
    destination: [106.54, 29.55],
    originName: '临江门',
    destinationName: '李子坝',
    mode: 'walk',
  });
  assert.match(url, /^https:\/\/uri\.amap\.com\/navigation\?/);
  assert.match(url, /mode=walk/);
  assert.match(url, /from=106\.58%2C29\.56%2C/);
  assert.match(url, /to=106\.54%2C29\.55%2C/);
  const fallback = X.routeMapUrl({ originName: 'A', destinationName: 'B' });
  assert.match(fallback, /^https:\/\/www\.amap\.com\/dir\?/);
});

test('customer profile boosts matching fillers and excludes selected or scheduled POIs', () => {
  const profile = X.normalizeProfile({
    travelers: '3',
    mobilityPreference: 'relaxed',
    withChildren: 'true',
    dietPreference: 'mild',
  });
  assert.equal(profile.travelers, 3);
  assert.equal(profile.mobility, 'relaxed');
  assert.equal(profile.withChildren, true);

  const candidates = [
    { poiKey: 'kid', domain: 'sight', name: '儿童乐园', description: '亲子乐园', recommendScore: 80, lat: 29.56, lng: 106.55 },
    { poiKey: 'park', domain: 'sight', name: '历史展馆', description: '地方历史陈列', recommendScore: 84, lat: 29.56, lng: 106.55 },
    { poiKey: 'food', domain: 'food', name: '清淡粥铺', description: '清淡家常菜', recommendScore: 78, lat: 29.56, lng: 106.55 },
    { poiKey: 'selected', domain: 'sight', name: '已选', recommendScore: 95 },
  ];
  const recs = X.recommendFillers({
    candidates,
    excludeIds: new Set(['selected']),
    profile,
    anchor: [106.55, 29.56],
    limit: 3,
  });
  assert.deepEqual(recs.map(r => r.item.poiKey), ['kid', 'park', 'food']);
  assert.ok(recs[0].reasons.includes('适合亲子'));
});

test('auto fill adds meal candidates before density fillers and respects dismissal', () => {
  const candidates = [
    { poiKey: 'food-2', domain: 'food', name: '午餐店二', recommendScore: 88 },
    { poiKey: 'food-3', domain: 'food', name: '晚餐店', recommendScore: 86 },
    { poiKey: 'sight-2', domain: 'sight', name: '补位景点', recommendScore: 84 },
  ];
  const filled = X.autoFillPlan({
    selected: [{ poiKey: 'food-1', domain: 'food' }],
    candidates,
    dayCount: 1,
    profile: {},
  });
  assert.deepEqual(filled.map(x => x.item.poiKey), ['food-2', 'sight-2']);
  assert.match(filled[0].autoReason, /餐/);

  const dismissed = X.autoFillPlan({
    selected: [{ poiKey: 'food-1', domain: 'food' }],
    candidates,
    dayCount: 1,
    dismissedIds: new Set(['food-2', 'sight-2']),
  });
  assert.deepEqual(dismissed.map(x => x.item.poiKey), ['food-3']);
});

test('flow cards compact non-all-day opening hours', () => {
  assert.equal(
    X.compactFlowHours('周一至周日 09:00-17:00（16:30 停止入场）'),
    '09:00–17:00',
  );
  assert.equal(X.compactFlowHours('全天开放'), '全天开放');
});

test('lunch/dinner filler excludes drinks and desserts', () => {
  assert.equal(X.isLunchDinnerCandidate({ domain: 'food', name: '火锅总店' }), true);
  assert.equal(X.isLunchDinnerCandidate({ domain: 'food', name: '奶茶甜品站' }), false);
  assert.equal(X.isLunchDinnerCandidate({ domain: 'food', name: '巷口米粉' }), true);
});

test('day gaps distinguish no food, missing meal windows and sparse schedule', () => {
  assert.equal(X.dayGapHint({ items: [] }).code, 'empty');
  assert.equal(X.dayGapHint({ items: [{ kind: 'sight' }] }).code, 'no_food');
  const lunchOnly = {
    items: [
      { kind: 'food', arriveAtSec: 12 * 3600, leaveAtSec: 13 * 3600 },
      { kind: 'sight', arriveAtSec: 14 * 3600, leaveAtSec: 16 * 3600 },
    ],
  };
  assert.equal(X.dayGapHint(lunchOnly).code, 'missing_dinner');
  const fullMealDay = { items: lunchOnly.items.concat([
    { kind: 'food', arriveAtSec: 18 * 3600, leaveAtSec: 19 * 3600 },
    { kind: 'sight' },
  ]) };
  assert.equal(X.dayGapHint(fullMealDay, { minItems: 5 }).code, 'sparse');
});

test('missing plan POIs preserve must-go selections separately', () => {
  const request = {
    items: [
      { poiKey: 'must-1', domain: 'sight', name: '必去点' },
      { poiKey: 'optional-1', domain: 'sight', name: '备选点' },
    ],
    selections: { 'must-1': { mustGo: true } },
  };
  const plan = { days: [{ items: [{ poiId: 'optional-1' }] }] };
  const missing = X.findMissingPlanPois(request, plan);
  assert.deepEqual(missing.must.map(i => i.poiKey), ['must-1']);
  assert.deepEqual(missing.optional.map(i => i.poiKey), []);
});

test('command parser removes a day-scoped POI by name', () => {
  const context = {
    items: [
      { poiKey: 'museum-1', name: '博物馆', dayIndex: 0 },
      { poiKey: 'park-2', name: '湿地公园', dayIndex: 1 },
    ],
    days: [],
    candidates: [],
  };
  const action = X.parseTravelCommand('第一天去掉博物馆', context);
  assert.equal(action.type, 'remove');
  assert.equal(action.poiId, 'museum-1');
  assert.equal(action.dayIndex, 0);
  assert.equal(action.shouldRegenerate, true);
});

test('command parser changes stay duration', () => {
  const context = {
    items: [{ poiKey: 'park-1', name: '北部湿地公园' }],
    days: [],
    candidates: [],
  };
  const action = X.parseTravelCommand('把北部湿地公园停留改成90分钟', context);
  assert.equal(action.type, 'stay_override');
  assert.equal(action.poiId, 'park-1');
  assert.equal(action.stayMin, 90);
});

test('command parser replaces dinner only with an existing light candidate', () => {
  const context = {
    items: [{ poiKey: 'hotpot', name: '重庆火锅', domain: 'food' }],
    days: [{
      dayIndex: 0,
      items: [{
        poiId: 'hotpot', name: '重庆火锅', kind: 'food', effectiveArriveSec: 18 * 3600,
      }],
    }],
    candidates: [{ poiKey: 'congee', name: '清淡粥面小馆', domain: 'food' }],
  };
  const action = X.parseTravelCommand('第一天晚餐换成清淡的', context);
  assert.equal(action.type, 'replace_meal');
  assert.equal(action.removePoiId, 'hotpot');
  assert.equal(action.addPoi.poiKey, 'congee');
});

test('command parser does not invent a light restaurant when none exists', () => {
  const context = {
    items: [{ poiKey: 'hotpot', name: '重庆火锅', domain: 'food' }],
    days: [{
      dayIndex: 0,
      items: [{
        poiId: 'hotpot', name: '重庆火锅', kind: 'food', effectiveArriveSec: 18 * 3600,
      }],
    }],
    candidates: [{ poiKey: 'bbq', name: '烧烤店', domain: 'food' }],
  };
  const action = X.parseTravelCommand('晚餐换成清淡的', context);
  assert.equal(action.type, 'no_candidate');
  assert.equal(action.shouldRegenerate, false);
});

test('network failure wording distinguishes offline from normal request error', () => {
  assert.match(X.describePlanNetworkError(null, false), /网络不可用/);
  assert.equal(X.describePlanNetworkError(new Error('boom'), true), 'boom');
  assert.match(X.describePlanNetworkError({}, true), /请求失败/);
  assert.match(X.describePlanNetworkError(new TypeError('Failed to fetch'), true), /本地服务或网络不可用/);
});

test('transport tracks normalize rail and flight groups in outbound order', () => {
  const q1 = { label: '去程', origin: '昆明', destination: '重庆', date: '2026-12-19' };
  const q2 = { label: '返程', origin: '重庆', destination: '昆明', date: '2026-12-20' };
  const tracks = X.buildTransportTracks(
    [{ query: q1, data: { trains: [{ trainNo: 'G2886', departTime: '07:34', price: 356.5, seats: [{ type: '二等座', count: '有票', price: 356.5 }] }] } }],
    [
      { query: q2, data: { flights: [{ flightNo: 'MU5796', price: 350, airline: '东方航空' }], bookingUrl: 'https://example.com' } },
      { query: q1, data: { flights: [
        { flightNo: '3U8283', price: 400, departTime: '11:20' },
        { flightNo: 'MU5863', price: 350, departTime: '07:55' },
      ] } },
    ],
  );
  assert.deepEqual(tracks.map(t => `${t.direction}-${t.mode}`), ['去程-火车', '去程-飞机', '返程-飞机']);
  assert.equal(tracks[0].items[0].kind, '高铁');
  assert.equal(tracks[0].items[0].chips[0].value, '¥356.5 · 有票');
  assert.equal(tracks[0].items[0].price, 356.5);
  assert.equal(X.transportPriceText(356), '356');
  assert.equal(tracks[1].items[0].price, 350);
  assert.equal(tracks[1].items[0].no, 'MU5863');
  assert.equal(tracks[2].items[0].bookingUrl, 'https://example.com');
});
