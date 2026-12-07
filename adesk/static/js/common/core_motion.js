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
  function slideEasing(options) {
    const opts = options || {};
    const style = typeof window.getComputedStyle === "function" && document.documentElement
      ? window.getComputedStyle(document.documentElement) : null;
    const read = name => style && typeof style.getPropertyValue === "function" ? String(style.getPropertyValue(name)).trim() : "";
    const durationText = read("--slide-duration");
    const cssMs = (parseFloat(durationText) || 250) * (/[^m]s$/.test(durationText) ? 1000 : 1);
    const duration = (opts.durationMs || cssMs) * (opts.durationScale || 1);
    const curve = read("--slide-easing").match(/-?[\d.]+/g);
    const [x1, y1, x2, y2] = curve && curve.length === 4 ? curve.map(Number) : [0.4, 0, 0.2, 1];
    const reduced = prefersReducedMotion();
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
  common.rubberBand = rubberBand;
  common.createDragGesture = createDragGesture;
  common.bindDragWindow = bindDragWindow;
})();
