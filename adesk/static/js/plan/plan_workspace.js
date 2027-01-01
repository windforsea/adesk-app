(function () {
  "use strict";

  const { common, texts, plan, web } = window.ADesk;

  const TEXTS = texts.planWorkspace;
  let linkPlanReference;
  plan.configurePlanReference = function (link) { linkPlanReference = link; };

  const sessionCache = Object.create(null);

  const workspace = {
    currentRoomKey: null,
    isOpenState: false,
    currentHeightPx: 0,
    lastValidHeightPx: 0,
    requestGeneration: 0,
    currentSources: [],
    currentSourceCursor: null,
    currentPageCursor: null,
    pageHistory: [],
    selectedSourceKey: null,
    isReadingDocument: false,
    selectedItem: null,
    documentText: null,
    eventsBound: false,
    transientHeight: false,
    fileToolsKey: undefined,
    catalogFingerprint: null,
  };
  const {
    makeSourceKey,
    renderSourceContext,
    loadPlanSources,
    selectSourceByKey
  } = plan._createPlanWorkspaceSources(workspace, sessionCache, {
    saveCurrentRoomSession, showStatusMessage, updateReferenceButton
  });

  function getSessionKey(state) {
    return common.roomScopeKey(state || common.getCurrentState());
  }

  function getAvailableBounds() {
    const vh = (typeof window !== "undefined" && window.innerHeight) ? window.innerHeight : 800;
    const topOffset = 0;
    if (common.isNarrowRemote()) {
      return { top: topOffset, maxBottom: vh, maxHeight: vh, minHeight: vh, defaultHeight: vh };
    }
    let maxBottom = vh * 0.85;

    const rect = common.measureComposerLayout();
    if (rect && typeof rect.top === "number" && rect.top > 0) {
      maxBottom = rect.top;
    }

    const content = document.getElementById("window-content");
    const contentTop = content ? content.getBoundingClientRect().top : 0;
    const maxHeight = Math.max(0, Math.min(vh, maxBottom) - contentTop - topOffset);
    const minHeight = Math.min(120, maxHeight);
    const defaultHeight = Math.min(maxHeight, Math.max(minHeight, vh * 0.65));

    return {
      top: topOffset,
      maxBottom: maxBottom,
      maxHeight: maxHeight,
      minHeight: minHeight,
      defaultHeight: defaultHeight
    };
  }

  function savedScrollTop(key = workspace.currentRoomKey) {
    return (sessionCache[key] || {}).scrollTop || 0;
  }

  function restoreScroll(scrollTop = savedScrollTop(), body = document.getElementById("plan-workspace-body")) {
    if (body) body.scrollTop = scrollTop;
  }

  function clampHeight(bounds, height) {
    return Math.min(bounds.maxHeight, Math.max(workspace.transientHeight ? 0 : bounds.minHeight, height));
  }

  function saveCurrentRoomSession() {
    if (!workspace.currentRoomKey) return;
    const bodyEl = typeof document !== "undefined" && document.getElementById("plan-workspace-body");
    const scrollTop = workspace.isOpenState && !workspace.transientHeight && workspace.currentHeightPx >= 82 && bodyEl
      ? bodyEl.scrollTop : savedScrollTop();
    sessionCache[workspace.currentRoomKey] = {
      isOpen: workspace.isOpenState,
      height: workspace.transientHeight || common.isNarrowRemote() ? workspace.lastValidHeightPx : (workspace.currentHeightPx || workspace.lastValidHeightPx),
      lastValidHeight: workspace.lastValidHeightPx,
      selectedKey: workspace.selectedSourceKey,
      scrollTop: scrollTop,
      cursor: workspace.currentSourceCursor,
      pageCursor: workspace.currentPageCursor,
      selectedItem: workspace.selectedItem,
      text: workspace.documentText,
      pageHistory: [...workspace.pageHistory],
      sources: workspace.currentSources,
      sourceOrder: workspace.sourceOrder || []
    };
  }

  function restoreRoomSession(roomKey) {
    workspace.transientHeight = false;
    workspace.currentRoomKey = roomKey;
    const saved = sessionCache[roomKey] || {};
    const bounds = getAvailableBounds();
    workspace.isOpenState = !!saved.isOpen;
    workspace.lastValidHeightPx = saved.lastValidHeight || saved.height || bounds.defaultHeight;
    workspace.currentHeightPx = workspace.isOpenState ? (saved.height || workspace.lastValidHeightPx) : 0;
    workspace.selectedSourceKey = saved.selectedKey || null;
    workspace.currentSourceCursor = saved.cursor ?? null;
    workspace.currentPageCursor = saved.pageCursor ?? null;
    workspace.selectedItem = saved.selectedItem || null;
    workspace.documentText = saved.text ?? null;
    workspace.pageHistory = saved.pageHistory || [];
    workspace.currentSources = saved.sources || [];
    workspace.sourceOrder = saved.sourceOrder || [];
  }

  function updateLayout() {
    renderLayout();
  }

  let wasFullPage = false;

  function renderLayout(measuredBounds) {
    updateReferenceButton(true);
    const container = typeof document !== "undefined" && document.getElementById("plan-workspace-container");
    const panel = typeof document !== "undefined" && document.getElementById("plan-workspace-panel");
    const triggerBtn = typeof document !== "undefined" && document.getElementById("btn-trigger-plan");
    if (!container || !panel) return;

    const bounds = measuredBounds || getAvailableBounds();
    const webActive = web.hasActiveWebServices();
    if (triggerBtn) triggerBtn.setAttribute("aria-expanded", String(workspace.isOpenState));

    if (!workspace.isOpenState) {
      container.classList.remove("open"); container.classList.add("collapsed");
      container.style.height = "0px";
      panel.style.display = "none";
      if (triggerBtn) triggerBtn.classList.remove("active");
      document.body.classList.toggle("plan-open", false);
      document.documentElement.style.removeProperty("--plan-pull-buttons-top");
      if (webActive && web.updateWebWorkspaceLayout) web.updateWebWorkspaceLayout();
      return;
    }

    container.classList.remove("collapsed");
    container.classList.add("open");
    const visible = bounds.maxHeight > 0;
    panel.style.display = visible ? "flex" : "none";
    if (triggerBtn) triggerBtn.classList.add("active");
    const fullPage = common.isNarrowRemote();
    if (!fullPage && wasFullPage) workspace.currentHeightPx = workspace.lastValidHeightPx;
    wasFullPage = fullPage;
    const clampedHeight = clampHeight(bounds, workspace.transientHeight ? workspace.currentHeightPx
      : fullPage ? bounds.maxHeight
      : (workspace.currentHeightPx || workspace.lastValidHeightPx || bounds.defaultHeight));
    workspace.currentHeightPx = clampedHeight;
    if (!workspace.transientHeight && !fullPage) workspace.lastValidHeightPx = clampedHeight;
    const wasCompact = container.classList.contains("compact");
    if (clampedHeight < 82) container.classList.add("compact");
    else container.classList.remove("compact");
    const titlebarHeight = fullPage ? 0 : common.titlebarHeightPx();
    const layerHeight = visible ? clampedHeight + titlebarHeight : 0;
    container.style.height = `${layerHeight}px`;
    panel.style.height = `${clampedHeight + titlebarHeight}px`;
    if (visible) document.documentElement.style.setProperty("--plan-pull-buttons-top", layerHeight + "px");
    else document.documentElement.style.removeProperty("--plan-pull-buttons-top");
    document.body.classList.toggle("plan-open", visible);
    const header = document.getElementById("plan-workspace-header");
    const viewBtn = document.getElementById("btn-trigger-chatgpt");
    if (header && viewBtn && triggerBtn && typeof window.getComputedStyle === "function") {
      const headerStyle = window.getComputedStyle(header);
      const left = header.getBoundingClientRect().left + parseFloat(headerStyle.paddingLeft);
      const right = header.getBoundingClientRect().right - parseFloat(headerStyle.paddingRight);
      header.style.setProperty("--plan-title-width", Math.max(0, viewBtn.getBoundingClientRect().left - left - 8) + "px");
      header.style.setProperty("--plan-controls-width", Math.max(0, right - triggerBtn.getBoundingClientRect().right - 8) + "px");
    }
    if (wasCompact && clampedHeight >= 82) restoreScroll();
    if (webActive && web.updateWebWorkspaceLayout) web.updateWebWorkspaceLayout(workspace.transientHeight);
  }

  function setHeight(heightPx, temporary) {
    if (!Number.isFinite(heightPx)) return;
    const settling = workspace.transientHeight && temporary !== true;
    workspace.transientHeight = temporary === true;
    const bounds = getAvailableBounds();
    const clamped = clampHeight(bounds, heightPx);
    workspace.currentHeightPx = clamped;
    if (!workspace.transientHeight && !common.isNarrowRemote()) workspace.lastValidHeightPx = clamped;
    if (workspace.isOpenState) renderLayout(bounds);
    if (settling && workspace.isOpenState) restoreScroll();
  }

  function showStatusMessage(msg, type) {
    const statusEl = typeof document !== "undefined" && document.getElementById("plan-status-message");
    if (!statusEl) return;
    statusEl.textContent = msg;
    statusEl.className = `plan-status-message ${type || "error"}`;
    statusEl.style.display = "block";
  }

  function openWorkspace(initialHeight, loadSources = true) {
    if (workspace.isOpenState) return;
    if (plan.planButtonSignal) plan.planButtonSignal.acknowledge();
    const scrollTop = savedScrollTop();
    workspace.isOpenState = true;
    const bounds = getAvailableBounds();
    workspace.transientHeight = Number.isFinite(initialHeight);
    workspace.currentHeightPx = workspace.transientHeight ? initialHeight : (workspace.lastValidHeightPx || bounds.defaultHeight);
    if (loadSources) workspace.isReadingDocument = true;
    updateLayout();
    restoreScroll(scrollTop);
    saveCurrentRoomSession();

    if (!loadSources) return;
    updateReferenceButton();
    if (workspace.currentSources.length === 0) {
      loadPlanSources();
    } else {
      loadPlanSources(workspace.currentPageCursor);
    }
  }

  function closeWorkspace() {
    document.body.classList.remove("plan-pulling");
    if (plan._planWorkspaceDrag) plan._planWorkspaceDrag.cancel();
    if (!workspace.isOpenState) { updateLayout(); return; }
    saveCurrentRoomSession();
    workspace.isOpenState = false;
    workspace.currentHeightPx = 0;
    workspace.transientHeight = false;
    workspace.requestGeneration++;
    workspace.isReadingDocument = false;
    saveCurrentRoomSession();
    updateLayout();
  }

  function toggleWorkspace() {
    if (workspace.isOpenState) closeWorkspace();
    else openWorkspace();
  }

  function renderPlanWorkspace(state) {
    const newRoomKey = getSessionKey(state);
    const hideClosed = document.getElementById("plan-hide-closed");
    if (hideClosed && !hideClosed.disabled) hideClosed.checked = (state.ui_prefs || {}).plan_hide_closed !== false;
    const fingerprint = JSON.stringify([(state.proposals || []).map(p => [p.id, p.updated_at, p.plan_path, p.status, p.plan_lifecycle, p.plan_progress, p.evidence, p.retain_plan_file, p.plan_file]), state.plan_file_retention, state.ui_prefs && state.ui_prefs.plan_hide_closed]);
    if (newRoomKey !== workspace.currentRoomKey) {
      workspace.catalogFingerprint = fingerprint;
      if (plan._planWorkspaceDrag) plan._planWorkspaceDrag.cancel(true);
      saveCurrentRoomSession();
      workspace.requestGeneration++;
      restoreRoomSession(newRoomKey);
      workspace.isReadingDocument = workspace.isOpenState;
      const content = document.getElementById("plan-markdown-content");
      const body = document.getElementById("plan-workspace-body");
      const title = document.getElementById("plan-current-title");
      const ref = document.getElementById("plan-ref-name");
      const select = document.getElementById("plan-source-select");
      const empty = document.getElementById("plan-empty-state");
      if (select) select.querySelectorAll("option").forEach(option => option.remove());
      if (empty) {
        empty.textContent = TEXTS.selectPrompt;
        empty.style.display = workspace.selectedItem ? "none" : "flex";
      }
      if (content) content.replaceChildren();
      if (content && workspace.documentText !== null && workspace.documentText !== undefined) common.renderMarkdownInto(content, workspace.documentText);
      if (title) title.textContent = workspace.selectedItem ? workspace.selectedItem.title || workspace.selectedItem.path : TEXTS.noSelectedDocument;
      if (ref) ref.textContent = workspace.selectedItem ? workspace.selectedItem.title || workspace.selectedItem.path : TEXTS.noSelectedPlan;
      updateReferenceButton();
      renderSourceContext();
      showStatusMessage("", "info");
      const status = document.getElementById("plan-status-message");
      if (status) status.style.display = "none";
      updateLayout();
      restoreScroll(savedScrollTop(newRoomKey), body);
      if (workspace.isOpenState) {
        loadPlanSources(workspace.currentPageCursor);
      }
      return;
    }

    if (fingerprint !== workspace.catalogFingerprint) {
      workspace.catalogFingerprint = fingerprint;
      if (workspace.isOpenState) loadPlanSources(workspace.currentPageCursor);
    }
    renderSourceContext();
    if (workspace.isOpenState && !workspace.isReadingDocument) {
      updateReferenceButton(true);
      updateLayout();
    }
  }

  async function openSource(source) {
    const scope = getSessionKey(), item = { ...source, source: { ...source } }, key = makeSourceKey(source);
    if (plan._planWorkspaceDrag) plan._planWorkspaceDrag.open(false);
    else openWorkspace(undefined, false);
    workspace.selectedSourceKey = ""; workspace.selectedItem = null; workspace.documentText = null;
    renderSourceContext();
    if (plan.planButtonSignal) plan.planButtonSignal.acknowledge();
    updateLayout();
    const loading = loadPlanSources(undefined, undefined, true), generation = workspace.requestGeneration;
    await loading;
    if (generation !== workspace.requestGeneration || scope !== getSessionKey() || !workspace.isOpenState) return;
    const listed = workspace.currentSources.find(s => makeSourceKey(s) === key);
    if (listed) Object.assign(item, listed, { source: { ...source } });
    workspace.currentSources = workspace.currentSources.filter(s => makeSourceKey(s) !== key);
    workspace.currentSources.push(item);
    const select = document.getElementById("plan-source-select");
    if (select && !Array.from(select.children).some(o => o.value === key)) common.appendOption(select, key, source.title || source.path || TEXTS.defaultTitle);
    if (select) select.value = key;
    return selectSourceByKey(key);
  }

  function getSelectedSource() {
    return workspace.selectedItem && workspace.selectedItem.source && !workspace.isReadingDocument && typeof workspace.documentText === "string"
      && workspace.currentRoomKey === getSessionKey() ? { ...workspace.selectedItem.source } : null;
  }

  function updateReferenceButton(onlyIfChanged) {
    const button = document.getElementById("btn-plan-chat-reference");
    const source = getSelectedSource();
    plan.updateQueueButton(source, workspace.selectedItem?.closed, () => {
      if (plan._planWorkspaceDrag) plan._planWorkspaceDrag.close();
      else closeWorkspace();
    });
    if (button) button.disabled = !source;
    const key = JSON.stringify(source);
    if (onlyIfChanged && key === workspace.fileToolsKey) return;
    workspace.fileToolsKey = key;
    if (plan.planFileTools) plan.planFileTools.render(source);
  }

  function setupDomEventListeners() {
    if (typeof document === "undefined" || workspace.eventsBound) return;
    workspace.eventsBound = true;

    const refBtn = document.getElementById("btn-plan-chat-reference");
    if (refBtn) {
      refBtn.disabled = true;
      refBtn.addEventListener("click", function () {
        const source = getSelectedSource();
        if (!source || !linkPlanReference) return;
        linkPlanReference(source);
      });
    }

    const header = common.isRemotePhone() && document.getElementById("plan-workspace-header");
    if (header) {
      const back = common.createNode(null, "button", TEXTS.backToChat, "btn btn-secondary btn-sm");
      back.id = "btn-plan-back";
      back.type = "button";
      back.addEventListener("click", function () {
        if (plan._planWorkspaceDrag) plan._planWorkspaceDrag.close();
        else closeWorkspace();
      });
      header.insertBefore(back, header.children[0] || null);
    }

    const triggerBtn = document.getElementById("btn-trigger-plan");
    if (triggerBtn) {
      triggerBtn.addEventListener("click", function (e) {
        e.preventDefault();
        if (plan._planWorkspaceDrag) {
          if (!plan._planWorkspaceDrag.consumeClick(e)) plan._planWorkspaceDrag.toggle();
        } else toggleWorkspace();
      });
    }

    const closeBtn = document.getElementById("btn-close-plan-workspace");
    if (closeBtn) {
      closeBtn.addEventListener("click", function (e) {
        e.preventDefault();
        if (plan._planWorkspaceDrag) plan._planWorkspaceDrag.close();
        else closeWorkspace();
      });
    }

    const refreshBtn = document.getElementById("btn-plan-refresh");
    if (refreshBtn) {
      refreshBtn.addEventListener("click", function () {
        loadPlanSources(workspace.currentPageCursor, workspace.pageHistory);
      });
    }

    const selectEl = document.getElementById("plan-source-select");
    if (selectEl) {
      selectEl.addEventListener("change", function () {
        selectSourceByKey(selectEl.value);
      });
    }

    const prevBtn = document.getElementById("btn-plan-prev-page");
    if (prevBtn) {
      prevBtn.addEventListener("click", function () {
        if (workspace.pageHistory.length > 0) {
          loadPlanSources(workspace.pageHistory[workspace.pageHistory.length - 1], workspace.pageHistory.slice(0, -1));
        }
      });
    }

    const nextBtn = document.getElementById("btn-plan-next-page");
    if (nextBtn) {
      nextBtn.addEventListener("click", function () {
        if (workspace.currentSourceCursor !== null && workspace.currentSourceCursor !== undefined) {
          loadPlanSources(workspace.currentSourceCursor, [...workspace.pageHistory, workspace.currentPageCursor]);
        }
      });
    }
    const hideClosed = document.getElementById("plan-hide-closed");
    if (hideClosed) hideClosed.addEventListener("change", async () => {
      const context = getSessionKey(), value = hideClosed.checked;
      const state = common.getCurrentState();
      const previous = (state.ui_prefs || {}).plan_hide_closed !== false;
      hideClosed.disabled = true;
      state.ui_prefs = { ...state.ui_prefs, plan_hide_closed: value };
      loadPlanSources(null, []);
      try {
        await common.invokeBridge("save_ui_prefs", { plan_hide_closed: value });
      } catch (error) {
        if (context !== getSessionKey()) return;
        state.ui_prefs.plan_hide_closed = previous;
        hideClosed.checked = previous;
        await loadPlanSources(null, []);
        showStatusMessage(TEXTS.hideSaveFailed + common.errorText(error), "error");
      } finally {
        hideClosed.disabled = false;
      }
    });

    const bodyEl = document.getElementById("plan-workspace-body");
    if (bodyEl) {
      bodyEl.addEventListener("scroll", function () {
        if (workspace.isOpenState && !workspace.transientHeight && workspace.currentHeightPx >= 82 && !workspace.isReadingDocument && workspace.currentRoomKey && sessionCache[workspace.currentRoomKey]) {
          sessionCache[workspace.currentRoomKey].scrollTop = bodyEl.scrollTop;
        }
      });
    }
    const input = document.querySelector(".chat-input-container");
    if (typeof window.ResizeObserver === "function" && input) {
      const observer = new window.ResizeObserver(updateLayout);
      observer.observe(input);
    }
    if (typeof window.MutationObserver === "function") {
      let remoteHeight = null;
      const observer = new window.MutationObserver(function () {
        const height = document.documentElement.style.getPropertyValue("--remote-height");
        if (height === remoteHeight) return;
        remoteHeight = height;
        updateLayout();
      });
      observer.observe(document.documentElement, { attributes: true, attributeFilter: ["style"] });
    }
  }

  if (typeof document !== "undefined") {
    if (document.readyState === "loading") {
      document.addEventListener("DOMContentLoaded", setupDomEventListeners);
    } else {
      setupDomEventListeners();
    }
  }

  plan.planWorkspace = {
    isOpen: function () { return workspace.isOpenState; },
    getHeight: function () { return workspace.currentHeightPx; },
    getLastValidHeight: function () { return workspace.lastValidHeightPx; },
    setHeight: setHeight,
    getAvailableBounds: getAvailableBounds,
    updateLayout: updateLayout,
    toggle: toggleWorkspace,
    open: openWorkspace,
    close: closeWorkspace,
    render: renderPlanWorkspace,
    loadSources: loadPlanSources,
    selectSource: selectSourceByKey,
    getSelectedSource: getSelectedSource,
    openSource: openSource,
    setupDomEventListeners: setupDomEventListeners
  };

  plan.renderPlanWorkspace = renderPlanWorkspace;
})();
