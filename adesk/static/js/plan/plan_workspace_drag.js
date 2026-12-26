(function () {
  "use strict";

  const { common, plan } = window.ADesk;

  const CLOSE_LINE_PX = 84;
  const drag = common.createDragGesture();
  let bound = false, activeSlide = null, generation = 0;
  let animationGoal, reversing = false;
  const workspace = () => plan.planWorkspace;
  const container = () => document.getElementById("plan-workspace-container");

  function cancel(restore) {
    generation++;
    const wasAnimating = activeSlide !== null;
    if (activeSlide) {
      activeSlide.cancel();
      activeSlide = null;
    }
    document.body.classList.remove("plan-closing");
    const g = drag.cancel();
    if (container()) container().classList.remove("dragging");
    if (restore && g) {
      if (g.open) workspace().setHeight(g.height);
      else workspace().close(true);
    } else if (restore && wasAnimating && workspace().isOpen()) {
      if (animationGoal === 0) workspace().close();
      else workspace().setHeight(animationGoal);
    }
  }

  function animate(target, complete, durationScale, goal = target) {
    cancel();
    animationGoal = goal;
    const token = generation, start = workspace().getHeight();
    if (goal === 0) document.body.classList.add("plan-closing");
    const slide = common.runSlide(eased => {
      if (token !== generation) return;
      workspace().setHeight(start + (target - start) * eased, true);
    }, {
      durationScale: durationScale,
      onDone: () => {
        if (token !== generation) return;
        activeSlide = null;
        workspace().setHeight(target, true);
        document.body.classList.remove("plan-closing");
        if (complete) complete();
        else workspace().setHeight(target);
      }
    });
    if (slide.isActive()) activeSlide = slide;
  }

  function close() {
    if (workspace().isOpen()) animate(0, () => workspace().close());
  }

  function open(loadSources) {
    if (workspace().isOpen() && !(activeSlide !== null && animationGoal === 0)) return;
    workspace().open(0, loadSources);
    animate(openHeight());
  }

  function openHeight() {
    const bounds = workspace().getAvailableBounds();
    return common.isNarrowRemote() ? bounds.maxHeight
      : Math.min(bounds.maxHeight, workspace().getLastValidHeight() || bounds.defaultHeight);
  }

  function isClosing() {
    return activeSlide !== null && animationGoal === 0;
  }

  function toggle() {
    const reopen = (reversing || isClosing()) && workspace().isOpen();
    reversing = false;
    if (reopen) animate(openHeight());
    else if (workspace().isOpen()) close();
    else open();
  }

  function consumeClick(e) {
    return drag.consumeClick(e);
  }

  function closeLine() {
    return CLOSE_LINE_PX;
  }

  function pointerDown(e) {
    if (common.isNarrowRemote() || drag.current() || (e.button !== undefined && e.button !== 0) || e.isPrimary === false) return;
    reversing = isClosing();
    cancel();
    const g = drag.start(e, e.currentTarget || e.target);
    Object.assign(g, { y: e.clientY, height: workspace().isOpen() ? workspace().getHeight() : 0,
      open: workspace().isOpen(), line: closeLine() });
  }

  function pointerMove(e) {
    if (!drag.matches(e)) return;
    const g = drag.current();
    const delta = e.clientY - g.y;
    if (!drag.passThreshold(delta)) return;
    document.body.classList.add("plan-pulling");
    if (container()) container().classList.add("dragging");
    if (!workspace().isOpen()) workspace().open(0);
    let height = g.height + delta;
    if (g.height >= g.line && height < g.line) height = common.rubberBand(height, g.line);
    workspace().setHeight(height, true);
    e.preventDefault();
  }

  function pointerUp(e) {
    if (!drag.matches(e)) return;
    pointerMove(e);
    const g = drag.end(e);
    if (container()) container().classList.remove("dragging");
    if (!g.dragging) return;
    const height = workspace().getHeight();
    if (height <= g.line) {
      animate(Math.min(workspace().getAvailableBounds().maxHeight, height + 12), () => {
        animate(0, () => workspace().close(), 0.92);
      }, 0.48, 0);
    } else {
      document.body.classList.remove("plan-pulling");
      workspace().setHeight(height);
    }
  }

  function pointerCancel(e) {
    if (drag.matches(e)) {
      document.body.classList.remove("plan-pulling");
      cancel(true);
    }
  }

  function keyDown(e) {
    if (!["Enter", " ", "ArrowUp", "ArrowDown", "Escape"].includes(e.key)) return;
    e.preventDefault();
    e.stopPropagation();
    if (e.repeat && (e.key === "Enter" || e.key === " ")) return;
    const press = e.key === "Enter" || e.key === " ";
    if (activeSlide !== null && press) {
      toggle();
      return;
    }
    if (isClosing()) {
      cancel(true);
      return;
    }
    cancel(true);
    if (e.key === "Escape") workspace().close();
    else if (press) toggle();
    else {
      if (!workspace().isOpen()) workspace().open();
      workspace().setHeight(workspace().getHeight() + (e.key === "ArrowUp" ? -24 : 24));
    }
  }

  function setup() {
    if (bound) return;
    const trigger = document.getElementById("btn-trigger-plan");
    if (!trigger) return;
    bound = true;
    trigger.addEventListener("pointerdown", pointerDown);
    trigger.addEventListener("lostpointercapture", pointerCancel);
    trigger.addEventListener("keydown", keyDown);
    window.addEventListener("pointermove", pointerMove);
    window.addEventListener("pointerup", pointerUp);
    window.addEventListener("pointercancel", pointerCancel);
    window.addEventListener("blur", () => {
      document.body.classList.remove("plan-pulling");
      cancel(true);
    });
  }

  plan._planWorkspaceDrag = { open, toggle, close, cancel, consumeClick, isInteracting: () => drag.current() !== null || activeSlide !== null };
  plan.setupPlanDragHandlers = setup;
})();
