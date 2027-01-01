(function () {
  "use strict";

  const { common, texts } = window.ADesk;
  const TEXTS = texts.layout;

  function positionTooltip(tip, anchor, point) {
    const width = window.innerWidth;
    const height = window.innerHeight || document.documentElement.clientHeight || 800;
    const rect = anchor.getBoundingClientRect();
    const inline = anchor.getAttribute("data-tooltip-inline") !== null;
    if (inline || tip.classList.contains("app-tooltip-inline")) {
      tip.classList.toggle("app-tooltip-inline", inline);
      tip.style.maxWidth = inline ? Math.max(0, rect.left - 16) + "px" : "";
    }
    const box = tip.getBoundingClientRect();
    if (inline) {
      tip.style.bottom = "auto";
      tip.style.left = Math.max(8, rect.left - box.width - 8) + "px";
      tip.style.top = Math.max(0, (rect.top + rect.bottom - box.height) / 2) + "px";
      return;
    }
    const dock = anchor.closest(".donate-dock");
    if (dock) {
      tip.style.bottom = "auto";
      tip.style.left = Math.max(8, rect.right - box.width) + "px";
      tip.style.top = Math.max(8, dock.getBoundingClientRect().top - box.height - 8) + "px";
      return;
    }
    const px = point ? point.clientX : (rect.left + rect.right) / 2;
    const py = point ? point.clientY : (rect.top + rect.bottom) / 2;
    const left = px < width / 2 ? px + 8 : px - box.width - 8;
    const top = py < height / 2 ? py + 8 : py - box.height - 8;
    tip.style.bottom = "auto";
    tip.style.left = Math.max(8, Math.min(left, width - box.width - 8)) + "px";
    tip.style.top = Math.max(8, Math.min(top, height - box.height - 8)) + "px";
  }
  common.positionTooltip = positionTooltip;

  const appTooltip = document.getElementById("app-tooltip");
  let tooltipAnchor = null;
  let dockObserver;
  let tooltipTimer = null;
  let describedBy = null;
  let tooltipPinned = false;
  function hideAppTooltip() {
    clearTimeout(tooltipTimer);
    dockObserver?.disconnect();
    appTooltip.hidden = true;
    if (tooltipAnchor) {
      if (tooltipPinned) tooltipAnchor.setAttribute("aria-expanded", "false");
      if (describedBy === null) tooltipAnchor.removeAttribute("aria-describedby");
      else tooltipAnchor.setAttribute("aria-describedby", describedBy);
    }
    tooltipAnchor = null;
    tooltipPinned = false;
    appTooltip.style.pointerEvents = "";
    appTooltip.style.userSelect = "";
    appTooltip.style.overflow = "";
  }
  common.showAppHelp = function (anchor, text) {
    hideAppTooltip();
    tooltipAnchor = anchor;
    describedBy = anchor.getAttribute("aria-describedby");
    tooltipPinned = true;
    anchor.setAttribute("aria-expanded", "true");
    anchor.setAttribute("aria-describedby", [describedBy, "app-tooltip"].filter(Boolean).join(" "));
    appTooltip.textContent = text;
    appTooltip.style.pointerEvents = "auto";
    appTooltip.style.userSelect = "text";
    appTooltip.style.overflow = "auto";
    appTooltip.hidden = false;
    positionTooltip(appTooltip, anchor);
  };
  function isOverflowTooltip(el) {
    const overflow = el.getAttribute("data-overflow-tooltip");
    return Boolean(overflow && (el.scrollWidth > el.clientWidth || overflow !== el.textContent));
  }
  let returningFocus = false;
  window.addEventListener("focus", () => {
    returningFocus = true;
    setTimeout(() => { returningFocus = false; }, 0);
  });

  function tooltipTarget(target, type) {
    let inRoomMenu = false;
    for (let el = target; el && el.getAttribute; el = el.parentElement) {
      const suppressCard = inRoomMenu && el.getAttribute("data-overflow-tooltip-card") !== null;
      if (!suppressCard && (el.getAttribute("data-tooltip") || isOverflowTooltip(el))) return el;
      if (el.classList && (el.classList.contains("btn-room-menu") || el.classList.contains("room-menu-dropdown"))) {
        inRoomMenu = true;
      }
      if (type === "focusin" && el === target && el.getAttribute("data-overflow-tooltip-card") !== null) {
        if (!el.matches(":focus-visible")) return null;

        const inner = el.querySelector("[data-overflow-tooltip]");
        if (inner && isOverflowTooltip(inner)) return inner;
      }
    }
    return null;
  }
  function openAppTooltip(event) {
    if (tooltipPinned) return;
    const anchor = tooltipTarget(event.target, event.type);
    if (!anchor) { hideAppTooltip(); return; }
    if (tooltipAnchor !== anchor) {
      hideAppTooltip();
      tooltipAnchor = anchor;
      describedBy = anchor.getAttribute("aria-describedby");
    } else if (event.type === "mouseover") return;
    function show() {
      appTooltip.textContent = anchor.getAttribute("data-tooltip") || anchor.getAttribute("data-overflow-tooltip");
      anchor.setAttribute("aria-describedby", [describedBy, "app-tooltip"].filter(Boolean).join(" "));
      appTooltip.hidden = false;
      const dock = anchor.closest(".donate-dock");
      if (dock && window.ResizeObserver) {
        dockObserver ??= new window.ResizeObserver(() => {
          if (tooltipAnchor && !appTooltip.hidden) positionTooltip(appTooltip, tooltipAnchor);
        });
        dockObserver.observe(dock);
      }
      positionTooltip(appTooltip, anchor, event.type === "mouseover" ? event : null);
    }
    clearTimeout(tooltipTimer);
    if (event.type === "focusin") show();
    else tooltipTimer = setTimeout(show, 300);
  }
  function leaveAppTooltip(event) {
    if (tooltipPinned) return;
    if (!tooltipAnchor || (event.relatedTarget && tooltipAnchor.contains(event.relatedTarget))) return;
    hideAppTooltip();
  }
  let afterTooltipsHidden = function () {};
  common.configureTooltips = function (afterHidden) { afterTooltipsHidden = afterHidden; };

  function hideTooltips(event) {
    if (tooltipPinned && event && appTooltip.contains(event.target)
        && ["mousedown", "click", "scroll"].includes(event.type)) return;
    hideAppTooltip();
    afterTooltipsHidden();
  }
  document.addEventListener("mouseover", openAppTooltip, true);
  document.addEventListener("focusin", event => {
    if (returningFocus) {
      returningFocus = false;
      hideAppTooltip();
      return;
    }
    openAppTooltip(event);
  }, true);
  document.addEventListener("mouseout", leaveAppTooltip, true);
  document.addEventListener("focusout", leaveAppTooltip, true);
  document.addEventListener("keydown", function (event) { if (event.key === "Escape") hideTooltips(); }, true);
  document.addEventListener("mousedown", hideTooltips, true);
  document.addEventListener("click", hideTooltips, true);
  document.addEventListener("scroll", hideTooltips, true);
  window.addEventListener("resize", hideTooltips);

  const panelLeft = document.getElementById("panel-left");
  const panelRight = document.getElementById("panel-right");
  const panelCenter = document.getElementById("panel-center");
  const btnToggleLeft = document.getElementById("btn-toggle-left");
  let wasNarrowViewport = false;

  function panelFor(side) { return side === "left" ? panelLeft : panelRight; }

  common.isPanelCollapsed = function (side) { return panelFor(side).classList.contains("collapsed"); };
  common.setPanelCollapsed = function (side, value) { panelFor(side).classList.toggle("collapsed", value); };
  common.measureComposerLayout = function () {
    const composer = document.querySelector(".chat-input-container");
    return composer ? composer.getBoundingClientRect() : null;
  };
  common.measureCenterPanel = function () { return panelCenter.getBoundingClientRect(); };
  common.centerPanelContains = function (target) { return panelCenter.contains(target); };
  common.setCenterPanelClass = function (name, enabled) { panelCenter.classList.toggle(name, enabled); };
  const SIGNAL_CLASSES = [["failure", "has-failure"], ["decision", "has-decision"], ["unread", "has-unread"]];
  common.setSignalClasses = function (el, signal) {
    if (!el) return;
    const kind = signal === "failure" || signal === "decision" || signal === "unread" ? signal : "";
    const hadSignal = SIGNAL_CLASSES.some(function ([, className]) { return el.classList.contains(className); });
    if (kind && !hadSignal) common.markSignalPhase(el);
    SIGNAL_CLASSES.forEach(function ([name, className]) {
      const enabled = kind === name;
      if (el.classList.contains(className) !== enabled) el.classList.toggle(className, enabled);
    });
  };
  common.setLeftPanelUnread = function (signal) {
    common.setSignalClasses(btnToggleLeft, signal);
  };
  common.onPanelTransitionEnd = function (listener) {
    for (const panel of [panelLeft, panelRight]) {
      panel.addEventListener("transitionend", function (event) {
        if (event.target !== panel || event.pseudoElement) return;
        if (["width", "margin-right", "transform"].includes(event.propertyName)) listener(event);
      });
    }
  };
  common.setupPanelToggle = function (onToggle) {
    btnToggleLeft.addEventListener("click", function () {
      const collapsed = panelLeft.classList.toggle("collapsed");
      if (!collapsed && isNarrowScreen()) panelRight.classList.add("collapsed");
      savePanelCollapsed("left", collapsed);
      onToggle();
    });
  };

  function isNarrowScreen() {
    return typeof window !== "undefined" && window.innerWidth <= 1000;
  }

  [panelLeft, panelRight].forEach(function (panel) {
    const running = new Set();
    let timer = null;
    const reduced = common.reducedMotionQuery();
    function finish() {
      clearTimeout(timer);
      running.clear();
      panel.classList.remove("is-animating");
    }
    panel.addEventListener("transitionrun", function (event) {
      if (event.target !== panel || !["width", "transform"].includes(event.propertyName)) return;
      if (reduced.matches) { finish(); return; }
      const style = window.getComputedStyle(panel);
      const milliseconds = value => value.split(",").map(v => parseFloat(v) * (v.trim().endsWith("ms") ? 1 : 1000));
      const durations = milliseconds(style.transitionDuration);
      const delays = milliseconds(style.transitionDelay);
      const duration = Math.max(...durations.map((v, i) => v + delays[i % delays.length]));
      if (!(duration > 0)) { finish(); return; }
      running.add(event.propertyName);
      panel.classList.add("is-animating");
      clearTimeout(timer);
      timer = setTimeout(finish, duration + 100);
    });
    function ended(event) {
      if (event.target !== panel || !running.delete(event.propertyName)) return;
      if (!running.size) finish();
    }
    panel.addEventListener("transitionend", ended);
    panel.addEventListener("transitioncancel", ended);
    if (reduced && reduced.addEventListener) reduced.addEventListener("change", function () { if (reduced.matches) finish(); });
  });

  let renderApp;

  common.configureRender = function (render) { renderApp = render; };
  common.renderUI = function (state, options) {
    if (!state) return false;
    return renderApp(state, options);
  };

  const pendingPanels = {left: null, right: null};

  function savePanelCollapsed(side, collapsed) {
    const pending = {value: collapsed, root: common.projectRoot(), resolved: false};
    pendingPanels[side] = pending;
    return common.invokeBridge("save_ui_prefs", {[side + "_collapsed"]: collapsed}).then(function () {
      if (pendingPanels[side] === pending) pending.resolved = true;
    }, function () {
      if (pendingPanels[side] === pending) pendingPanels[side] = null;
    });
  }

  function panelCollapsed(side, prefs) {
    const stateValue = Boolean(prefs[side + "_collapsed"]);
    const pending = pendingPanels[side];
    if (!pending) return stateValue;
    if (pending.root !== common.projectRoot() || (pending.resolved && pending.value === stateValue)) {
      pendingPanels[side] = null;
      return stateValue;
    }
    return pending.value;
  }

  function adjustPanelsForViewport() {
    if (isNarrowScreen()) {
      if (!wasNarrowViewport) {
        panelLeft.classList.add("collapsed");
        panelRight.classList.add("collapsed");
      }
      wasNarrowViewport = true;
      return;
    }
    wasNarrowViewport = false;

    const prefs = common.getCurrentState()?.ui_prefs || {};
    panelLeft.classList.toggle("collapsed", panelCollapsed("left", prefs));
    panelRight.classList.toggle("collapsed", panelCollapsed("right", prefs));
  }

  common.isNarrowScreen = isNarrowScreen;
  common.isNarrowRemote = function () { return common.isRemotePhone() && isNarrowScreen(); };
  common.adjustPanelsForViewport = adjustPanelsForViewport;
  common.savePanelCollapsed = savePanelCollapsed;


  const APP_TEXTS = texts.app;
  const storageErrorBar = document.getElementById("storage-error-bar");
  let startupErrorShown = false;
  let closeConfirmationPending = false;
  let olderStateDialog = null;
  let olderStateToken = null;
  let recoveryDialog = null;
  let recoveryToken = null;
  const quarantineShown = new Set();

  async function runAndRefresh(buttons, call) {
    for (const button of buttons) button.disabled = true;
    try {
      await call();
      common.renderUI(await common.invokeBridge("get_state"));
    } catch (err) {
      common.showInputError(err.message || String(err));
    } finally {
      for (const button of buttons) button.disabled = false;
    }
  }

  function stateDialog(id, label, message, choices, focusIndex) {
    const dialog = common.createNode(null, "div", null, "modal-backdrop");
    dialog.id = id;
    dialog.setAttribute("role", "dialog");
    dialog.setAttribute("aria-modal", "true");
    dialog.setAttribute("aria-label", label);
    const card = common.createNode(dialog, "div", null, "modal-card modal-body");
    common.createNode(card, "p", message);
    const buttons = choices.map(function (choice) {
      const button = common.createNode(card, "button", choice.text, "btn btn-secondary");
      button.id = choice.id;
      button.type = "button";
      button.addEventListener("click", async function () {
        if (!choice.call) { dialog.remove(); return; }
        await runAndRefresh(buttons, () => choice.call());
      });
      return button;
    });
    document.body.appendChild(dialog);
    buttons[focusIndex].focus();
    return dialog;
  }

  function showStateRecovery(pending) {
    if (recoveryToken === pending.token) return;
    if (recoveryDialog) recoveryDialog.remove();
    recoveryToken = pending.token;
    recoveryDialog = stateDialog("state-recovery-dialog", APP_TEXTS.recoveryLabel, APP_TEXTS.recoveryText, [
      { id: "state-recovery-open", text: APP_TEXTS.recoveryOpen, call: () => common.invokeBridge("open_new_state", pending.token) },
      { id: "state-recovery-cancel", text: APP_TEXTS.cancel, call: null }
    ], 1);
  }

  function showOlderState(event) {
    const message = APP_TEXTS.olderStateText(event.project_name, event.unsaved_answers);
    if (olderStateToken === event.token) {
      const text = olderStateDialog.querySelector("p");
      if (text.textContent !== message) text.textContent = message;
      return;
    }
    if (olderStateDialog) olderStateDialog.remove();
    olderStateToken = event.token;
    olderStateDialog = stateDialog("older-state-dialog", APP_TEXTS.olderStateLabel, message,
      [["keep", APP_TEXTS.keepCurrent], ["disk", APP_TEXTS.useDisk]].map(item => ({
        id: "older-state-" + item[0], text: item[1],
        call: () => common.invokeBridge("resolve_older_state", event.token, item[0])
      })), 0);
  }

  function setupStorageReload() {
    const bar = storageErrorBar;
    if (!bar || document.getElementById("storage-reload")) return;
    bar.textContent = APP_TEXTS.storageStopped;
    const button = common.createNode(null, "button", APP_TEXTS.storageReload, "btn btn-secondary btn-sm");
    button.id = "storage-reload";
    button.type = "button";
    button.addEventListener("click", () => runAndRefresh([button], () => common.invokeBridge("reload_state")));
    bar.appendChild(button);
  }

  async function confirmClose(event) {
    if (closeConfirmationPending) return;
    closeConfirmationPending = true;
    try {
      const force = await common.confirmDialog((event.error || APP_TEXTS.closeFailed) + APP_TEXTS.forceClose);
      await common.invokeBridge("window_confirm_close", force);
    } catch (err) {
      common.showInputError(err.message || String(err));
    } finally {
      closeConfirmationPending = false;
    }
  }

  common.syncOlderState = function (olderState) {
    setupStorageReload();
    if (olderState) showOlderState(olderState);
    else if (olderStateDialog) {
      olderStateDialog.remove();
      olderStateDialog = null;
      olderStateToken = null;
    }
  };
  common.syncStorageAndStartup = function (state) {
    if (storageErrorBar) storageErrorBar.style.display = state.runtime_error ? "block" : "none";
    if (state.startup_error && !startupErrorShown) {
      startupErrorShown = true;
      common.showInputError(state.startup_error);
    }
    if (state.startup_error && state.startup_recovery) showStateRecovery(state.startup_recovery);
    else if (recoveryDialog) {
      recoveryDialog.remove();
      recoveryDialog = null;
      recoveryToken = null;
    }
    if (state.quarantine_notice && !quarantineShown.has(state.quarantine_notice.token)) {
      const notice = state.quarantine_notice;
      quarantineShown.add(notice.token);
      common.showInputError(APP_TEXTS.quarantine(notice.message, notice.backup_path, notice.quarantine_path));
    }
  };
  common.showOlderState = showOlderState;
  common.confirmClose = confirmClose;

  const maximizeButton = document.getElementById("btn-window-maximize");
  const dragRegion = document.getElementById("window-drag-region");
  let windowMovable = false;
  common.updateWindowState = function (state) {
    windowMovable = state.movable === true;
    document.querySelectorAll(".window-resize-edge").forEach(function (edge) { edge.hidden = !state.resizable || state.maximized; });
    maximizeButton.setAttribute("aria-label", state.maximized ? TEXTS.restore : TEXTS.maximize);
    maximizeButton.innerHTML = '<svg viewBox="0 0 12 12" aria-hidden="true"><path d="' +
      (state.maximized ? "M3.5 3.5v-2h7v7h-2M1.5 3.5h7v7h-7z" : "M1.5 1.5h9v9h-9z") + '"/></svg>';
  };
  async function controlWindow(method) {
    try {
      const state = await common.invokeBridge(method);
      if (state && typeof state.maximized === "boolean") common.updateWindowState(state);
    } catch (error) {
      common._writeInputError(error.message);
    }
  }
  if (common.isRemoteScreen()) return;
  document.getElementById("btn-window-minimize").addEventListener("click", function () { controlWindow("window_minimize"); });
  maximizeButton.addEventListener("click", function () { controlWindow("window_toggle_maximize"); });
  document.getElementById("btn-window-close").addEventListener("click", function () { controlWindow("window_close"); });
  dragRegion.addEventListener("dblclick", function () { if (!windowMovable) controlWindow("window_toggle_maximize"); });
  dragRegion.addEventListener("mousedown", function (event) {
    if (event.button !== 0 || !windowMovable) return;
    event.stopPropagation();
    event.preventDefault();
    if (event.detail === 2) {
      controlWindow("window_toggle_maximize");
      return;
    }
    common.invokeBridge("window_start_move").catch(function (error) {
      common._writeInputError(error.message);
    });
  });
  window.addEventListener("pywebviewready", function () { controlWindow("window_get_state"); });
  document.querySelectorAll(".window-resize-edge").forEach(function (edge) {
    edge.addEventListener("pointerdown", function (event) {
      if (event.button !== 0) return;
      event.preventDefault();
      common.invokeBridge("window_start_resize", edge.dataset.resize).catch(function (error) {
        common._writeInputError(error.message);
      });
    });
  });
})();
