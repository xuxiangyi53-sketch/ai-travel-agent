/* 巷味 M1 草稿 -> 现有 solver 页面桥接。
 * 只负责首次导入、表单映射、营业时间 weekday 和容量回填；求解规则仍在原页面/后端。
 */
(function () {
  "use strict";
  const X = window.XWYExplore;
  if (!X) return;

  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

  const basketStore = new X.BasketStore(localStorage);
  const draftStore = new X.DraftStore(localStorage);

  let basketMode = false;
  let importedDraftId = null;
  let importedBasketIds = [];
  let formDirty = false;

  function el(tag, attrs = {}, children = []) {
    const node = document.createElement(tag);
    for (const [key, value] of Object.entries(attrs)) {
      if (value == null || value === false) continue;
      if (key === "class") node.className = value;
      else if (key === "text") node.textContent = value;
      else if (key.startsWith("on") && typeof value === "function") {
        node.addEventListener(key.slice(2).toLowerCase(), value);
      } else if (key in node) node[key] = value;
      else node.setAttribute(key, value);
    }
    for (const child of [].concat(children)) {
      if (child == null || child === false) continue;
      node.appendChild(typeof child === "string" ? document.createTextNode(child) : child);
    }
    return node;
  }

  function ensureBanner() {
    let banner = $("#xwyDraftBanner");
    if (!banner) {
      banner = el("div", { id: "xwyDraftBanner", class: "status-banner status-running", hidden: true });
      const card = document.querySelector("section.card");
      card?.prepend(banner);
    }
    return banner;
  }

  function showBanner(kind, title, lines = [], action) {
    const banner = ensureBanner();
    banner.className = `status-banner status-${kind}`;
    banner.hidden = false;
    banner.replaceChildren(
      el("h2", { text: title }),
      ...lines.map((line) => el("p", { class: "sub", text: line })),
      action || null
    );
  }

  function hideBanner() {
    const banner = $("#xwyDraftBanner");
    if (banner) banner.hidden = true;
  }

  function pendingStorage() {
    try { return window.sessionStorage; } catch { return null; }
  }

  function returnToBasketAction(label = "返回清单修改") {
    return el("a", { class: "btn ghost tiny", href: "/explore/", text: label });
  }

  function showPendingBanner(pending) {
    const storage = pendingStorage();
    const stale = Boolean(pending?.stale);
    const retry = el("button", {
      class: "btn primary tiny",
      type: "button",
      text: "我确认未创建，手动重试",
      onclick: () => {
        if (!storage || !window.confirm("请确认服务端没有已生成的方案。仍要重新提交吗？")) return;
        if (pending?.draftId && X.readPendingPlan(storage)?.draftId === pending.draftId) {
          X.clearPendingPlan(storage);
        }
        hideBanner();
        window.XWYPlan?.submit({ source: "explicit-retry", draftId: pending?.draftId || null });
      },
    });
    showBanner(
      stale ? "indeterminate" : "running",
      stale ? "上次提交状态仍无法确认" : "上一次生成可能已创建方案",
      [
        stale
          ? "等待较久仍无法确认服务端结果。为避免重复创建，系统不会自动重试；可返回清单，或在确认未创建后手动重试。"
          : "请求可能已到达服务器但响应中断。为避免重复创建，系统不会自动重试；可返回清单，或在确认未创建后手动重试。",
      ],
      el("div", { class: "banner-actions" }, [returnToBasketAction(), retry])
    );
  }

  function showAutorunBlocked(title, message) {
    showBanner("cancelled", title, [message], returnToBasketAction());
    window.XWYPlan?.exitResultFocus?.({ user: false });
  }

  function setInput(id, value) {
    const node = $(id);
    if (!node) return;
    if (node.type === "checkbox") node.checked = Boolean(value);
    else node.value = value == null ? "" : String(value);
  }

  function fillPoiRows(items) {
    const list = $("#poiList");
    list.replaceChildren();
    items.forEach((item) => {
      window.addPoi?.();
      const row = list.lastElementChild;
      if (!row) return;
      row.dataset.basketItemId = item.basketItemId;
      row.dataset.solverPoiId = item.solverPoiId;
      $(".p-name", row).value = item.name || "";
      $(".p-lat", row).value = item.lat ?? "";
      $(".p-lng", row).value = item.lng ?? "";
      $(".p-adcode", row).value = item.adcode || "";
      $(".p-kind", row).value = item.category === "food" ? "food" : "sight";
      $(".p-stay", row).value = item.stayMin || X.defaultStayMin(item.category);
      $(".p-must", row).checked = Boolean(item.mustGo);
      $(".p-day", row).value = "";
      $(".p-day", row).disabled = true;
      $(".p-open", row).value = item.hoursInput?.openTime || "";
      $(".p-close", row).value = item.hoursInput?.closeTime || "";
      const hint = $(".p-hours-hint", row);
      if (hint) {
        hint.textContent = item.referenceHours?.rawText
          ? `第三方参考“${item.referenceHours.rawText}”不会自动当成你的当日声明；确认适用后请手动填写时间。`
          : "营业时间留空表示未取得可靠数据，不会默认按全天开放。";
      }
    });
    window.renumber?.();
  }

  function showStayDefaultNote(count) {
    let note = $("#xwyDefaultStayNote");
    if (!count) {
      note?.remove();
      return;
    }
    if (!note) {
      note = el("div", {
        id: "xwyDefaultStayNote",
        class: "status-banner status-indeterminate",
      });
      const submitRow = $("#submit")?.closest("div");
      submitRow?.parentElement?.insertBefore(note, submitRow);
    }
    note.replaceChildren(el("p", {
      class: "sub",
      text: `有 ${count} 个地点使用默认停留时间（景点 120 分钟、美食 90 分钟），可逐项修改后再生成。`,
    }));
  }

  function importDraft(draft, { confirmDirty = false } = {}) {
    if (!draft) return { ok: false, reason: "missing" };
    if (!X.isDraftValid(draft)) {
      basketMode = false;
      showBanner("cancelled", "清单草稿已过期", [
        "草稿超过 24 小时，未覆盖当前表单；本次清单仍保留，可返回发现页重新生成草稿。",
      ], el("a", { class: "btn ghost tiny", href: "/explore/", text: "返回发现页" }));
      return { ok: false, reason: "expired" };
    }

    if (confirmDirty && formDirty && importedDraftId !== draft.draftId) {
      const ok = window.confirm("重新导入会覆盖当前未生成方案的表单修改，是否继续？");
      if (!ok) return { ok: false, reason: "confirm_cancelled" };
    }

    const all = basketStore.rawList();
    const ids = new Set(draft.basketItemIds || []);
    const items = all.filter((x) => ids.has(x.basketItemId));
    const missingCount = Math.max(0, (draft.basketItemIds || []).length - items.length);

    if (!items.length) {
      basketMode = false;
      importedDraftId = draft.draftId;
      importedBasketIds = [];
      showBanner("cancelled", "草稿中的地点已不存在", [
        "没有可导入的清单条目，未覆盖 solver 原始表单。可返回发现页重新选择。",
      ], el("a", { class: "btn ghost tiny", href: "/explore/", text: "返回发现页" }));
      return { ok: false, reason: "empty" };
    }

    basketMode = true;
    importedDraftId = draft.draftId;
    importedBasketIds = items.map((x) => x.basketItemId);

    setInput("#city", draft.city);
    setInput("#adcode", draft.adcode || "");
    setInput("#date", draft.startDate || X.defaultStartDate());
    setInput("#days", "1");
    const days = $("#days");
    if (days) days.disabled = true;
    setInput("#startName", draft.startName);
    setInput("#startLat", draft.startLat);
    setInput("#startLng", draft.startLng);
    setInput("#taxi", draft.taxiAllowed !== false);
    setInput("#walkMax", draft.walkMaxM || 3000);
    setInput("#walkBudget", draft.walkBudgetM || 6000);

    fillPoiRows(items);
    const defaultCount = items.filter((x) => x.stayMinSource === "default").length;
    showStayDefaultNote(defaultCount);

    const lines = [`已从本次清单导入 ${items.length} 个地点。请确认日期、起点、交通和停留时间后生成路线。`];
    if (missingCount) lines.push(`${missingCount} 个清单条目已不存在或被移除，已自动跳过。`);
    showBanner("feasible", "清单草稿已导入", lines,
      el("a", { class: "btn ghost tiny", href: "/explore/", text: "返回清单修改" }));

    formDirty = false;
    return { ok: true, draft, items };
  }

  function collectRequest() {
    const city = $("#city").value.trim();
    const startName = $("#startName").value.trim();
    const startLat = Number($("#startLat").value);
    const startLng = Number($("#startLng").value);
    const startDate = $("#date").value;
    const topAdcode = $("#adcode").value.trim() || null;

    if (!city) throw new Error("请填写目标城市。");
    if (!startName || !Number.isFinite(startLat) || !Number.isFinite(startLng)) {
      throw new Error("请补全起点名称和有效经纬度。");
    }
    if (!startDate || !X.isoWeekday(startDate)) throw new Error("请选择有效出发日期。");

    const now = new Date();
    const todayLocal = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(now.getDate()).padStart(2, "0")}`;
    if (startDate === todayLocal && (now.getHours() > 9 || (now.getHours() === 9 && now.getMinutes() > 0))) {
      throw new Error("当天行程需在 09:00 前开始；请改选明天。");
    }

    const rows = $$("#poiList .poi");
    const pois = rows.map((row) => {
      const name = $(".p-name", row).value.trim();
      const lat = Number($(".p-lat", row).value);
      const lng = Number($(".p-lng", row).value);
      if (!name || !Number.isFinite(lat) || !Number.isFinite(lng)) return null;

      const openTime = $(".p-open", row).value;
      const closeTime = $(".p-close", row).value;
      let hoursInput = null;
      if (openTime || closeTime) {
        hoursInput = { openTime, closeTime };
        if (!X.validHoursInput(hoursInput)) {
          throw new Error("请输入合法的同日时间段，且关门时间晚于开门时间；暂不支持跨午夜。");
        }
      }

      const poiId = row.dataset.solverPoiId;
      if (!poiId) throw new Error(`地点“${name}”缺少稳定 ID，请从发现页清单重新导入。`);

      return {
        poiId,
        name,
        lat,
        lng,
        adcode: $(".p-adcode", row).value.trim() || null,
        kind: $(".p-kind", row).value === "food" ? "food" : "sight",
        stayMin: Number($(".p-stay", row).value || X.defaultStayMin($(".p-kind", row).value)),
        mustGo: $(".p-must", row).checked,
        dayIndex: null,
        openWindow: X.buildOpenWindow(hoursInput, startDate),
      };
    }).filter(Boolean);

    if (!pois.length) throw new Error("至少添加一个有效地点（名称和经纬度）。");
    const ids = new Set();
    for (const poi of pois) {
      if (ids.has(poi.poiId)) throw new Error(`清单中存在重复地点 ID：${poi.poiId}`);
      ids.add(poi.poiId);
    }

    return {
      city,
      adcode: topAdcode,
      startDate,
      dayCount: 1,
      taxiAllowed: $("#taxi").checked,
      walkMaxM: Number($("#walkMax").value),
      walkBudgetM: Number($("#walkBudget").value),
      start: { name: startName, lat: startLat, lng: startLng, adcode: topAdcode },
      pois,
    };
  }

  function applyCapacity(error) {
    if (!basketMode || !error) return;
    basketStore.applyCapacity(error);
    const count = error.unplacedPoiIds?.length || error.diagnostics?.length || 0;
    showBanner("infeasible", "有地点未能放入当天容量", [
      `已将 ${count} 个地点的容量诊断回填到本地清单。可减少点数、缩短停留、允许打车或更换起点后重试。`,
    ], el("a", { class: "btn ghost tiny", href: "/explore/", text: "回清单调整" }));
  }

  function maybeAutorun(importState) {
    const params = new URLSearchParams(location.search);
    if (params.get("plan")) return;
    const nonce = params.get("autorun");
    if (!nonce) return;
    if (!importState?.ok) return;

    const session = pendingStorage();
    const pending = session ? X.readPendingPlan(session) : null;
    if (pending) {
      showPendingBanner(pending);
      return;
    }

    let body;
    try {
      body = collectRequest();
    } catch (err) {
      showAutorunBlocked("还不能自动生成路线", err.message || "请检查起点、日期和营业时间后手动生成。");
      return;
    }

    const decision = X.consumeAutorunNonce(localStorage, nonce);
    if (!decision.consumed) {
      if (decision.reason === "storage_error") {
        showAutorunBlocked(
          "自动运行状态无法保存",
          "浏览器阻止了本地存储写入。为避免刷新后重复提交，本次未自动生成；可检查存储权限后手动点击“生成路线”。"
        );
      } else {
        showAutorunBlocked(
          "该自动生成链接已使用",
          "为避免重复创建方案，同一链接不会再次自动提交。可在确认参数后手动点击“生成路线”，或返回清单重新生成。"
        );
      }
      return;
    }

    if (!window.XWYPlan?.submit) {
      showAutorunBlocked("自动求解尚未就绪", "请手动点击“生成路线”。");
      return;
    }
    window.XWYPlan.submit({
      body,
      source: "autorun",
      draftId: importState.draft?.draftId || importedDraftId,
    });
  }

  function markDirty() {
    formDirty = true;
    if (basketMode) basketStore.clearCapacity();
    window.XWYPlan?.exitResultFocus?.({ user: true });
  }

  document.addEventListener("input", (event) => {
    if (event.target.closest?.("section.card")) markDirty();
  }, true);
  document.addEventListener("change", (event) => {
    if (event.target.closest?.("section.card")) markDirty();
  }, true);

  window.addEventListener("storage", (event) => {
    if (event.key !== X.KEYS.draft || !event.newValue) return;
    let next;
    try { next = JSON.parse(event.newValue); } catch { return; }
    if (!next?.draftId || next.draftId === importedDraftId) return;
    importDraft(next, { confirmDirty: true });
  });

  function isEmbeddedWorkspace() {
    try {
      return new URLSearchParams(location.search).get("embed") === "1" && window.parent !== window;
    } catch {
      return false;
    }
  }

  document.addEventListener("click", (event) => {
    const link = event.target.closest?.('a[href="/explore/"], a[href^="/explore/?"]');
    if (!link || !isEmbeddedWorkspace()) return;
    event.preventDefault();
    window.parent.postMessage({ type: "xwy:return-basket" }, location.origin);
  }, true);

  window.XWYBridge = {
    isBasketImported: () => basketMode,
    importedDraftId: () => importedDraftId,
    collectRequest,
    applyCapacity,
    showPending: showPendingBanner,
    importLatest: () => importDraft(draftStore.get()),
  };

  function initializeFromUrl() {
    const params = new URLSearchParams(location.search);
    if (params.get("plan")) return { ok: false, reason: "plan_resume", planId: params.get("plan") };

    const queryDraftId = params.get("draft");
    const draft = draftStore.get();
    if (draft && (!queryDraftId || draft.draftId === queryDraftId)) {
      return importDraft(draft);
    }
    if (queryDraftId && (!draft || draft.draftId !== queryDraftId)) {
      showBanner("cancelled", "未找到对应草稿", [
        "本机只保留最近一份 24 小时草稿。可返回发现页重新生成。",
      ], el("a", { class: "btn ghost tiny", href: "/explore/", text: "返回发现页" }));
      return { ok: false, reason: "draft_missing" };
    }
    return { ok: false, reason: "no_draft" };
  }

  const initialState = initializeFromUrl();
  window.XWYBridge.initialState = initialState;
  maybeAutorun(initialState);
})();
