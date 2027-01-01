(function () {
  "use strict";

  const { common } = window.ADesk;

  const DRAG_THRESHOLD_PX = 5;
  const RUBBER_BAND_RATIO = 0.175;
  const MAX_FRAME_MS = 34;

  function nowMs() {
    const perf = window.performance || (typeof performance !== "undefined" ? performance : null);
    return perf && typeof perf.now === "function" ? perf.now() : Date.now();
  }
  function raf(callback) {
    if (typeof window.requestAnimationFrame === "function") return window.requestAnimationFrame(callback);
    if (typeof requestAnimationFrame === "function") return requestAnimationFrame(callback);
    return setTimeout(function () { callback(nowMs()); }, 16);
  }
  function cancelRaf(id) {
    if (typeof window.cancelAnimationFrame === "function") return window.cancelAnimationFrame(id);
    if (typeof cancelAnimationFrame === "function") return cancelAnimationFrame(id);
    clearTimeout(id);
  }
  function reducedMotionQuery() {
    return typeof window.matchMedia === "function"
      ? window.matchMedia("(prefers-reduced-motion: reduce)") : { matches: false };
  }
  function prefersReducedMotion() {
    return Boolean(reducedMotionQuery().matches);
  }
  const sizeMotions = new WeakMap();

  function readSlideTiming(options) {
    const opts = options || {};
    const read = common.rootCssReader();
    const durationText = read("--slide-duration");
    const parsed = parseFloat(durationText);
    const cssMs = (Number.isFinite(parsed) ? parsed : 250) * (/[^m]s$/.test(durationText) ? 1000 : 1);
    const duration = (opts.durationMs || cssMs) * (opts.durationScale || 1);
    const easing = read("--slide-easing") || "cubic-bezier(0.4, 0, 0.2, 1)";
    return { duration, easing, reduced: prefersReducedMotion() };
  }
  function slideEasing(options) {
    const timing = readSlideTiming(options);
    const duration = timing.duration;
    const curve = timing.easing.match(/-?[\d.]+/g);
    const [x1, y1, x2, y2] = curve && curve.length === 4 ? curve.map(Number) : [0.4, 0, 0.2, 1];
    const reduced = timing.reduced;
    let last = nowMs(), elapsed = 0;
    function ease(progress) {
      if (progress <= 0 || progress >= 1) return progress <= 0 ? 0 : 1;
      let lo = 0, hi = 1;
      for (let i = 0; i < 20; i++) {
        const t = (lo + hi) / 2, u = 1 - t;
        if (3 * u * u * t * x1 + 3 * u * t * t * x2 + t * t * t < progress) lo = t; else hi = t;
      }
      const t = (lo + hi) / 2, u = 1 - t;
      return 3 * u * u * t * y1 + 3 * u * t * t * y2 + t * t * t;
    }
    return {
      reduced: reduced,
      duration: duration,
      next: function () {
        const now = nowMs();
        elapsed += Math.min(MAX_FRAME_MS, Math.max(0, now - last));
        last = now;
        const progress = reduced || !(duration > 0) ? 1 : Math.min(1, elapsed / duration);
        return { progress: progress, eased: ease(progress) };
      }
    };
  }
  function runSlide(onProgress, options) {
    const opts = options || {};
    const slide = slideEasing(opts);
    let frame = null;
    let active = true;
    function cancel() {
      if (!active) return;
      active = false;
      if (frame !== null) {
        cancelRaf(frame);
        frame = null;
      }
    }
    function finish() {
      if (!active) return;
      cancel();
      if (opts.onDone) opts.onDone();
    }
    function step() {
      frame = null;
      if (!active) return;
      const state = slide.next();
      if (state.progress >= 1) {
        active = false;
        if (opts.onDone) opts.onDone();
        return;
      }
      if (onProgress) onProgress(state.eased);
      if (active) frame = raf(step);
    }
    if (slide.reduced || !(slide.duration > 0)) {
      active = false;
      if (opts.onDone) opts.onDone();
    } else {
      frame = raf(step);
    }
    return {
      cancel: cancel,
      finish: finish,
      isActive: function () { return active; }
    };
  }
  function parsePx(value) {
    const num = parseFloat(value);
    return Number.isFinite(num) ? num : 0;
  }
  function computedStyleOf(element) {
    return typeof window.getComputedStyle === "function" ? window.getComputedStyle(element) : null;
  }
  function parentRowGap(element) {
    const parent = element.parentElement;
    if (!parent) return { top: 0, bottom: 0 };
    const pcs = computedStyleOf(parent);
    if (!pcs) return { top: 0, bottom: 0 };
    const display = pcs.display || "";
    const isColFlex = (display === "flex" || display === "inline-flex")
      && (pcs.flexDirection === "column" || pcs.flexDirection === "column-reverse");
    const isGrid = display === "grid" || display === "inline-grid";
    if (!isColFlex && !isGrid) return { top: 0, bottom: 0 };
    const gap = parsePx(pcs.rowGap);
    if (!(gap > 0)) return { top: 0, bottom: 0 };
    const siblings = Array.from(parent.children || []).filter(function (child) {
      if (child.hidden) return false;
      const cs = computedStyleOf(child);
      return !cs || cs.display !== "none";
    });
    const index = siblings.indexOf(element);
    if (index < 0 || siblings.length < 2) return { top: 0, bottom: 0 };
    return index > 0 ? { top: -gap, bottom: 0 } : { top: 0, bottom: -gap };
  }
  function snapshotFoldFrame(element) {
    const cs = computedStyleOf(element);
    const height = typeof element.getBoundingClientRect === "function"
      ? element.getBoundingClientRect().height : 0;
    if (!cs) {
      return {
        height: height + "px",
        paddingTop: "0px",
        paddingBottom: "0px",
        marginTop: "0px",
        marginBottom: "0px",
        borderTopWidth: "0px",
        borderBottomWidth: "0px"
      };
    }
    return {
      height: height + "px",
      paddingTop: parsePx(cs.paddingTop) + "px",
      paddingBottom: parsePx(cs.paddingBottom) + "px",
      marginTop: parsePx(cs.marginTop) + "px",
      marginBottom: parsePx(cs.marginBottom) + "px",
      borderTopWidth: parsePx(cs.borderTopWidth) + "px",
      borderBottomWidth: parsePx(cs.borderBottomWidth) + "px"
    };
  }
  function applyFoldStyle(element, closing) {
    const props = ["overflow", "box-sizing", "min-height"];
    const style = element.style;
    const savedStyle = props.map(function (cssName) {
      return [cssName, (style && style.getPropertyValue(cssName)) || ""];
    });
    const savedInert = Boolean(element.inert);
    if (style) {
      style.setProperty("overflow", "clip");
      style.setProperty("box-sizing", "border-box");
      style.setProperty("min-height", "0px");
    }
    if (closing) element.inert = true;
    return function () {
      if (style) {
        savedStyle.forEach(function (entry) {
          if (entry[1]) style.setProperty(entry[0], entry[1]);
          else style.removeProperty(entry[0]);
        });
      }
      element.inert = savedInert;
    };
  }
  function cancelSizeSlide(element, axis) {
    const byAxis = element && sizeMotions.get(element);
    if (!byAxis) return;
    const entry = byAxis.get(axis);
    if (!entry) return;
    byAxis.delete(axis);
    if (entry.anim && typeof entry.anim.cancel === "function") entry.anim.cancel();
    if (entry.cleanup) entry.cleanup();
  }
  function startSizeAnimation(element, axis, keyframes, timing, cleanup, onComplete) {
    const anim = element.animate(keyframes, { duration: timing.duration, easing: timing.easing });
    let byAxis = sizeMotions.get(element);
    if (!byAxis) {
      byAxis = new Map();
      sizeMotions.set(element, byAxis);
    }
    const entry = { anim: anim, cleanup: cleanup };
    byAxis.set(axis, entry);
    function complete() {
      if (byAxis.get(axis) !== entry) return;
      byAxis.delete(axis);
      if (entry.cleanup) entry.cleanup();
      if (onComplete) onComplete();
    }
    if (anim && anim.finished && typeof anim.finished.then === "function") {
      anim.finished.then(complete, function () {});
    } else if (anim) {
      anim.onfinish = complete;
    } else {
      complete();
    }
  }
  function slideSize(element, axis, from, to, options) {
    const opts = options || {};
    cancelSizeSlide(element, axis);
    const timing = readSlideTiming(opts);
    if (!element || timing.reduced || !(timing.duration > 0)
      || !Number.isFinite(from) || !Number.isFinite(to)
      || typeof element.animate !== "function") {
      if (opts.cleanup) opts.cleanup();
      if (opts.onComplete) opts.onComplete();
      return;
    }
    const keyframes = [{}, {}];
    keyframes[0][axis] = from + "px";
    keyframes[1][axis] = to + "px";
    startSizeAnimation(element, axis, keyframes, timing, opts.cleanup, opts.onComplete);
  }
  function slideFold(element, open, onComplete) {
    const closing = !open;
    const prevByAxis = element && sizeMotions.get(element);
    const snapshot = prevByAxis && prevByAxis.get("height") ? snapshotFoldFrame(element) : null;
    cancelSizeSlide(element, "height");
    const timing = readSlideTiming();
    if (!element || timing.reduced || !(timing.duration > 0)
      || typeof element.animate !== "function") {
      if (onComplete) onComplete();
      return;
    }
    const gap = parentRowGap(element);
    const naturalFrame = snapshotFoldFrame(element);
    const zeroFrame = {
      height: "0px",
      paddingTop: "0px",
      paddingBottom: "0px",
      marginTop: gap.top + "px",
      marginBottom: gap.bottom + "px",
      borderTopWidth: "0px",
      borderBottomWidth: "0px"
    };
    const keyframes = [snapshot || (closing ? naturalFrame : zeroFrame), closing ? zeroFrame : naturalFrame];
    const restoreStyle = applyFoldStyle(element, closing);
    startSizeAnimation(element, "height", keyframes, timing, restoreStyle, onComplete);
  }
  function rubberBand(value, limit) {
    return limit + (value - limit) * RUBBER_BAND_RATIO;
  }
  function createDragGesture() {
    let gesture = null;
    let suppressed = null;
    function release(g) {
      if (g && g.captureTarget && typeof g.captureTarget.releasePointerCapture === "function") {
        try { g.captureTarget.releasePointerCapture(g.pointerId); } catch (_) {}
      }
    }
    return {
      current: function () { return gesture; },
      start: function (e, captureTarget) {
        suppressed = null;
        gesture = { pointerId: e.pointerId, dragging: false, captureTarget: null };
        if (captureTarget && e.pointerId !== undefined && typeof captureTarget.setPointerCapture === "function") {
          try { captureTarget.setPointerCapture(e.pointerId); gesture.captureTarget = captureTarget; } catch (_) {}
        }
        return gesture;
      },
      matches: function (e) {
        return gesture !== null && (e.pointerId === undefined || gesture.pointerId === undefined || e.pointerId === gesture.pointerId);
      },
      passThreshold: function (delta) {
        if (gesture && !gesture.dragging && Math.abs(delta) >= DRAG_THRESHOLD_PX) gesture.dragging = true;
        return Boolean(gesture && gesture.dragging);
      },
      end: function (e) {
        const g = gesture;
        gesture = null;
        release(g);
        suppressed = g && g.dragging ? { pointerId: e && e.pointerId } : null;
        return g;
      },
      cancel: function () {
        const g = gesture;
        gesture = null;
        if (g) suppressed = null;
        release(g);
        return g;
      },
      consumeClick: function (e) {
        if (!suppressed) return false;
        const id = suppressed.pointerId;
        suppressed = null;
        return e.detail !== 0 && e.pointerId !== -1 && (e.pointerId === undefined || id === undefined || e.pointerId === id);
      }
    };
  }
  function createDragGhost(source, event) {
    const rect = source.getBoundingClientRect();
    const startX = event.clientX;
    const startY = event.clientY;
    const ghost = source.cloneNode(true);
    const fields = "select, input, textarea";
    const originals = source.querySelectorAll(fields);
    ghost.querySelectorAll(fields).forEach(function (field, index) { field.value = originals[index].value; });
    ghost.querySelectorAll("[id]").forEach(function (node) { node.removeAttribute("id"); });
    ghost.removeAttribute("id");
    ghost.setAttribute("aria-hidden", "true");
    ghost.setAttribute("inert", "");
    ghost.classList.add("drag-ghost");
    ghost.style.left = rect.left + "px";
    ghost.style.top = rect.top + "px";
    ghost.style.width = rect.width + "px";
    ghost.style.height = rect.height + "px";
    document.body.appendChild(ghost);
    return {
      move: function (e) {
        ghost.style.transform = "translate(" + (e.clientX - startX) + "px, " + (e.clientY - startY) + "px)";
      },
      remove: function () { ghost.remove(); }
    };
  }
  function bindDragWindow(handlers) {
    const blur = handlers.blur || function () { handlers.cancel({}); };
    const pairs = [["pointermove", handlers.move], ["pointerup", handlers.up], ["pointercancel", handlers.cancel], ["blur", blur]];
    pairs.forEach(function (pair) { window.addEventListener(pair[0], pair[1]); });
    return function () { pairs.forEach(function (pair) { window.removeEventListener(pair[0], pair[1]); }); };
  }

  common.nowMs = nowMs;
  common.raf = raf;
  common.cancelRaf = cancelRaf;
  common.reducedMotionQuery = reducedMotionQuery;
  common.prefersReducedMotion = prefersReducedMotion;
  common.slideEasing = slideEasing;
  common.runSlide = runSlide;
  common.slideSize = slideSize;
  common.slideFold = slideFold;
  common.cancelSizeSlide = cancelSizeSlide;
  common.rubberBand = rubberBand;
  common.createDragGesture = createDragGesture;
  common.bindDragWindow = bindDragWindow;
  common.createDragGhost = createDragGhost;
})();
