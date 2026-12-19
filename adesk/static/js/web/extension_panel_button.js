(function () {
  "use strict";

  const { common, texts, web, plan } = window.ADesk;

  const MAX_POLL_ATTEMPTS = 40;
  const POLL_INTERVAL_MS = 250;
  const MAX_OPEN_RETRIES = 20;
  const RETRY_OPEN_MS = 50;
  const EXPAND_SETTLE_MS = 260;

  let attached = false;
  let isOpen = false;
  let activeView = "extension";
  let canSwitchView = false;
  let pendingOpen = false;
  let pendingView = "";
  let pollTimer = null;
  let pollAttempts = 0;
  let settleTimer = null;
  let stateGeneration = 0;
  let syncGeneration = 0;
  let initialized = false;
  let suspended = false;
  let restoreView = "";
  let openRetries = 0;
  let watching = false;
  let lastBounds = null;
  let fallbackReason = "";
  let fallbackDetail = "";

  function hasExtensionBridge() {
    const adapter = window.pywebview && window.pywebview.api;
    return Boolean(adapter && typeof adapter.get_extension_panel_state === "function");
  }

  function buttonElement() {
    return document.getElementById("btn-extension-panel");
  }

  function switchButtonElement() {
    return document.getElementById("btn-extension-panel-switch");
  }

  function panelElement() {
    return document.getElementById("panel-right");
  }

  function viewSwitchLabel(view) {
    const t = texts && texts.extensionPanel;
    if (!t) return "";
    return view === "web" ? (t.showExtensionView || "") : (t.showWebView || "");
  }

  function resetViewState() {
    activeView = "extension";
    canSwitchView = false;
    pendingView = "";
    fallbackReason = "";
    fallbackDetail = "";
  }

  function fallbackText(reason, detail) {
    const t = texts && texts.extensionPanel;
    if (!t || !reason) return "";
    const base = reason === "web_init_failed" ? t.fallbackWebInit : t.fallbackWebNav;
    if (!base) return "";
    const extra = typeof detail === "string" ? detail.trim() : "";
    return extra ? base + " (" + extra + ")" : base;
  }

  function applyViewState(data) {
    if (!isOpen) {
      lastBounds = null;
      resetViewState();
      return;
    }
    activeView = data && data.active_view === "web" ? "web" : "extension";
    canSwitchView = Boolean(data && data.can_switch_view);
    pendingView = "";
    fallbackReason = activeView !== "web" && data && typeof data.fallback_reason === "string" ? data.fallback_reason : "";
    fallbackDetail = activeView !== "web" && data && typeof data.fallback_detail === "string" ? data.fallback_detail : "";
  }

  function applyOpenResponse(res) {
    if (!res || typeof res !== "object") return;
    isOpen = Boolean(res.open !== false);
    applyViewState(res);
    if (isOpen && activeView !== "web" && fallbackReason && typeof common.showInputError === "function") {
      const msg = fallbackText(fallbackReason, fallbackDetail);
      if (msg) common.showInputError(msg);
    }
  }

  function renderButton() {
    const button = buttonElement();
    if (button) {
      button.hidden = !attached;
      button.setAttribute("aria-pressed", String(Boolean(attached && isOpen)));
      if (attached && isOpen && fallbackReason) {
        button.title = fallbackText(fallbackReason, fallbackDetail);
      } else {
        button.title = "";
      }
    }
    const switchButton = switchButtonElement();
    if (switchButton) {
      const showSwitch = Boolean(attached && isOpen && canSwitchView);
      switchButton.hidden = !showSwitch;
      if (showSwitch) {
        const isExtension = activeView !== "web";
        const label = viewSwitchLabel(isExtension ? "extension" : "web");
        switchButton.setAttribute("aria-pressed", String(isExtension));
        switchButton.setAttribute("aria-label", label);
        switchButton.title = label;
      } else {
        switchButton.setAttribute("aria-pressed", "false");
        switchButton.removeAttribute("aria-label");
        switchButton.title = "";
      }
    }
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

  function cancelOpen() {
    suspended = false;
    restoreView = "";
    pendingOpen = false;
    openRetries = 0;
    clearSettle();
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
        applyViewState(state);
        if (!attached) {
          cancelOpen();
        } else {
          watchModals();
        }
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
        cancelOpen();
        pollAttempts = 0;
        resetViewState();
        renderButton();
        return null;
      });
  }

  function collapseExtensionPanel() {
    lastBounds = null;
    cancelOpen();
    if (!isOpen) {
      resetViewState();
      renderButton();
      return Promise.resolve({ ok: true, open: false });
    }
    stateGeneration += 1;
    syncGeneration += 1;
    isOpen = false;
    resetViewState();
    renderButton();
    if (common.isBackendWaiting()) return Promise.resolve({ ok: true, open: false });
    return common.invokeBridge("collapse_extension_panel")
      .catch(function () { return null; });
  }

  function requestOpenExtensionPanel(payload, onFailure) {
    stateGeneration += 1;
    const gen = ++syncGeneration;
    if (common.isBackendWaiting()) return Promise.resolve(null);
    function recover() {
      onFailure();
      renderButton();
      refreshExtensionPanelState();
    }
    return common.invokeBridge("open_extension_panel", payload)
      .then(function (res) {
        if (gen !== syncGeneration) return res;
        if (!res || res.ok === false) {
          recover();
          return res;
        }
        applyOpenResponse(res);
        renderButton();
        return res;
      })
      .catch(function () {
        if (gen !== syncGeneration) return null;
        recover();
        return null;
      });
  }

  function openWithCurrentBounds() {
    lastBounds = null;
    if (!attached || common.isBackendWaiting() || common.isPanelCollapsed("right")) {
      cancelOpen();
      return Promise.resolve(null);
    }
    const payload = measurePanelBounds(false);
    if (!payload) {
      if (openRetries >= MAX_OPEN_RETRIES) {
        cancelOpen();
        return Promise.resolve(null);
      }
      openRetries += 1;
      pendingOpen = true;
      clearSettle();
      settleTimer = setTimeout(function () {
        settleTimer = null;
        if (pendingOpen) openWithCurrentBounds();
      }, RETRY_OPEN_MS);
      return Promise.resolve(null);
    }
    if (restoreView) {
      payload.active_view = restoreView;
      payload.restore = true;
    }
    cancelOpen();
    isOpen = true;
    resetViewState();
    renderButton();
    return requestOpenExtensionPanel(payload, function () {
      isOpen = false;
      resetViewState();
    });
  }

  function switchExtensionPanelView() {
    if (!attached || !isOpen || !canSwitchView || common.isBackendWaiting()) {
      return Promise.resolve(null);
    }
    const payload = measurePanelBounds(false);
    if (!payload) return Promise.resolve(null);
    const baseView = pendingView || activeView;
    const nextView = baseView === "web" ? "extension" : "web";
    payload.active_view = nextView;
    lastBounds = null;
    pendingView = nextView;
    return requestOpenExtensionPanel(payload, function () {
      pendingView = "";
    });
  }

  function updateExtensionPanelBounds(moving) {
    if (!attached) return;
    if (common.isPanelCollapsed("right")) {
      if (isOpen || pendingOpen || suspended) collapseExtensionPanel();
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
      const view = isOpen ? activeView : restoreView;
      collapseExtensionPanel();
      restoreView = view;
      suspended = true;
    } else if (!shown && suspended) {
      suspended = false;
      openWithCurrentBounds();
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
    syncModalCover();
  }

  function toggleExtensionPanel() {
    if (!attached) return;
    if (isOpen || pendingOpen || suspended) {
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

    const switchButton = switchButtonElement();
    if (switchButton) {
      switchButton.addEventListener("click", function (event) {
        event.stopPropagation();
        switchExtensionPanelView();
      });
    }

    if (typeof plan.onBlackboardBeforeToggle === "function") {
      plan.onBlackboardBeforeToggle(function () {
        if (isOpen || pendingOpen || suspended) collapseExtensionPanel();
      });
    }
    if (typeof plan.onBlackboardCollapse === "function") {
      plan.onBlackboardCollapse(function () {
        if (isOpen || pendingOpen || suspended) collapseExtensionPanel();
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
