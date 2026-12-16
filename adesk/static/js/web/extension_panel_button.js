(function () {
  "use strict";

  const { common, web, plan } = window.ADesk;

  const MAX_POLL_ATTEMPTS = 40;
  const POLL_INTERVAL_MS = 250;
  const RETRY_OPEN_MS = 50;
  const EXPAND_SETTLE_MS = 260;

  let attached = false;
  let isOpen = false;
  let pendingOpen = false;
  let pollTimer = null;
  let pollAttempts = 0;
  let settleTimer = null;
  let stateGeneration = 0;
  let syncGeneration = 0;
  let initialized = false;
  let suspended = false;
  let watching = false;
  let lastBounds = null;

  function hasExtensionBridge() {
    const adapter = window.pywebview && window.pywebview.api;
    return Boolean(adapter && typeof adapter.get_extension_panel_state === "function");
  }

  function buttonElement() {
    return document.getElementById("btn-extension-panel");
  }

  function panelElement() {
    return document.getElementById("panel-right");
  }

  function renderButton() {
    const button = buttonElement();
    if (!button) return;
    button.hidden = !attached;
    button.setAttribute("aria-pressed", String(Boolean(attached && isOpen)));
  }

  function measurePanelBounds(moving) {
    const panel = panelElement();
    if (!panel || common.isPanelCollapsed("right")) return null;
    const rect = panel.getBoundingClientRect();
    const vw = (typeof window !== "undefined" && window.innerWidth) ? window.innerWidth : 1280;
    const vh = (typeof window !== "undefined" && window.innerHeight) ? window.innerHeight : 800;
    const left = Math.max(0, Math.min(vw, Number(rect.left) || 0));
    const top = Math.max(0, Math.min(vh, Number(rect.top) || 0));
    const right = Math.max(left, Math.min(vw, (Number(rect.left) || 0) + (Number(rect.width) || 0)));
    const bottom = Math.max(top, Math.min(vh, (Number(rect.top) || 0) + (Number(rect.height) || 0)));
    const width = right - left;
    const height = bottom - top;
    if (!(width > 0 && height > 0 && vw > 0 && vh > 0)) return null;
    return {
      x: left,
      y: top,
      width: width,
      height: height,
      viewport: { width: vw, height: vh },
      moving: Boolean(moving)
    };
  }

  function clearPoll() {
    if (pollTimer !== null) {
      clearTimeout(pollTimer);
      pollTimer = null;
    }
  }

  function clearSettle() {
    if (settleTimer !== null) {
      clearTimeout(settleTimer);
      settleTimer = null;
    }
  }

  function refreshExtensionPanelState(options) {
    clearPoll();
    if (common.isBackendWaiting()) return Promise.resolve(null);
    if (options && options.auto && !hasExtensionBridge()) {
      return Promise.resolve(null);
    }
    const gen = ++stateGeneration;
    return common.invokeBridge("get_extension_panel_state")
      .then(function (state) {
        if (gen !== stateGeneration) return state;
        attached = Boolean(state && state.attached);
        isOpen = Boolean(attached && state && state.open);
        if (!isOpen) lastBounds = null;
        if (!attached) pendingOpen = false;
        else watchModals();
        renderButton();
        if (!attached && state && state.active && pollAttempts < MAX_POLL_ATTEMPTS) {
          pollAttempts += 1;
          pollTimer = setTimeout(function () { refreshExtensionPanelState(options); }, POLL_INTERVAL_MS);
        } else {
          pollAttempts = 0;
        }
        return state;
      })
      .catch(function () {
        if (gen !== stateGeneration) return null;
        lastBounds = null;
        attached = false;
        isOpen = false;
        pendingOpen = false;
        pollAttempts = 0;
        renderButton();
        return null;
      });
  }

  function collapseExtensionPanel() {
    lastBounds = null;
    pendingOpen = false;
    clearSettle();
    if (!isOpen) {
      renderButton();
      return Promise.resolve({ ok: true, open: false });
    }
    syncGeneration += 1;
    isOpen = false;
    renderButton();
    if (common.isBackendWaiting()) return Promise.resolve({ ok: true, open: false });
    return common.invokeBridge("collapse_extension_panel")
      .catch(function () { return null; });
  }

  function openWithCurrentBounds() {
    lastBounds = null;
    if (!attached) return Promise.resolve(null);
    const payload = measurePanelBounds(false);
    if (!payload) {
      pendingOpen = true;
      clearSettle();
      settleTimer = setTimeout(function () {
        settleTimer = null;
        if (pendingOpen) openWithCurrentBounds();
      }, RETRY_OPEN_MS);
      return Promise.resolve(null);
    }
    pendingOpen = false;
    const gen = ++syncGeneration;
    isOpen = true;
    renderButton();
    if (common.isBackendWaiting()) return Promise.resolve(null);
    return common.invokeBridge("open_extension_panel", payload)
      .then(function (res) {
        if (gen !== syncGeneration) return res;
        isOpen = Boolean(res && res.open !== false);
        renderButton();
        return res;
      })
      .catch(function () {
        if (gen !== syncGeneration) return null;
        isOpen = false;
        renderButton();
        refreshExtensionPanelState();
        return null;
      });
  }

  function updateExtensionPanelBounds(moving) {
    if (!attached) return;
    if (common.isPanelCollapsed("right")) {
      if (isOpen || pendingOpen) collapseExtensionPanel();
      return;
    }
    if (pendingOpen) {
      openWithCurrentBounds();
      return;
    }
    if (!isOpen || common.isBackendWaiting()) return;
    const payload = measurePanelBounds(moving);
    if (!payload) return;
    const key = JSON.stringify(payload);
    if (lastBounds && lastBounds.key === key) return;
    const sent = { key };
    lastBounds = sent;
    function clearSent() {
      if (lastBounds === sent) lastBounds = null;
    }
    window.requestAnimationFrame(clearSent);
    common.invokeBridge("update_extension_panel_bounds", payload)
      .then(function (res) {
        if (!res || res.ok === false) clearSent();
      }, clearSent);
  }

  function modalShown() {
    const body = document.body;
    if (!body) return false;
    if (Array.from(body.querySelectorAll("dialog")).some(function (dialog) { return dialog.open; })) return true;
    return Array.from(body.querySelectorAll("[aria-modal=true]")).some(function (el) {
      return !el.hidden && el.style.display !== "none";
    });
  }

  function syncModalCover() {
    const shown = modalShown();
    if (shown && !suspended && (isOpen || pendingOpen)) {
      suspended = true;
      collapseExtensionPanel();
    } else if (!shown && suspended) {
      suspended = false;
      if (attached && !common.isPanelCollapsed("right")) openWithCurrentBounds();
    }
  }

  function watchModals() {
    if (watching || typeof window.MutationObserver !== "function" || !document.body) return;
    watching = true;
    const observer = new window.MutationObserver(syncModalCover);
    observer.observe(document.body, { childList: true });
    Array.from(document.querySelectorAll("dialog"))
      .concat(Array.from(document.querySelectorAll("[aria-modal=true]")))
      .forEach(function (el) {
        observer.observe(el, { attributes: true, attributeFilter: ["open", "style", "hidden"] });
      });
  }

  function toggleExtensionPanel() {
    if (!attached) return;
    if (isOpen || pendingOpen) {
      collapseExtensionPanel();
      return;
    }
    const expanded = common.isPanelCollapsed("right") ? plan.expandBlackboard() : false;
    openWithCurrentBounds();
    if (expanded) {
      clearSettle();
      settleTimer = setTimeout(function () {
        settleTimer = null;
        updateExtensionPanelBounds(false);
      }, EXPAND_SETTLE_MS);
    }
  }

  function initExtensionPanelButton() {
    if (initialized) return;
    initialized = true;
    renderButton();

    const button = buttonElement();
    if (button) {
      button.addEventListener("click", function (event) {
        event.stopPropagation();
        toggleExtensionPanel();
      });
    }

    if (typeof plan.onBlackboardBeforeToggle === "function") {
      plan.onBlackboardBeforeToggle(function () {
        if (isOpen || pendingOpen) collapseExtensionPanel();
      });
    }
    if (typeof plan.onBlackboardCollapse === "function") {
      plan.onBlackboardCollapse(function () {
        if (isOpen || pendingOpen) collapseExtensionPanel();
      });
    }
    if (typeof plan.onBlackboardLayout === "function") {
      plan.onBlackboardLayout(function (moving) {
        updateExtensionPanelBounds(moving);
      });
    }

    window.addEventListener("resize", function () {
      updateExtensionPanelBounds(false);
    });
    if (typeof common.onPanelTransitionEnd === "function") {
      common.onPanelTransitionEnd(function () {
        updateExtensionPanelBounds(false);
      });
    }

    const panel = panelElement();
    if (panel && typeof ResizeObserver === "function") {
      new ResizeObserver(function () {
        updateExtensionPanelBounds(false);
      }).observe(panel);
    }

    if (!common.isBackendWaiting()) {
      refreshExtensionPanelState({ auto: true });
    }
  }

  web.initExtensionPanelButton = initExtensionPanelButton;
  web.refreshExtensionPanelState = refreshExtensionPanelState;
})();
