(function () {
  "use strict";

  const { common, web, plan } = window.ADesk;

  const MIN_WIDTH = 280;
  const MAX_WIDTH_RATIO = 0.30;
  const BOUNCE_PX = 6;
  const BOUNCE_MS = 120;
  const beforeToggleListeners = new Set();
  const collapseListeners = new Set();
  const layoutListeners = new Set();
  let expandBlackboardFn = null;

  function notifyListeners(set, arg) {
    set.forEach(function (listener) {
      listener(arg);
    });
  }

  function initBlackboardResize() {
    const panel = document.getElementById("panel-right");
    const button = document.getElementById("btn-toggle-right");
    const arrow = document.getElementById("blackboard-strip-arrow");
    let rememberedWidth = null;
    const drag = common.createDragGesture();
    let generation = 0;
    let pendingGeneration = null;
    let bounceToken = 0;
    let wasCollapsed = panel.classList.contains("collapsed");

    function clampWidth(width) {
      return Math.min(Math.max(MIN_WIDTH, width), window.innerWidth * MAX_WIDTH_RATIO);
    }

    function rubberBandWidth(width) {
      return common.rubberBand(width, clampWidth(width));
    }

    function cancelBounce() {
      bounceToken += 1;
      panel.classList.remove("blackboard-bouncing");
    }

    function bounceTo(from, to) {
      const token = ++bounceToken;
      panel.classList.add("blackboard-bouncing");
      const overshoot = to + Math.sign(to - from) * BOUNCE_PX;
      const phases = common.prefersReducedMotion() ? [] : [[from, overshoot], [overshoot, to]];
      let phase = 0;
      let phaseStart = common.nowMs();
      function step() {
        if (token !== bounceToken) return;
        if (phase >= phases.length) {
          setWidth(to);
          panel.classList.remove("blackboard-bouncing");
          updateLayout();
          return;
        }
        const progress = Math.min(1, (common.nowMs() - phaseStart) / BOUNCE_MS);
        const eased = 1 - (1 - progress) * (1 - progress);
        const [start, end] = phases[phase];
        setWidth(start + (end - start) * eased);
        web.updateWebWorkspaceLayout();
        notifyListeners(layoutListeners, true);
        if (progress >= 1) {
          phase += 1;
          phaseStart = common.nowMs();
        }
        common.raf(step);
      }
      step();
    }

    function setWidth(width) {
      panel.style.setProperty("--blackboard-width", width + "px");
    }

    function updateToggleState() {
      const collapsed = panel.classList.contains("collapsed");
      if (arrow) arrow.textContent = collapsed ? "‹" : "›";
      button.setAttribute("aria-expanded", String(!collapsed));
      if (collapsed && !wasCollapsed) {
        notifyListeners(collapseListeners);
      }
      wasCollapsed = collapsed;
    }

    function saveCollapsed() {
      common.savePanelCollapsed("right", panel.classList.contains("collapsed"));
    }

    function updateLayout() {
      web.updateWebWorkspaceLayout();
      notifyListeners(layoutListeners, false);
      setTimeout(function () {
        web.updateWebWorkspaceLayout();
        notifyListeners(layoutListeners, false);
      }, 250);
    }

    function expandBlackboard() {
      if (!panel.classList.contains("collapsed")) return false;
      cancelBounce();
      panel.classList.remove("collapsed");
      if (common.isNarrowScreen()) {
        panel.style.setProperty("--blackboard-width", "");
        common.setPanelCollapsed("left", true);
      } else if (rememberedWidth !== null) {
        setWidth(clampWidth(rememberedWidth));
      } else {
        panel.style.setProperty("--blackboard-width", "");
      }
      updateToggleState();
      saveCollapsed();
      updateLayout();
      return true;
    }
    expandBlackboardFn = expandBlackboard;

    function queueLayout() {
      const currentGeneration = generation;
      if (pendingGeneration === currentGeneration) return;
      pendingGeneration = currentGeneration;
      common.raf(function () {
        if (pendingGeneration === currentGeneration) pendingGeneration = null;
        const gesture = drag.current();
        if (currentGeneration !== generation || !gesture || !gesture.dragging) return;
        web.updateWebWorkspaceLayout();
        notifyListeners(layoutListeners, true);
      });
    }

    function finishGesture(e, cancelled) {
      const finished = cancelled ? drag.cancel() : drag.end(e);
      generation += 1;
      document.body.classList.remove("blackboard-resizing");
      return finished;
    }

    function onPointerDown(e) {
      if (drag.current() || common.isNarrowScreen() || panel.classList.contains("collapsed")
          || (e.button !== undefined && e.button !== 0)) return;
      cancelBounce();
      generation += 1;
      Object.assign(drag.start(e, button), {
        startX: e.clientX,
        startInlineWidth: panel.style.getPropertyValue("--blackboard-width"),
        startWidth: panel.getBoundingClientRect().width,
        width: 0
      });
    }

    function onPointerMove(e) {
      if (!drag.matches(e)) return;
      if (common.isNarrowScreen()) {
        onPointerCancel(e);
        return;
      }
      const gesture = drag.current();
      const deltaX = e.clientX - gesture.startX;
      if (!drag.passThreshold(deltaX)) return;
      document.body.classList.add("blackboard-resizing");
      gesture.width = rubberBandWidth(gesture.startWidth - deltaX);
      setWidth(gesture.width);
      queueLayout();
    }

    function onPointerUp(e) {
      if (!drag.matches(e)) return;
      if (drag.current().dragging && Number.isFinite(e.clientX)) onPointerMove(e);
      if (!drag.current()) return;
      const finished = finishGesture(e, false);
      if (!finished.dragging) return;
      rememberedWidth = clampWidth(finished.width);
      if (rememberedWidth !== finished.width) bounceTo(finished.width, rememberedWidth);
      else updateLayout();
    }

    function onPointerCancel(e) {
      if (!drag.matches(e)) return;
      const finished = finishGesture(e, true);
      if (finished.startInlineWidth) panel.style.setProperty("--blackboard-width", finished.startInlineWidth);
      else panel.style.setProperty("--blackboard-width", "");
      if (finished.dragging) updateLayout();
    }

    button.addEventListener("pointerdown", onPointerDown);
    common.bindDragWindow({ move: onPointerMove, up: onPointerUp, cancel: onPointerCancel });
    button.addEventListener("lostpointercapture", onPointerCancel);
    if (typeof MutationObserver === "function") {
      new MutationObserver(updateToggleState).observe(panel, { attributes: true, attributeFilter: ["class"] });
    }
    button.addEventListener("click", function (e) {
      if (drag.consumeClick(e)) {
        e.preventDefault();
        e.stopPropagation();
        return;
      }
      notifyListeners(beforeToggleListeners);
      if (expandBlackboard()) return;
      cancelBounce();
      panel.classList.add("collapsed");
      if (common.isNarrowScreen()) {
        panel.style.setProperty("--blackboard-width", "");
      }
      updateToggleState();
      saveCollapsed();
      updateLayout();
    });
    updateToggleState();
  }

  plan.initBlackboardResize = initBlackboardResize;
  plan.expandBlackboard = function () {
    return expandBlackboardFn ? expandBlackboardFn() : false;
  };
  plan.onBlackboardBeforeToggle = function (listener) {
    if (typeof listener === "function") beforeToggleListeners.add(listener);
    return function () { beforeToggleListeners.delete(listener); };
  };
  plan.onBlackboardCollapse = function (listener) {
    if (typeof listener === "function") collapseListeners.add(listener);
    return function () { collapseListeners.delete(listener); };
  };
  plan.onBlackboardLayout = function (listener) {
    if (typeof listener === "function") layoutListeners.add(listener);
    return function () { layoutListeners.delete(listener); };
  };
})();
