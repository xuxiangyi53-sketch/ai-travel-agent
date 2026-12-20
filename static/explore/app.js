/* 巷味旅行 M1 发现页交互。所有用户文本均通过 textContent 渲染。 */
(function () {
  "use strict";
  const X = window.XWYExplore;
  const $ = (sel, root = document) => root.querySelector(sel);

  const cityInput = $("#cityInput");
  const adcodeInput = $("#adcodeInput");
  const targetCityInput = $("#targetCityInput");
  const targetAdcodeInput = $("#targetAdcodeInput");
  const basketCount = $("#basketCount");
  const favCount = $("#favCount");
  const resultGrid = $("#resultGrid");
  const searchNotice = $("#searchNotice");
  const loadMoreBtn = $("#loadMoreBtn");

  const favorites = new X.FavoritesStore(localStorage);
  const basket = new X.BasketStore(localStorage);
  const drafts = new X.DraftStore(localStorage);

  const LAST_CITY_KEY = "xwy_explore_last_city_v1";
  const catalog = { data: null };
  const query = {
    city: "普洱市", adcode: "", category: "sight", primaryKey: null,
    secondaryKey: null, facets: {}, preferences: [], page: 1, pageSize: 20,
  };
  let lastResponse = null;
  let searchToken = 0;

  function h(tag, attrs = {}, children = []) {
    if (attrs == null || Array.isArray(attrs) || typeof attrs !== "object" || attrs instanceof Node) {
      children = attrs;
      attrs = {};
    }
    const node = document.createElement(tag);
    for (const [key, value] of Object.entries(attrs)) {
      if (value == null || value === false) continue;
      if (key === "class") node.className = value;
      else if (key === "text") node.textContent = value;
      else if (key === "html") continue; // 明确不支持 HTML 字符串
      else if (key.startsWith("on") && typeof value === "function") {
        node.addEventListener(key.slice(2).toLowerCase(), value);
      } else if (key === "dataset") {
        Object.assign(node.dataset, value);
      } else if (key in node && key !== "list") {
        node[key] = value;
      } else {
        node.setAttribute(key, value);
      }
    }
    const list = (Array.isArray(children) ? children : [children]).flat(Infinity);
    for (const child of list) {
      if (child == null || child === false) continue;
      node.appendChild(typeof child === "string" || typeof child === "number"
        ? document.createTextNode(String(child)) : child);
    }
    return node;
  }

  function toast(message, actionLabel, action) {
    const box = $("#toast");
    box.replaceChildren(document.createTextNode(message));
    if (actionLabel && action) {
      const btn = h("button", {
        class: "btn tiny ghost", style: "margin-left:10px",
        onclick: () => { action(); box.hidden = true; },
      }, actionLabel);
      box.appendChild(btn);
    }
    box.hidden = false;
    clearTimeout(toast._timer);
    toast._timer = setTimeout(() => { box.hidden = true; }, 3600);
  }

  function openDrawer(id) {
    $(`#${id}`).setAttribute("aria-hidden", "false");
  }
  function closeDrawer(id) {
    $(`#${id}`).setAttribute("aria-hidden", "true");
  }

  function photoOrInitial(name, photoUrl, variant = "list") {
    const displayName = String(name || "未命名");
    const initial = Array.from(displayName)[0] || "·";
    const safeUrl = X.isSafePhotoUrl(photoUrl, location.href);
    const className = variant === "card" ? "poi-photo" : "list-thumb";
    if (!safeUrl) {
      return h("div", {
        class: `${className} is-fallback`,
        "aria-label": `${displayName}暂无图片，显示首字`,
      }, initial);
    }
    const img = h("img", {
      class: className,
      src: safeUrl,
      alt: displayName,
      loading: "lazy",
      referrerPolicy: "no-referrer",
    });
    img.addEventListener("error", () => {
      img.replaceWith(photoOrInitial(displayName, null, variant));
    }, { once: true });
    return img;
  }

  document.querySelectorAll("[data-close]").forEach((btn) => {
    btn.addEventListener("click", () => closeDrawer(btn.dataset.close));
  });

  function selectedChipInfo(key) {
    const facetMap = {
      fee_free: ["fee", "free"], fee_paid: ["fee", "paid"],
      environment_indoor: ["environment", "indoor"], environment_outdoor: ["environment", "outdoor"],
      cost_low: ["costLevel", "low"], cost_mid: ["costLevel", "mid"], cost_high: ["costLevel", "high"],
      flavor_spicy: ["flavor", "spicy"], flavor_light: ["flavor", "light"],
      reservation_required: ["reservation", "required"],
      queue_or_reservation: ["serviceNotice", "queue_or_reservation"],
    };
    if (facetMap[key]) return { type: "facet", dimension: facetMap[key][0], value: facetMap[key][1] };
    return { type: "preference" };
  }

  function isChipSelected(key) {
    const info = selectedChipInfo(key);
    if (info.type === "facet") return query.facets[info.dimension] === info.value;
    return query.preferences.includes(key);
  }

  function toggleChip(key) {
    const info = selectedChipInfo(key);
    const selectedCount = Object.keys(query.facets).length + query.preferences.length;
    if (info.type === "facet") {
      if (query.facets[info.dimension] === info.value) delete query.facets[info.dimension];
      else {
        const replacing = Boolean(query.facets[info.dimension]);
        if (!replacing && selectedCount >= 3) return toast("互斥筛选和偏好最多选择 3 个。");
        query.facets[info.dimension] = info.value;
      }
    } else {
      const idx = query.preferences.indexOf(key);
      if (idx >= 0) query.preferences.splice(idx, 1);
      else {
        if (selectedCount >= 3) return toast("互斥筛选和偏好最多选择 3 个。");
        query.preferences.push(key);
      }
    }
    query.page = 1;
    runSearch();
    renderFilters();
  }

  function renderFilters() {
    if (!catalog.data) return;
    const cat = catalog.data.categories.find((c) => c.key === query.category);
    $("#categoryTabs").replaceChildren(...catalog.data.categories.map((c) =>
      h("button", {
        class: `tab${c.key === query.category ? " active" : ""}`,
        role: "tab", "aria-selected": c.key === query.category,
        onclick: () => {
          query.category = c.key;
          query.primaryKey = c.primaryGroups[0]?.key || null;
          query.secondaryKey = null;
          query.facets = {}; query.preferences = []; query.page = 1;
          renderFilters(); runSearch();
        },
      }, c.label)
    ));

    $("#primaryChips").replaceChildren(...cat.primaryGroups.map((g) =>
      h("button", {
        class: `chip${g.key === query.primaryKey ? " active" : ""}`,
        onclick: () => {
          query.primaryKey = g.key; query.secondaryKey = null; query.page = 1;
          renderFilters(); runSearch();
        },
      }, g.label)
    ));

    const activeGroup = cat.primaryGroups.find((g) => g.key === query.primaryKey);
    $("#secondaryChips").replaceChildren(
      h("button", {
        class: `chip${!query.secondaryKey ? " active" : ""}`,
        onclick: () => { query.secondaryKey = null; query.page = 1; renderFilters(); runSearch(); },
      }, "不限"),
      ...(activeGroup?.secondaries || []).map((s) =>
        h("button", {
          class: `chip${s.key === query.secondaryKey ? " active" : ""}`,
          onclick: () => { query.secondaryKey = s.key; query.page = 1; renderFilters(); runSearch(); },
        }, s.label)
      )
    );

    const chips = catalog.data.chips.filter((c) => c.group === `${query.category}_filters`);
    $("#optionChips").replaceChildren(...chips.map((c) =>
      h("button", {
        class: `chip${isChipSelected(c.key) ? " active" : " muted"}`,
        "aria-pressed": isChipSelected(c.key),
        title: c.tooltip,
        onclick: () => toggleChip(c.key),
      }, c.label)
    ));
  }

  function warningText(code) {
    return ({
      city_mismatch: "结果城市与当前筛选城市不一致",
      missing_coordinate: "缺少坐标，暂不能加入路线",
      adcode_missing: "城市编码缺失，将按城市名继续",
      possible_duplicate: "可能与清单中的地点重复",
      default_stay: "使用默认停留时长",
      reference_hours_unverified: "参考营业时间需确认",
      meal_period_local_only: "用餐时段仅为备注，不参与排程",
      adcode_missing_item: "缺少 adcode，solver 可能无法做跨城诊断",
      out_of_city: "与目标规划城市不一致",
      city_unverified: "城市待确认",
      invalid_hours: "营业时间无效或跨午夜",
      missing_location: "缺少有效坐标",
      invalid_coordinates: "坐标超出范围",
    })[code] || code;
  }

  function poiCard(item) {
    const faved = favorites.has(item.dedupeKey);
    const inBasket = Boolean(basket.rawList().find((x) => x.dedupeKey === item.dedupeKey));
    const photo = photoOrInitial(item.name, item.photoUrl, "card");
    const chips = [
      ...(item.chips || []).slice(0, 4).map((c) => h("span", { class: "mini-chip" }, c.label)),
      ...(item.warnings || []).slice(0, 2).map((w) =>
        h("span", { class: `mini-chip ${w === "missing_coordinate" ? "err" : "warn"}` }, warningText(w))
      ),
    ];
    return h("article", { class: "poi-card" }, [
      photo,
      h("div", { class: "poi-body" }, [
        h("div", { class: "poi-title" }, [
          h("h3", { text: item.name }),
          h("button", {
            class: `heart${faved ? " active" : ""}`,
            type: "button",
            dataset: { action: "toggle-favorite" },
            "aria-label": faved ? "取消收藏" : "加入收藏",
            "aria-pressed": faved,
            title: faved ? "取消收藏" : "收藏",
            onclick: (e) => {
              e.stopPropagation();
              if (favorites.has(item.dedupeKey)) {
                favorites.remove(item.dedupeKey);
                toast("已取消收藏，本次清单中的地点仍保留。", "撤销", () => favorites.upsert(item));
              } else {
                favorites.upsert(item);
                toast("已加入收藏夹", "撤销", () => favorites.remove(item.dedupeKey));
              }
              refreshCounts(); renderResults(); renderFavorites();
            },
          }, faved ? "♥" : "♡"),
        ]),
        h("div", { class: "poi-meta", text: [item.cityName, item.districtName, item.address].filter(Boolean).join(" · ") || "地址待补充" }),
        h("div", { class: "poi-chips" }, chips),
        h("div", { class: "card-actions" }, [
          h("button", {
            class: "btn ghost", type: "button",
            dataset: { action: "add-basket" },
            disabled: item.locationStatus !== "ok" || inBasket,
            onclick: () => addToBasket(item),
          }, inBasket ? "已在清单" : "加入本次"),
          h("button", {
            class: "btn primary", type: "button",
            dataset: { action: "favorite" },
            onclick: () => { favorites.upsert(item); refreshCounts(); renderFavorites(); toast("已加入收藏夹"); },
          }, "收藏"),
        ]),
      ]),
    ]);
  }

  function renderResults() {
    if (!lastResponse) return;
    resultGrid.replaceChildren();
    const items = lastResponse.items || [];
    if (!items.length) {
      resultGrid.appendChild(h("div", { class: "empty" }, [
        h("strong", { text: "没有找到完全匹配的地点" }),
        h("p", { text: lastResponse.relaxedFilters?.applied
          ? "已自动放宽筛选，仍无结果。可以清空筛选或手动添加地点。"
          : "换个分类、关键词，或手动添加地点。" }),
      ]));
    } else {
      resultGrid.append(...items.map(poiCard));
    }
    loadMoreBtn.hidden = !lastResponse.hasMore;
    const notices = [];
    if (lastResponse.warnings?.includes("adcode_missing")) notices.push("当前城市缺少有效 adcode，将主要按城市名搜索。");
    if (lastResponse.warnings?.includes("city_mismatch")) notices.push("部分结果与目标城市编码不一致，加入前请核对城市。");
    if (lastResponse.relaxedFilters?.applied) {
      const removed = [
        ...(lastResponse.relaxedFilters.removedPreferences || []).map((k) => catalog.data?.chips.find((c) => c.key === k)?.label || k),
        lastResponse.relaxedFilters.removedSecondary,
      ].filter(Boolean).join("、");
      notices.push(`已自动放宽：${removed || "部分筛选"}。`);
    }
    if (notices.length) {
      searchNotice.hidden = false;
      searchNotice.className = "notice";
      searchNotice.replaceChildren(...notices.map((text, i) => h("div", { text: `${i ? " " : ""}${text}` })));
    } else searchNotice.hidden = true;
  }

  async function runSearch(append = false) {
    if (!query.city.trim()) {
      searchNotice.hidden = false;
      searchNotice.className = "notice error";
      searchNotice.textContent = "请先填写搜索城市。";
      resultGrid.replaceChildren();
      return;
    }
    const token = ++searchToken;
    if (!append) {
      resultGrid.replaceChildren(h("div", { class: "empty", text: "正在搜索…" }));
      loadMoreBtn.hidden = true;
    } else loadMoreBtn.textContent = "加载中…";

    try {
      const resp = await fetch("/api/explore/search", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ...query, adcode: query.adcode || null }),
      });
      const data = await resp.json().catch(() => ({}));
      if (token !== searchToken) return;
      if (!resp.ok) {
        throw Object.assign(new Error(data.message || data.error || "搜索失败"), { data });
      }
      if (append && lastResponse) {
        data.items = [...(lastResponse.items || []), ...data.items];
        data.page = query.page;
      }
      lastResponse = data;
      renderResults();
    } catch (err) {
      if (token !== searchToken) return;
      lastResponse = { items: [], warnings: [], relaxedFilters: {} };
      searchNotice.hidden = false;
      searchNotice.className = "notice error";
      searchNotice.textContent = err.message || "搜索服务暂时不可用，也可以手动添加地点。";
      renderResults();
    } finally {
      loadMoreBtn.textContent = "加载更多";
    }
  }

  function refreshCounts() {
    basketCount.textContent = String(basket.count());
    favCount.textContent = String(favorites.list().length);
  }

  function addToBasket(poi, source = "search_direct", favoriteId = null) {
    try {
      const result = basket.add(poi, { source, favoriteId });
      refreshCounts(); renderBasket();
      if (result.duplicate) toast("该地点已在本次清单中。");
      else toast("已加入本次清单", "查看清单", () => openDrawer("basketDrawer"));
    } catch (err) {
      if (err.code === "BASKET_FULL") toast("单日最多 6 个点，可先移除一个地点。");
      else toast(err.message || "加入清单失败");
    }
  }

  function renderFavorites() {
    const root = $("#favList");
    root.replaceChildren();
    const items = favorites.list();
    if (!items.length) {
      root.appendChild(h("div", { class: "empty", text: "还没有收藏。搜索结果点爱心即可跨城保存。" }));
      return;
    }
    for (const fav of items) {
      const identity = fav.identity || {};
      root.appendChild(h("article", { class: "fav-item" }, [
        h("div", { class: "item-head" }, [
          photoOrInitial(identity.name || "未命名", fav.photoUrl || identity.photoUrl, "list"),
          h("div", { class: "item-copy" }, [
            h("strong", { text: identity.name || "未命名" }),
            h("div", { class: "poi-meta", text: [identity.cityName, identity.address].filter(Boolean).join(" · ") }),
          ]),
        ]),
        h("div", { class: "item-actions" }, [
          h("button", { class: "btn primary tiny", type: "button", onclick: () => { addToBasket(fav, "favorite", fav.favoriteId); } }, "加入本次"),
          h("button", { class: "btn ghost tiny", type: "button", onclick: () => {
            if (identity.address) { navigator.clipboard?.writeText(identity.address); toast("地址已复制"); }
            else toast("该收藏暂无详细地址");
          } }, "查看地址"),
          h("button", { class: "btn text tiny danger", type: "button", onclick: () => {
            favorites.remove(fav.dedupeKey); renderFavorites(); refreshCounts();
            toast("已取消收藏，本次清单中的地点仍保留。");
          } }, "取消收藏"),
        ]),
      ]));
    }
  }

  const MEAL_LABELS = [
    ["", "无用餐备注"], ["breakfast", "早餐"], ["lunch", "午餐"],
    ["afternoon_tea", "下午茶"], ["dinner", "晚餐"], ["night_snack", "夜宵"],
  ];

  function basketItemNode(item, targetCity) {
    const alerts = [];
    for (const code of item.blockers || []) alerts.push(["err", warningText(code)]);
    for (const code of item.warnings || []) {
      if (code === "meal_period_local_only" && !item.mealPeriodNote && !item.mealPeriod) continue;
      alerts.push(["warn", warningText(code)]);
    }
    if (item.capacityRejected) {
      const d = item.lastCapacityDiagnostic || {};
      alerts.push(["err", `容量不足未放入：约 ${d.distanceM ? (d.distanceM / 1000).toFixed(1) : "?"} km，停留 ${d.staySec ? Math.round(d.staySec / 60) : item.stayMin} 分钟。可移除、缩短停留、允许打车或更换起点。`]);
    }

    const stayInput = h("input", { type: "number", min: "5", max: "480", value: item.stayMin, "aria-label": "停留分钟", dataset: { field: "stay" } });
    const mustInput = h("input", { type: "checkbox", checked: item.mustGo, "aria-label": "必去", dataset: { field: "must" } });
    const mealSelect = h("select", { "aria-label": "用餐时段", dataset: { field: "meal" } },
      MEAL_LABELS.map(([value, label]) => h("option", { value, selected: (item.mealPeriod || "") === value }, label))
    );
    const mealNote = h("input", { value: item.mealPeriodNote || "", placeholder: "用餐备注，仅本地可见", dataset: { field: "meal-note" } });
    const openInput = h("input", { type: "time", value: item.hoursInput?.openTime || "", "aria-label": "开门时间", dataset: { field: "open-time" } });
    const closeInput = h("input", { type: "time", value: item.hoursInput?.closeTime || "", "aria-label": "关门时间", dataset: { field: "close-time" } });

    const commit = (patch) => {
      try {
        basket.update(item.basketItemId, patch);
        refreshCounts();
        renderBasket();
      } catch (err) {
        toast(err.code === "PHOTO_STORAGE_FULL"
          ? "本地存储已满，请删除部分收藏或清单后重试。"
          : (err.message || "保存修改失败。"));
      }
    };
    stayInput.addEventListener("change", () => commit({ stayMin: Math.max(5, Number(stayInput.value) || 120), stayMinSource: "user" }));
    mustInput.addEventListener("change", () => commit({ mustGo: mustInput.checked }));
    mealSelect.addEventListener("change", () => commit({ mealPeriod: mealSelect.value || null }));
    mealNote.addEventListener("change", () => commit({ mealPeriodNote: mealNote.value || null }));
    const commitHours = () => {
      const hours = openInput.value || closeInput.value
        ? { openTime: openInput.value, closeTime: closeInput.value } : null;
      commit({ hoursInput: hours });
    };
    openInput.addEventListener("change", commitHours);
    closeInput.addEventListener("change", commitHours);

    return h("article", { class: "basket-item" }, [
      h("div", { class: "item-head" }, [
        photoOrInitial(item.name, item.photoUrl, "list"),
        h("div", { class: "item-copy" }, [
          h("strong", { text: item.name }),
          h("div", { class: "poi-meta", text: [item.cityName, item.address].filter(Boolean).join(" · ") }),
        ]),
        h("button", { class: "btn text tiny danger item-remove", type: "button", onclick: () => {
          basket.remove(item.basketItemId); refreshCounts(); renderBasket(); renderResults();
        } }, "移除"),
      ]),
      h("div", { class: "editor-grid three" }, [
        h("label", ["停留分钟", stayInput]),
        h("label", ["必去", h("span", { class: "check" }, [mustInput, h("span", { text: item.mustGo ? "是" : "否" })])]),
        h("label", ["用餐备注", mealSelect]),
      ]),
      h("div", { class: "editor-grid" }, [
        h("label", ["备注文本（不参与排程）", mealNote]),
        h("div", { class: "grid2" }, [
          h("label", ["开门", openInput]),
          h("label", ["关门", closeInput]),
        ]),
      ]),
      alerts.map(([type, text]) => h("div", { class: `alert ${type}`, text })),
    ]);
  }

  function currentTargetCity() {
    return { name: targetCityInput.value.trim(), adcode: targetAdcodeInput.value.trim() || null };
  }

  function renderBasket() {
    const root = $("#basketList");
    const target = currentTargetCity();
    const items = basket.list(target);
    root.replaceChildren();
    if (!items.length) {
      root.appendChild(h("div", { class: "empty", text: "清单还是空的。搜索后点击“加入本次”，或手动添加地点。" }));
    } else {
      if (items.some((x) => x.stayMinSource === "default")) {
        root.appendChild(h("div", { class: "alert warn", text: `有 ${items.filter((x) => x.stayMinSource === "default").length} 个地点使用默认停留时间（景点 120 分钟、美食 90 分钟），可逐项修改。` }));
      }
      root.append(...items.map((item) => basketItemNode(item, target)));
    }
    $("#basketSummary").textContent = `已加入 ${items.length}/${X.MAX_BASKET_ITEMS} 个点。默认停留下单日通常适合 3–4 个点，最终以 solver 结果为准。`;
    const generateBtn = $("#generateDraftBtn");
    if (generateBtn && !generateBtn.dataset.loading) {
      generateBtn.textContent = items.length ? `生成路线（${items.length} 个点）` : "生成路线";
    }
  }

  function syncCityInputs() {
    const saved = JSON.parse(localStorage.getItem(LAST_CITY_KEY) || "{}");
    if (saved.city) {
      cityInput.value = saved.city;
      adcodeInput.value = saved.adcode || "";
      targetCityInput.value = saved.targetCity || saved.city;
      targetAdcodeInput.value = saved.targetAdcode || saved.adcode || "";
      query.city = saved.city; query.adcode = saved.adcode || "";
    } else {
      targetCityInput.value = cityInput.value;
      targetAdcodeInput.value = adcodeInput.value;
    }
  }
  function saveCity() {
    localStorage.setItem(LAST_CITY_KEY, JSON.stringify({
      city: cityInput.value.trim(), adcode: adcodeInput.value.trim(),
      targetCity: targetCityInput.value.trim(), targetAdcode: targetAdcodeInput.value.trim(),
    }));
  }

  $("#searchForm")?.addEventListener("submit", (e) => e.preventDefault());
  cityInput.addEventListener("change", () => {
    query.city = cityInput.value.trim(); query.adcode = adcodeInput.value.trim(); query.page = 1;
    if (!targetCityInput.value) targetCityInput.value = query.city;
    if (!targetAdcodeInput.value) targetAdcodeInput.value = query.adcode;
    saveCity(); runSearch(); renderBasket();
  });
  adcodeInput.addEventListener("change", () => { cityInput.dispatchEvent(new Event("change")); });
  targetCityInput.addEventListener("change", () => { saveCity(); renderBasket(); });
  targetAdcodeInput.addEventListener("change", () => { saveCity(); renderBasket(); });

  $("#locateCityBtn").addEventListener("click", () => {
    if (!navigator.geolocation) return toast("浏览器不支持定位，请手动输入城市。");
    navigator.geolocation.getCurrentPosition(async (pos) => {
      try {
        const resp = await fetch(`/api/explore/reverse-geocode?lat=${pos.coords.latitude}&lng=${pos.coords.longitude}`);
        const data = await resp.json();
        if (!resp.ok) throw new Error(data.error);
        cityInput.value = data.cityName || data.name || cityInput.value;
        adcodeInput.value = data.adcode || "";
        cityInput.dispatchEvent(new Event("change"));
      } catch {
        toast("已获得坐标，但未能反查城市，请手动填写。");
      }
    }, () => toast("未获得定位权限。"), { enableHighAccuracy: true, timeout: 8000 });
  });

  $("#basketBtn").addEventListener("click", () => { renderBasket(); openDrawer("basketDrawer"); });
  $("#favBtn").addEventListener("click", () => { renderFavorites(); openDrawer("favDrawer"); });
  $("#clearFiltersBtn").addEventListener("click", () => {
    query.secondaryKey = null; query.facets = {}; query.preferences = []; query.page = 1;
    renderFilters(); runSearch();
  });
  loadMoreBtn.addEventListener("click", () => { query.page += 1; runSearch(true); });
  $("#clearBasketBtn").addEventListener("click", () => {
    if (!basket.count()) return;
    if (confirm("确定清空本次清单吗？收藏夹不会被清空。")) {
      basket.clear(); refreshCounts(); renderBasket(); renderResults();
    }
  });

  $("#exportFavBtn").addEventListener("click", () => {
    const payload = { schemaVersion: 1, exportedAt: X.nowIso(), favorites: favorites.list() };
    const blob = new Blob([JSON.stringify(payload, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const a = h("a", { href: url, download: `xiangwei-favorites-${new Date().toISOString().slice(0, 10).replace(/-/g, "")}.json` });
    document.body.appendChild(a); a.click(); a.remove(); URL.revokeObjectURL(url);
  });

  $("#startGeocodeBtn").addEventListener("click", async () => {
    const address = $("#startNameInput").value.trim();
    const city = targetCityInput.value.trim();
    if (!address) return toast("请先输入起点名称或地址。");
    $("#startGeoHint").textContent = "解析中…";
    try {
      const resp = await fetch(`/solver/geocode?address=${encodeURIComponent(address)}&city=${encodeURIComponent(city)}`);
      const data = await resp.json();
      if (!resp.ok) throw new Error(data.error || "未找到地址");
      $("#startLatInput").value = data.lat; $("#startLngInput").value = data.lng;
      if (data.adcode) $("#targetAdcodeInput").value = data.adcode;
      $("#startGeoHint").textContent = data.address || "已解析";
      saveCity();
    } catch (err) {
      $("#startGeoHint").textContent = `解析失败：${err.message}，也可手动填写坐标。`;
    }
  });

  $("#generateDraftBtn").addEventListener("click", () => {
    const generateBtn = $("#generateDraftBtn");
    if (generateBtn.disabled || generateBtn.dataset.loading) return;

    const target = currentTargetCity();
    saveCity();
    const items = basket.list(target);
    if (!items.length) return toast("请先加入至少一个地点。");
    const blocked = items.filter((x) => (x.blockers || []).length);
    if (blocked.length) {
      renderBasket();
      return toast(`有 ${blocked.length} 个地点需要处理后才能生成路线。`);
    }
    const startName = $("#startNameInput").value.trim();
    const startLatText = $("#startLatInput").value.trim();
    const startLngText = $("#startLngInput").value.trim();
    const startLat = Number(startLatText);
    const startLng = Number(startLngText);
    const startDate = $("#draftDateInput").value;
    if (!target.name) return toast("请填写目标规划城市。");
    if (!startName || !startLatText || !startLngText
      || !Number.isFinite(startLat) || !Number.isFinite(startLng)
      || Math.abs(startLat) > 90 || Math.abs(startLng) > 180) {
      return toast("请补全起点名称和有效经纬度，或点击解析起点地址。");
    }
    if (!startDate) return toast("请选择出发日期。");

    generateBtn.dataset.loading = "1";
    generateBtn.disabled = true;
    generateBtn.textContent = "正在生成路线…";
    try {
      const draft = drafts.begin({
        city: target.name,
        adcode: target.adcode,
        startName, startLat, startLng,
        startAdcode: target.adcode,
        startDate,
        taxiAllowed: $("#taxiInput").checked,
        walkMaxM: Number($("#walkMaxInput").value || 3000),
        walkBudgetM: Number($("#walkBudgetInput").value || 6000),
        basketItemIds: items.map((x) => x.basketItemId),
      });
      const nonce = X.createAutorunNonce();
      const solverUrl = `/solver/?draft=${encodeURIComponent(draft.draftId)}&autorun=${encodeURIComponent(nonce)}`;
      const embedded = new URLSearchParams(location.search).get("embed") === "1" && window.parent !== window;
      if (embedded) {
        window.parent.postMessage({
          type: "xwy:autorun",
          draftId: draft.draftId,
          nonce,
        }, location.origin);
      } else {
        location.href = solverUrl;
      }
    } catch (err) {
      delete generateBtn.dataset.loading;
      generateBtn.disabled = false;
      renderBasket();
      toast(err.code === "PHOTO_STORAGE_FULL"
        ? "本地存储已满，请删除部分收藏或清单后重试。"
        : (err.message || "生成草稿失败，请重试。"));
    }
  });

  // 手动添加
  const manualModal = $("#manualModal");
  $("#manualBtn").addEventListener("click", () => {
    $("#manualCity").value = targetCityInput.value || cityInput.value;
    $("#manualAdcode").value = targetAdcodeInput.value || adcodeInput.value;
    manualModal.setAttribute("aria-hidden", "false");
  });
  $("#manualGeocodeBtn").addEventListener("click", async () => {
    const address = $("#manualAddress").value.trim();
    const city = $("#manualCity").value.trim();
    if (!address) return toast("请输入地址。");
    $("#manualHint").textContent = "解析中…";
    try {
      const resp = await fetch(`/solver/geocode?address=${encodeURIComponent(address)}&city=${encodeURIComponent(city)}`);
      const data = await resp.json();
      if (!resp.ok) throw new Error(data.error || "未找到");
      $("#manualLat").value = data.lat; $("#manualLng").value = data.lng;
      $("#manualAdcode").value = data.adcode || "";
      $("#manualHint").textContent = data.address || "已解析，请确认后保存。";
    } catch (err) { $("#manualHint").textContent = `解析失败：${err.message}，可手动填写坐标。`; }
  });
  $("#manualForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const name = $("#manualName").value.trim();
    const category = $("#manualCategory").value;
    const cityName = $("#manualCity").value.trim();
    const adcode = $("#manualAdcode").value.trim() || null;
    const lat = Number($("#manualLat").value);
    const lng = Number($("#manualLng").value);
    const tempFingerprint = await X.manualFingerprint({ name, category, cityName, adcode });
    const poi = {
      provider: "manual", providerPoiId: null, tempFingerprint,
      dedupeKey: `manual:${tempFingerprint}`, solverPoiId: `tmp_${tempFingerprint}`,
      name, category, address: $("#manualAddress").value.trim() || null,
      cityName, adcode,
      lat: Number.isFinite(lat) ? lat : null,
      lng: Number.isFinite(lng) ? lng : null,
      classification: { catalogVersion: "explore-catalog-v1", primaryKey: null, secondaryKey: null, facets: {}, preferences: [] },
      referenceHours: null,
      verificationSource: Number.isFinite(lat) ? "user_manual_coordinates" : "user_input",
    };
    addToBasket(poi, "manual");
    manualModal.setAttribute("aria-hidden", "true");
    e.target.reset();
  });

  window.addEventListener("storage", (event) => {
    if (event.key === X.KEYS.favorites) {
      try { favorites.mergeRemote(JSON.parse(event.newValue || "null")); } catch { /* 损坏由 store 处理 */ }
      refreshCounts(); renderFavorites();
    }
    if (event.key === X.KEYS.basket) {
      try { basket.mergeRemote(JSON.parse(event.newValue || "null")); } catch { /* ignore */ }
      refreshCounts(); renderBasket(); renderResults();
    }
  });

  async function init() {
    syncCityInputs();
    $("#draftDateInput").value = X.defaultStartDate();
    refreshCounts();
    try {
      const resp = await fetch("/api/explore/catalog");
      catalog.data = await resp.json();
      query.category = catalog.data.categories[0].key;
      query.primaryKey = catalog.data.categories[0].primaryGroups[0].key;
      renderFilters();
      await runSearch();
    } catch (err) {
      searchNotice.hidden = false;
      searchNotice.className = "notice error";
      searchNotice.textContent = "分类目录加载失败，请刷新页面。";
    }
    renderBasket();
  }
  init();
})();
