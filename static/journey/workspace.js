/* 巷味旅行统一工作台：把发现清单与 solver 结果收进 /travel。
 * 业务状态仍由 iframe 内现有模块和 localStorage 管理，这里只负责模式、步骤和跨 frame 导航。
 */
(function () {
  "use strict";

  const planner = document.querySelector("#planner");
  const shell = document.querySelector("#xwyManualShell");
  if (!planner || !shell) return;

  const modeButtons = Array.from(document.querySelectorAll("[data-xwy-mode]"));
  const stepButtons = {
    basket: document.querySelector("#xwyStepBasket"),
    result: document.querySelector("#xwyStepResult"),
  };
  const panes = {
    basket: document.querySelector('[data-xwy-pane="basket"]'),
    result: document.querySelector('[data-xwy-pane="result"]'),
  };
  const exploreFrame = document.querySelector("#xwyExploreFrame");
  const solverFrame = document.querySelector("#xwySolverFrame");

  let exploreLoaded = false;
  let solverLoaded = false;
  let currentStep = "basket";

  function withEmbed(url) {
    try {
      const parsed = new URL(url, location.href);
      parsed.searchParams.set("embed", "1");
      return parsed.pathname + parsed.search + parsed.hash;
    } catch {
      return url;
    }
  }

  function ensureExplore() {
    if (exploreLoaded || !exploreFrame) return;
    exploreFrame.src = "/explore/?embed=1";
    exploreLoaded = true;
  }

  function ensureSolver(url) {
    if (!solverFrame) return;
    if (url) {
      solverFrame.src = withEmbed(url);
      solverLoaded = true;
    } else if (!solverLoaded) {
      solverFrame.src = "/solver/?embed=1";
      solverLoaded = true;
    }
  }

  function setStep(step) {
    currentStep = step === "result" ? "result" : "basket";
    for (const [name, node] of Object.entries(panes)) {
      if (!node) continue;
      const active = name === currentStep;
      node.classList.toggle("active", active);
      node.hidden = !active;
    }
    for (const [name, node] of Object.entries(stepButtons)) {
      node?.classList.toggle("active", name === currentStep);
    }
    if (currentStep === "basket") ensureExplore();
    if (currentStep === "result") ensureSolver();
  }

  function setMode(mode, options = {}) {
    const manual = mode === "manual";
    document.body.classList.toggle("xwy-manual-mode", manual);
    planner.classList.toggle("xwy-mode-manual", manual);
    shell.hidden = !manual;
    modeButtons.forEach((button) => {
      button.classList.toggle("active", button.dataset.xwyMode === (manual ? "manual" : "ai"));
      button.setAttribute("aria-selected", button.classList.contains("active") ? "true" : "false");
    });

    if (manual) {
      ensureExplore();
      setStep(currentStep);
      if (options.scroll) planner.scrollIntoView({ behavior: "smooth", block: "start" });
    }

    if (options.updateHash !== false) {
      const nextHash = manual ? "#manual" : "#ai";
      if (location.hash !== nextHash) history.replaceState(null, "", nextHash);
    }
  }

  modeButtons.forEach((button) => {
    button.addEventListener("click", () => {
      setMode(button.dataset.xwyMode, { scroll: true });
    });
  });
  stepButtons.basket?.addEventListener("click", () => setStep("basket"));
  stepButtons.result?.addEventListener("click", () => setStep("result"));

  window.addEventListener("message", (event) => {
    if (event.origin !== location.origin) return;
    const data = event.data || {};
    if (data.type === "xwy:autorun" && data.draftId && data.nonce) {
      const url = `/solver/?draft=${encodeURIComponent(data.draftId)}&autorun=${encodeURIComponent(data.nonce)}`;
      setMode("manual", { updateHash: false });
      setStep("result");
      ensureSolver(url);
    }
    if (data.type === "xwy:return-basket") {
      setMode("manual", { updateHash: false });
      setStep("basket");
    }
  });

  function initFromHash() {
    const manual = location.hash === "#manual";
    setMode(manual ? "manual" : "ai", { updateHash: false });
    if (manual) {
      requestAnimationFrame(() => planner.scrollIntoView({ block: "start" }));
    }
  }

  window.addEventListener("hashchange", () => {
    if (location.hash === "#manual") {
      setMode("manual", { updateHash: false, scroll: true });
    } else if (location.hash === "#ai" || location.hash === "#planner") {
      setMode("ai", { updateHash: false });
    }
  });

  initFromHash();
  window.XWYTravelWorkspace = { setMode, setStep };
})();
