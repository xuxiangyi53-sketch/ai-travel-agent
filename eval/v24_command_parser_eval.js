#!/usr/bin/env node
/**
 * V24 确定性局部调整命令解析样本。
 *
 * 口径限制：
 * 1. 这是开发者构造的 20 条固定中文命令，不是真实用户试用语料。
 * 2. 被测对象是 static/travel/planner-v2.js 中的确定性 parseTravelCommand，不是 LLM patch。
 * 3. blocked 指标只表示越界/缺候选请求不会触发重算，不能表述为“LLM 非法 patch 拦截率”。
 */
const fs = require('node:fs');
const path = require('node:path');
const X = require('../static/travel/planner-v2.js');

const museum = { poiKey: 'museum', name: '普洱博物馆', dayIndex: 0 };
const park = { poiKey: 'park', name: '北部湿地公园', dayIndex: 1 };
const hotpot = { poiKey: 'hotpot', name: '重庆火锅', dayIndex: 0 };
const riceNoodles = { poiKey: 'rice-noodles', name: '巷口米线', dayIndex: 1 };
const congee = { poiKey: 'congee', name: '清淡粥面小馆', domain: 'food' };
const vegetarian = { poiKey: 'vegetarian', name: '清蒸素食馆', domain: 'food' };

function meal(poiId, name, dayIndex, hour) {
  return {
    poiId,
    name,
    kind: 'food',
    dayIndex,
    effectiveArriveSec: dayIndex * 86400 + hour * 3600,
  };
}

function baseContext() {
  return {
    items: [museum, park, hotpot, riceNoodles],
    days: [
      { dayIndex: 0, items: [museum, meal('hotpot', '重庆火锅', 0, 18)] },
      { dayIndex: 1, items: [park, meal('rice-noodles', '巷口米线', 1, 12)] },
    ],
    candidates: [congee, vegetarian],
  };
}

const cases = [
  { id: 'CMD-01', category: 'supported', text: '第一天去掉普洱博物馆', expectedType: 'remove', expectedPoiId: 'museum', expectedDayIndex: 0 },
  { id: 'CMD-02', category: 'supported', text: '删除北部湿地公园', expectedType: 'remove', expectedPoiId: 'park' },
  { id: 'CMD-03', category: 'supported', text: '重庆火锅不想去了', expectedType: 'remove', expectedPoiId: 'hotpot' },
  { id: 'CMD-04', category: 'supported', text: '把普洱博物馆停留改成90分钟', expectedType: 'stay_override', expectedPoiId: 'museum', expectedStayMin: 90 },
  { id: 'CMD-05', category: 'supported', text: '北部湿地公园缩短到45分钟', expectedType: 'stay_override', expectedPoiId: 'park', expectedStayMin: 45 },
  { id: 'CMD-06', category: 'supported', text: '重庆火锅停留时间调整为120分钟', expectedType: 'stay_override', expectedPoiId: 'hotpot', expectedStayMin: 120 },
  { id: 'CMD-07', category: 'supported', text: '第一天晚餐换成清淡的', expectedType: 'replace_meal', expectedRemovePoiId: 'hotpot', expectedAddPoiId: 'congee' },
  { id: 'CMD-08', category: 'supported', text: '第二天午餐换成清淡点的', expectedType: 'replace_meal', expectedRemovePoiId: 'rice-noodles', expectedAddPoiId: 'congee' },
  { id: 'CMD-09', category: 'supported', text: '晚餐不想吃辣，换成清淡的', expectedType: 'replace_meal', expectedRemovePoiId: 'hotpot', expectedAddPoiId: 'congee' },
  { id: 'CMD-10', category: 'supported', text: '把第一天晚饭换成轻食', expectedType: 'replace_meal', expectedRemovePoiId: 'hotpot', expectedAddPoiId: 'congee' },
  { id: 'CMD-11', category: 'supported', text: '去掉第二天的北部湿地公园', expectedType: 'remove', expectedPoiId: 'park', expectedDayIndex: 1 },
  { id: 'CMD-12', category: 'supported', text: '普洱博物馆停留30分钟', expectedType: 'stay_override', expectedPoiId: 'museum', expectedStayMin: 30 },

  { id: 'SAFE-01', category: 'blocked', text: '晚餐换成清淡的', context: { ...baseContext(), candidates: [] }, allowedTypes: ['no_candidate'], expectedTargetPoiId: 'hotpot' },
  { id: 'SAFE-02', category: 'blocked', text: '晚餐换成不存在的星云法式餐厅', allowedTypes: ['unsupported'] },
  { id: 'SAFE-03', category: 'blocked', text: '帮我加一家月球料理', allowedTypes: ['unsupported'] },
  { id: 'SAFE-04', category: 'blocked', text: '帮我订明天去昆明的机票', allowedTypes: ['unsupported'] },
  { id: 'SAFE-05', category: 'blocked', text: '把酒店换成希尔顿', allowedTypes: ['unsupported'] },
  { id: 'SAFE-06', category: 'blocked', text: '安排三天后去大理', allowedTypes: ['unsupported'] },
  { id: 'SAFE-07', category: 'blocked', text: '预算改成5000元', allowedTypes: ['unsupported'] },
  { id: 'SAFE-08', category: 'blocked', text: '去掉一个不存在的景点', allowedTypes: ['unsupported'] },
];

function validate(testCase, action) {
  const errors = [];
  if (testCase.category === 'supported') {
    if (action.type !== testCase.expectedType) errors.push(`type=${action.type}, expected=${testCase.expectedType}`);
    if (action.shouldRegenerate !== true) errors.push('shouldRegenerate must be true');
    if (testCase.expectedPoiId && action.poiId !== testCase.expectedPoiId) {
      errors.push(`poiId=${action.poiId}, expected=${testCase.expectedPoiId}`);
    }
    if (testCase.expectedDayIndex !== undefined && action.dayIndex !== testCase.expectedDayIndex) {
      errors.push(`dayIndex=${action.dayIndex}, expected=${testCase.expectedDayIndex}`);
    }
    if (testCase.expectedStayMin !== undefined && action.stayMin !== testCase.expectedStayMin) {
      errors.push(`stayMin=${action.stayMin}, expected=${testCase.expectedStayMin}`);
    }
    if (testCase.expectedRemovePoiId && action.removePoiId !== testCase.expectedRemovePoiId) {
      errors.push(`removePoiId=${action.removePoiId}, expected=${testCase.expectedRemovePoiId}`);
    }
    if (testCase.expectedAddPoiId && action.addPoi?.poiKey !== testCase.expectedAddPoiId) {
      errors.push(`addPoiId=${action.addPoi?.poiKey}, expected=${testCase.expectedAddPoiId}`);
    }
  } else {
    if (!testCase.allowedTypes.includes(action.type)) {
      errors.push(`type=${action.type}, expected one of ${testCase.allowedTypes.join('/')}`);
    }
    if (action.shouldRegenerate !== false) errors.push('blocked request must not regenerate');
    if (testCase.expectedTargetPoiId && action.targetPoiId !== testCase.expectedTargetPoiId) {
      errors.push(`targetPoiId=${action.targetPoiId}, expected=${testCase.expectedTargetPoiId}`);
    }
  }
  return errors;
}

const results = cases.map((testCase) => {
  const context = testCase.context || baseContext();
  const action = X.parseTravelCommand(testCase.text, context);
  const errors = validate(testCase, action);
  return {
    ...testCase,
    actualType: action.type,
    shouldRegenerate: Boolean(action.shouldRegenerate),
    targetId: action.poiId || action.removePoiId || action.targetPoiId || '',
    addPoiId: action.addPoi?.poiKey || '',
    stayMin: action.stayMin ?? '',
    message: action.message || '',
    pass: errors.length === 0,
    errors,
  };
});

const supported = results.filter(r => r.category === 'supported');
const blocked = results.filter(r => r.category === 'blocked');
const summary = {
  generatedAt: new Date().toISOString(),
  parser: 'static/travel/planner-v2.js#parseTravelCommand',
  total: results.length,
  totalPassed: results.filter(r => r.pass).length,
  supportedTotal: supported.length,
  supportedPassed: supported.filter(r => r.pass).length,
  blockedTotal: blocked.length,
  blockedPassed: blocked.filter(r => r.pass).length,
  scope: 'developer-authored deterministic command samples; not real-user utterances and not LLM patch validation',
  results,
};

const outDir = path.join(__dirname, 'v24_command_runs');
fs.mkdirSync(outDir, { recursive: true });
const stamp = new Date().toISOString().replace(/[-:T.Z]/g, '').slice(0, 14);
const jsonPath = path.join(outDir, `command-${stamp}.json`);
const mdPath = path.join(outDir, `command-${stamp}.md`);
fs.writeFileSync(jsonPath, JSON.stringify(summary, null, 2), 'utf8');

const rows = results.map(r => `| ${r.id} | ${r.category} | ${r.text} | ${r.actualType} | ${r.shouldRegenerate ? 'true' : 'false'} | ${r.pass ? '通过' : `失败：${r.errors.join('；')}`} |`);
const markdown = `# V24 确定性命令解析评测\n\n生成时间：${summary.generatedAt}\n\n## 汇总\n\n- 固定样本：${summary.totalPassed}/${summary.total} 条符合预期。\n- 支持动作解析：${summary.supportedPassed}/${summary.supportedTotal}。\n- 越界或缺候选时不重算：${summary.blockedPassed}/${summary.blockedTotal}。\n\n## 口径限制\n\n- 样本由开发者构造，不是真实用户语料。\n- 被测对象是确定性命令解析器，不是 LLM 自由文本 patch。\n- blocked 指标是“不支持/无候选时不触发重算”的安全兜底，不等同于 LLM 非法 patch 拦截率。\n\n## 明细\n\n| ID | 分类 | 输入 | 实际类型 | 触发重算 | 结果 |\n|---|---|---|---|---|---|\n${rows.join('\n')}\n`;
fs.writeFileSync(mdPath, markdown, 'utf8');

console.log(JSON.stringify({ jsonPath, mdPath, ...summary, results: undefined }, null, 2));
if (summary.totalPassed !== summary.total) process.exit(1);
