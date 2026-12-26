(function () {
  "use strict";

  const { common, texts, web, plan } = window.ADesk;

  const raf = common.raf;
  const cancelRaf = common.cancelRaf;
  const escapeHTML = common.escapeHTML;
  const DEFAULT_WEB_URLS = web.DEFAULT_WEB_URLS;
  let confirmedWebUrls = { ...DEFAULT_WEB_URLS };
  const CLOSE_LINE_PX = 84;
  const BOUNCE_PX = 12;
  const BOUNCE_MS = 120;
  const BOUNCE_CLOSE_MS = 230;

  const webWorkspaceContainer = document.getElementById("web-workspace-container");
  const webPanelsRow = document.getElementById("web-panels-row");
  const webSlotChatgpt = document.getElementById("web-slot-chatgpt");
  const webSlotGemini = document.getElementById("web-slot-gemini");
  const webInnerChatgpt = document.getElementById("web-inner-chatgpt");
  const webInnerGemini = document.getElementById("web-inner-gemini");
  const btnTriggerChatgpt = document.getElementById("btn-trigger-chatgpt");
  const btnTriggerGemini = document.getElementById("btn-trigger-gemini");
  const activeWebServices = new Set();
  const webIconCache = new Map();
  const webIconPending = new Set();
  const failedWebIcons = new Set();
  let webHeightPercent = 65;
  let nativeFixedHeightPx = null;
  let rememberedClickCloseHeightPercent = 65;
  let activeSlide = null;
  let isAnimatingOpen = false;
  let isClosing = false;
  let animationGeneration = 0;
  let pendingNativeLayout = null;
  let lastEmptyLayout = null;
  let previousSafeBottom = null;
  let surfaceRgb = null;
  let modalSuspended = false;
  let watchingModals = false;

  function isModalVisible(el) {
    return Boolean(el) && !el.hidden && el.style.display !== "none";
  }

  function modalShown() {
    const body = document.body;
    if (!body) return false;
    return Array.from(body.querySelectorAll("dialog")).some(function (dialog) { return Boolean(dialog.open); })
      || Array.from(body.querySelectorAll("[aria-modal=true]")).some(isModalVisible)
      || Array.from(body.querySelectorAll(".plan-detail-overlay")).some(isModalVisible);
  }

  function syncModalCover() {
    const shown = modalShown();
    if (shown === modalSuspended) return;
    modalSuspended = shown;
    if (activeWebServices.size > 0) updateWebWorkspaceLayout();
  }

  function watchModals() {
    if (watchingModals || typeof window.MutationObserver !== "function" || !document.body) return;
    watchingModals = true;
    const observed = new Set();
    const observeModal = function (el) {
      if (!el || observed.has(el)) return;
      observed.add(el);
      observer.observe(el, { attributes: true, attributeFilter: ["open", "style", "hidden", "aria-modal"] });
    };
    const observer = new window.MutationObserver(function (records) {
      if (Array.isArray(records)) {
        records.forEach(function (record) {
          if (!record || !record.addedNodes) return;
          Array.from(record.addedNodes).forEach(function (node) {
            if (!node || typeof node.querySelectorAll !== "function") return;
            if (typeof node.matches === "function" && (node.matches("dialog") || node.matches("[aria-modal=true]") || node.matches(".plan-detail-overlay"))) {
              observeModal(node);
            }
            Array.from(node.querySelectorAll("dialog"))
              .concat(Array.from(node.querySelectorAll("[aria-modal=true]")))
              .concat(Array.from(node.querySelectorAll(".plan-detail-overlay")))
              .forEach(observeModal);
          });
        });
      }
      syncModalCover();
    });
    observer.observe(document.body, { childList: true });
    Array.from(document.querySelectorAll("dialog"))
      .concat(Array.from(document.querySelectorAll("[aria-modal=true]")))
      .concat(Array.from(document.querySelectorAll(".plan-detail-overlay")))
      .forEach(observeModal);
    modalSuspended = modalShown();
  }

  function readSurfaceColor() {
    if (typeof window.getComputedStyle !== "function") return;
    const probe = document.createElement("span");
    probe.style.color = "var(--card)";
    probe.style.display = "none";
    document.body.appendChild(probe);
    const color = window.getComputedStyle(probe).color;
    probe.remove();
    const match = color.match(/^rgba?\(\s*(\d+),\s*(\d+),\s*(\d+)(?:,\s*[\d.]+)?\s*\)$/);
    if (match) surfaceRgb = match.slice(1, 4).map(Number);
  }

  function syncWebWorkspaceSurface() {
    readSurfaceColor();
    if (common.isBackendReady() || !window.LOCAL_REQUIRE_BACKEND) updateWebWorkspaceLayout();
  }

  function sendNativeLayout(payload) {
    if (common.isBackendWaiting()) return;
    if (surfaceRgb) payload.surface_rgb = surfaceRgb;
    const sent = payload.panels.length ? null
      : { key: JSON.stringify([payload.surface_rgb, common.projectRoot(), payload.viewport]) };
    if (sent && lastEmptyLayout && lastEmptyLayout.key === sent.key) return;
    lastEmptyLayout = sent;
    const forget = function () { if (lastEmptyLayout === sent) lastEmptyLayout = null; };
    common.invokeBridge("set_web_workspace", payload)
      .then(function (res) {
        if (res && res.ok === false) {
          forget();
          common.showInputError(res.error || texts.webWorkspace.layoutFailed);
        }
      })
      .catch(function (err) {
        forget();
        common.showInputError(err);
      });
  }

  function scheduleNativeLayout(payload, moving) {
    if (moving !== true) {
      if (pendingNativeLayout) cancelRaf(pendingNativeLayout.id);
      pendingNativeLayout = null;
      sendNativeLayout(payload);
      return;
    }
    if (pendingNativeLayout) {
      pendingNativeLayout.payload = payload;
      return;
    }
    const frame = { payload };
    pendingNativeLayout = frame;
    frame.id = raf(function () {
      if (pendingNativeLayout !== frame) return;
      pendingNativeLayout = null;
      sendNativeLayout(frame.payload);
    });
  }

  function cancelOpenAnimation() {
    const interruptedClose = isAnimatingOpen && isClosing;
    animationGeneration += 1;
    document.body.classList.remove("web-closing");
    if (isAnimatingOpen) {
      if (activeSlide) {
        activeSlide.cancel();
        activeSlide = null;
      }
      isAnimatingOpen = false;
    }
    isClosing = false;
    if (interruptedClose) {
      nativeFixedHeightPx = null;
      document.body.classList.remove("web-pulling");
      webHeightPercent = rememberedClickCloseHeightPercent;
    }
    return interruptedClose;
  }

  function startHeightAnimation(targetHeight, onComplete, durationMs, closing = false) {
    cancelOpenAnimation();
    isClosing = closing;
    isAnimatingOpen = true;
    const generation = animationGeneration;
    const startHeight = webHeightPercent;
    if (closing) document.body.classList.add("web-closing");
    const slide = common.runSlide(function (eased) {
      if (!isAnimatingOpen || generation !== animationGeneration) return;
      webHeightPercent = startHeight + (targetHeight - startHeight) * eased;
      updateWebWorkspaceLayout(true);
    }, {
      durationMs: durationMs,
      onDone: function () {
        if (!isAnimatingOpen || generation !== animationGeneration) return;
        webHeightPercent = targetHeight;
        updateWebWorkspaceLayout();
        isAnimatingOpen = false;
        activeSlide = null;
        document.body.classList.remove("web-closing");
        if (onComplete) onComplete();
      }
    });
    if (slide.isActive()) activeSlide = slide;
  }

  function startOpenAnimation(targetHeight) {
    webHeightPercent = 0;
    updateWebWorkspaceLayout();
    startHeightAnimation(targetHeight);
  }

  function clampHeightPercent(val) {
    let minPercent = 0;
    let maxPercent = 90;
    return Math.max(minPercent, Math.min(maxPercent, val));
  }

  function updateServiceButton(service, currentUrl, defaultUrl) {
    const btn = service === "chatgpt" ? btnTriggerChatgpt : btnTriggerGemini;
    if (!btn) return;

    if (service === "chatgpt") {
      btn.textContent = "View";
      btn.setAttribute("aria-label", "View");
      const nameEl = webSlotChatgpt && webSlotChatgpt.querySelector(".web-service-name");
      if (nameEl) nameEl.textContent = "View Workspace";
      return;
    }

    let isDefault = (currentUrl === defaultUrl);
    let origin = "";
    let hostname = "";
    try {
      const u = new URL(currentUrl);
      origin = u.origin;
      hostname = u.hostname;
      isDefault = origin === new URL(defaultUrl).origin;
    } catch (_) {
      isDefault = true;
    }

    const defaultGeminiLabel = (texts.webWorkspace && texts.webWorkspace.geminiButton) || "Gemini";
    const serviceName = isDefault ? defaultGeminiLabel : hostname;
    btn.setAttribute("aria-label", serviceName);

    const slotEl = webSlotGemini;
    if (slotEl) {
      const nameEl = slotEl.querySelector(".web-service-name");
      if (nameEl) nameEl.textContent = `${serviceName} Workspace`;
    }

    requestWebIcon(currentUrl);
    const iconUrl = webIconCache.get(currentUrl) || "";
    if (iconUrl && !failedWebIcons.has(iconUrl)) {
      const shown = btn.querySelector(".web-favicon");
      if (shown && shown.getAttribute("src") === iconUrl) return;
      btn.innerHTML = `<img src="${escapeHTML(iconUrl)}" class="web-favicon" alt="">`;
      const img = btn.querySelector(".web-favicon");
      if (img) {
        img.addEventListener("error", function () {
          failedWebIcons.add(iconUrl);
          updateServiceButton("gemini", confirmedWebUrls.right, DEFAULT_WEB_URLS.right);
        });
      }
    } else if (isDefault) {
      btn.textContent = defaultGeminiLabel;
    } else {
      btn.innerHTML = '<span class="web-fallback-icon" aria-hidden="true">🌐</span>';
    }
  }

  function requestWebIcon(url) {
    if (!url || webIconCache.has(url) || webIconPending.has(url)) return;
    webIconPending.add(url);
    common.invokeBridge("get_web_icon", url)
      .then(function (res) {
        webIconPending.delete(url);
        webIconCache.set(url, res && typeof res.icon === "string" ? res.icon : "");
        if (confirmedWebUrls.right === url) {
          updateServiceButton("gemini", confirmedWebUrls.right, DEFAULT_WEB_URLS.right);
        }
      })
      .catch(function () {
        webIconPending.delete(url);
      });
  }

  function updateWebWorkspaceUrlsAndIcons(urls) {
    const confirmed = urls || confirmedWebUrls;
    confirmedWebUrls = {
      left: confirmed.left || DEFAULT_WEB_URLS.left,
      right: confirmed.right || DEFAULT_WEB_URLS.right
    };
    updateServiceButton("chatgpt", confirmedWebUrls.left, DEFAULT_WEB_URLS.left);
    updateServiceButton("gemini", confirmedWebUrls.right, DEFAULT_WEB_URLS.right);
  }

  function viewportSize() {
    return { width: window.innerWidth || 1280, height: window.innerHeight || 800 };
  }

  function updateWebWorkspaceLayout(moving) {
    if (!webWorkspaceContainer) return;
    const viewport = viewportSize();

    if (activeWebServices.size === 0) {
      previousSafeBottom = null;
      document.documentElement.style.removeProperty("--web-pull-buttons-top");
      document.body.classList.remove("web-open");
      webWorkspaceContainer.classList.remove("open");
      webWorkspaceContainer.classList.add("collapsed");
      webWorkspaceContainer.style.height = "0px";
      webWorkspaceContainer.style.pointerEvents = "none";
      if (webPanelsRow) webPanelsRow.style.display = "none";
      if (webPanelsRow) webPanelsRow.classList.remove("is-dual");
      if (webSlotChatgpt) webSlotChatgpt.style.display = "none";
      if (webSlotGemini) webSlotGemini.style.display = "none";
      if (btnTriggerChatgpt) btnTriggerChatgpt.classList.remove("active");
      if (btnTriggerGemini) btnTriggerGemini.classList.remove("active");

      scheduleNativeLayout({ panels: [], viewport }, moving);
      return;
    }

    webWorkspaceContainer.classList.remove("collapsed");
    webWorkspaceContainer.classList.add("open");
    document.body.classList.add("web-open");
    const vh = viewport.height;
    let safeBottom = vh;
    const inputRect = common.measureComposerLayout();
    if (inputRect && inputRect.top > 0) safeBottom = Math.min(safeBottom, inputRect.top);
    if (plan.planWorkspace && plan.planWorkspace.isOpen()) {
      const footer = document.getElementById("plan-workspace-footer");
      const rect = footer && footer.getBoundingClientRect();
      if (rect && rect.height > 0) safeBottom = Math.min(safeBottom, Math.max(0, rect.top));
    }
    const containerRect = webWorkspaceContainer.getBoundingClientRect();
    const pullOffset = common.titlebarHeightPx();
    const safeHeight = safeBottom - containerRect.top;
    const shrinkingBoundary = previousSafeBottom !== null && safeBottom < previousSafeBottom;
    previousSafeBottom = safeBottom;
    const panelHeight = Math.max(0, Math.min(safeHeight, webHeightPercent * vh / 100 + pullOffset));
    webWorkspaceContainer.style.setProperty("--web-safe-height", Math.max(0, safeHeight) + "px");
    webWorkspaceContainer.style.height = panelHeight + "px";
    const buttonsTop = Math.max(0, panelHeight) + "px";
    if (document.documentElement.style.getPropertyValue("--web-pull-buttons-top") !== buttonsTop) {
      document.documentElement.style.setProperty("--web-pull-buttons-top", buttonsTop);
    }
    webWorkspaceContainer.style.pointerEvents = "none";
    if (webPanelsRow) webPanelsRow.style.display = "flex";

    const isChatgpt = activeWebServices.has("chatgpt");
    const isGemini = activeWebServices.has("gemini");

    if (btnTriggerChatgpt) {
      if (isChatgpt) btnTriggerChatgpt.classList.add("active");
      else btnTriggerChatgpt.classList.remove("active");
    }
    if (btnTriggerGemini) {
      if (isGemini) btnTriggerGemini.classList.add("active");
      else btnTriggerGemini.classList.remove("active");
    }

    const count = activeWebServices.size;
    const slotWidth = count === 1 ? "100%" : "50%";
    if (webPanelsRow) webPanelsRow.classList.toggle("is-dual", count === 2);

    if (webSlotChatgpt) {
      webSlotChatgpt.style.display = isChatgpt ? "flex" : "none";
      webSlotChatgpt.style.width = slotWidth;
    }
    if (webSlotGemini) {
      webSlotGemini.style.display = isGemini ? "flex" : "none";
      webSlotGemini.style.width = slotWidth;
    }

    if (modalShown()) {
      modalSuspended = true;
      scheduleNativeLayout({ panels: [], viewport: viewport, moving: false }, false);
      return;
    }
    modalSuspended = false;

    const layerBottom = containerRect.top + panelHeight;
    const fixedHeight = (typeof nativeFixedHeightPx === "number" && isFinite(nativeFixedHeightPx))
      ? nativeFixedHeightPx : null;
    const panels = [];
    [["chatgpt", webSlotChatgpt], ["gemini", webSlotGemini]].forEach(function (item) {
      if (!item[1] || !activeWebServices.has(item[0])) return;
      if (item[0] === "chatgpt" && web.artifactPreview && web.artifactPreview.nativeHidden()) return;
      const rect = item[1].getBoundingClientRect();
      const panel = { service: item[0], x: rect.left, y: rect.top, width: rect.width, height: rect.height };
      if (fixedHeight !== null) { panel.y = layerBottom - fixedHeight; panel.height = fixedHeight; }
      if (item[0] === "chatgpt") {
        const toolbar = document.getElementById("artifact-toolbar");
        const height = toolbar ? toolbar.getBoundingClientRect().height : 0;
        panel.y += height; panel.height = Math.max(0, panel.height - height);
        if (fixedHeight !== null && toolbar) panel.clip_top = Math.min(panel.height, Math.max(0, toolbar.getBoundingClientRect().bottom - panel.y));
      }
      panels.push(panel);
    });

    const lockedHeight = fixedHeight;
    panels.forEach(function (p) {
      const right = Math.min(viewport.width, p.x + p.width);
      const bottomLimit = Math.min(safeBottom, viewport.height);
      p.x = Math.max(0, Math.min(viewport.width, p.x));
      p.width = Math.max(0, right - p.x);
      if (lockedHeight !== null) {
        p.height = Math.max(0, p.height);
        p.y = Math.min(p.y, bottomLimit - p.height);
      } else {
        const bottom = Math.min(bottomLimit, p.y + p.height);
        p.y = Math.max(0, Math.min(viewport.height, p.y));
        p.height = Math.max(0, bottom - p.y);
      }
    });

    const effectiveMoving = lockedHeight !== null || moving === true;
    scheduleNativeLayout({ panels: panels, viewport: viewport, moving: effectiveMoving }, effectiveMoving && !shrinkingBoundary);
  }

  function reverseHeightAnimation() {
    if (!isClosing) {
      startHeightAnimation(0, closeAllWebWorkspace, undefined, true);
      return;
    }
    const height = webHeightPercent;
    cancelOpenAnimation();
    webHeightPercent = height;
    startHeightAnimation(rememberedClickCloseHeightPercent);
  }

  function toggleWebService(service) {
    if (isAnimatingOpen) {
      if (activeWebServices.has(service)) reverseHeightAnimation();
      return;
    }
    if (activeWebServices.has(service)) {
      if (activeWebServices.size === 1) {
        rememberedClickCloseHeightPercent = webHeightPercent;
      }
      closeWebService(service);
    } else {
      openWebService(service);
    }
  }

  function openWebService(service) {
    if ((service !== "chatgpt" && service !== "gemini") || activeWebServices.has(service)) return;
    watchModals();
    const wasClosed = (activeWebServices.size === 0);
    activeWebServices.add(service);
    if (wasClosed) {
      startOpenAnimation(rememberedClickCloseHeightPercent);
    } else {
      updateWebWorkspaceLayout();
    }
    if (service === "chatgpt" && web.artifactPreview && typeof web.artifactPreview.restore === "function") {
      web.artifactPreview.restore();
    }
  }

  function closeWebService(service) {
    if (isAnimatingOpen) return;
    if (activeWebServices.has(service)) {
      if (activeWebServices.size === 1) {
        startHeightAnimation(0, closeAllWebWorkspace, undefined, true);
      } else {
        activeWebServices.delete(service);
        if (service === "chatgpt" && web.artifactPreview) web.artifactPreview.reset(true);
        updateWebWorkspaceLayout();
      }
    }
  }

  function closeAllWebWorkspace() {
    cancelOpenAnimation();
    const hadChatgpt = activeWebServices.has("chatgpt");
    activeWebServices.clear();
    if (hadChatgpt && web.artifactPreview) web.artifactPreview.reset(true);
    document.body.classList.remove("web-pulling");
    document.body.classList.remove("web-open");
    nativeFixedHeightPx = null;
    updateWebWorkspaceLayout();
  }

  function startBounceClose() {
    const viewportHeight = viewportSize().height;
    const bounceHeight = clampHeightPercent(webHeightPercent + BOUNCE_PX / viewportHeight * 100);
    startHeightAnimation(bounceHeight, function () {
      startHeightAnimation(0, closeAllWebWorkspace, BOUNCE_CLOSE_MS, true);
    }, BOUNCE_MS, true);
  }

  function closeLinePercent() {
    const viewportHeight = viewportSize().height;
    return Math.max(0, CLOSE_LINE_PX / viewportHeight * 100);
  }

  function paintNotice(btn, lit) {
    if (!btn) return;
    if (lit && !btn.classList.contains("has-update")) common.markSignalPhase(btn);
    btn.classList.toggle("has-update", lit);
  }

  web.renderWebWorkspaceState = function (event) {
    if (event.error || event.supported === false) lastEmptyLayout = null;
    if (event.supported === false) {
      common.showInputError(texts.app.webUnsupported);
      if (webWorkspaceContainer) {
        webWorkspaceContainer.setAttribute("data-supported", "false");
      }
      if (webInnerChatgpt) {
        webInnerChatgpt.innerHTML = '<div class="web-slot-status error">' + escapeHTML(texts.app.webUnsupportedSlot) + '</div>';
      }
      if (webInnerGemini) {
        webInnerGemini.innerHTML = '<div class="web-slot-status error">' + escapeHTML(texts.app.webUnsupportedSlot) + '</div>';
      }
    }
    if (Array.isArray(event.panels)) {
      event.panels.forEach(function (p) {
        if (web.artifactPreview) web.artifactPreview.onNavigation(p);
        paintNotice(p.service === "chatgpt" ? btnTriggerChatgpt : btnTriggerGemini, !!p.notice);
        const inner = p.service === "chatgpt" ? webInnerChatgpt : webInnerGemini;
        if (!inner) return;
        if (p.error) {
          inner.innerHTML = '<div class="web-slot-status error">' + escapeHTML(p.error) + '</div>';
        } else if (!p.ready) {
          inner.innerHTML = '<div class="web-slot-status loading">' + escapeHTML(texts.app.webLoading) + '</div>';
        }
      });
    }
    if (event.error) {
      common.showInputError(event.error);
    }
  };

  web.workspaceApi = {
    activeWebServices: activeWebServices,
    getHeightPercent: function () { return activeWebServices.size === 0 ? 0 : webHeightPercent; },
    setHeightPercent: function (height) {
      cancelOpenAnimation();
      if (height <= 0) {
        closeAllWebWorkspace();
      } else {
        webHeightPercent = clampHeightPercent(height);
        updateWebWorkspaceLayout();
      }
    },
    updateLayout: updateWebWorkspaceLayout,
    toggleService: toggleWebService,
    closeService: closeWebService,
    closeAll: closeAllWebWorkspace
  };

  web.syncWebWorkspaceSurface = syncWebWorkspaceSurface;
  readSurfaceColor();
  watchModals();
  if (typeof window.matchMedia === "function") {
    const scheme = window.matchMedia("(prefers-color-scheme: dark)");
    if (scheme.addEventListener) scheme.addEventListener("change", syncWebWorkspaceSurface);
  }
  web.cancelOpenAnimation = cancelOpenAnimation;
  web.clampHeightPercent = clampHeightPercent;
  web.updateWebWorkspaceUrlsAndIcons = updateWebWorkspaceUrlsAndIcons;
  web.updateWebWorkspaceLayout = updateWebWorkspaceLayout;
  web.viewportSize = viewportSize;
  web.toggleWebService = toggleWebService;
  web.openWebService = openWebService;
  web._closeLinePercent = closeLinePercent;
  web._startBounceClose = startBounceClose;
  web._isAnimatingOpen = function () { return isAnimatingOpen; };
  web.getRememberedClickCloseHeightPercent = function () { return rememberedClickCloseHeightPercent; };
  web.setRememberedClickCloseHeightPercent = function (height) { rememberedClickCloseHeightPercent = height; };
  web.setNativeFixedHeightPx = function (height) { nativeFixedHeightPx = height; };
  web.getConfirmedWebUrls = function () { return confirmedWebUrls; };
  web.hasActiveWebService = function (service) { return activeWebServices.has(service); };
  web.hasActiveWebServices = function () { return activeWebServices.size > 0; };
  web.getActiveWebServices = function () { return activeWebServices; };
  web.getWebHeightPercent = function () { return webHeightPercent; };
  web.setWebHeightPercent = function (height) { webHeightPercent = height; };
  web._setPullHeight = function (height) {
    if (webWorkspaceContainer) webWorkspaceContainer.style.height = height + "px";
  };
})();
