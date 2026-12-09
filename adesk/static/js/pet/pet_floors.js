(function () {
  "use strict";
  const { pet } = window.ADesk;
  const { W } = pet.petSprites;
  const GAP = 8, BOX_ENTRY_W = 11, BOX_FRONT_W = 29;
  const upperEl = document.getElementById("ai-status-bar");
  const lowerEl = document.querySelector(".input-bottom-row");
  const layers = { upper: null, lower: null };
  const gates = { upper: null, lower: null };
  let layout = null;

  function host(floor) {
    return floor === "lower" ? lowerEl : upperEl;
  }

  function rect(floor) {
    return layout ? layout.rects[floor === "lower" ? "lower" : "upper"] : readRect(host(floor));
  }

  function readRect(el) {
    return el ? el.getBoundingClientRect() : { left: 0, top: 0, right: 0, bottom: 0, width: 0, height: 0 };
  }

  function lowerControls() {
    const toggles = lowerEl?.querySelector(".composer-toggles");
    const sendGroup = lowerEl?.querySelector(".composer-send-group");
    return toggles && sendGroup ? [readRect(toggles), readRect(sendGroup)] : null;
  }

  function withLayout(callback) {
    if (layout) return callback();
    layout = {
      rects: { upper: readRect(upperEl), lower: readRect(lowerEl) },
      controls: lowerControls(),
      ranges: new Map()
    };
    try { return callback(); }
    finally { layout = null; }
  }

  function ensureLayers() {
    if (!layers.upper && upperEl) {
      const el = document.createElement("div");
      el.className = "pet-layer";
      el.setAttribute("aria-hidden", "true");
      upperEl.appendChild(el);
      layers.upper = el;
    }
    if (!layers.lower && lowerEl) {
      const el = document.createElement("div");
      el.className = "pet-layer pet-layer-lower";
      el.setAttribute("aria-hidden", "true");
      lowerEl.appendChild(el);
      layers.lower = el;
    }
    return layers;
  }

  function layer(floor) {
    return layers[floor === "lower" ? "lower" : "upper"];
  }

  function measure(floor, edge = 0) {
    if (!layout) return measureRange(floor, edge);
    const key = floor + ":" + edge;
    if (!layout.ranges.has(key)) layout.ranges.set(key, measureRange(floor, edge));
    return layout.ranges.get(key);
  }

  function measureRange(floor, edge) {
    if (floor === "lower") {
      const controls = layout ? layout.controls : lowerControls();
      if (!controls) return { min: 0, max: 0, rightEdge: W, width: 0, capacity: 0, usable: false, boxFits: false };
      const r = rect("lower"), [t, s] = controls;
      const wrapped = t.bottom <= s.top || s.bottom <= t.top;
      const start = Math.max(0, t.right - r.left + GAP) + edge;
      const end = wrapped ? Math.max(start + W, r.width - edge) : Math.max(0, s.left - r.left - GAP - edge);
      const width = wrapped ? 0 : end - start;
      const capacity = width < W ? 0 : Math.floor(width / (W + GAP));
      const max = Math.max(start, end - W - BOX_FRONT_W);
      const min = Math.min(max, start);
      return { min, max, rightEdge: max + W, width, capacity, usable: capacity > 0, boxFits: width >= W + BOX_FRONT_W };
    }
    const r = rect("upper");
    const start = 4 + edge;
    const end = Math.max(edge, r.width - edge);
    const max = Math.max(edge, r.width - W - edge - BOX_FRONT_W);
    const min = Math.min(max, start);
    const width = Math.max(0, end - start);
    const capacity = width < W ? 0 : Math.floor(width / (W + GAP));
    return { min, max, rightEdge: max + W, width, capacity, usable: capacity > 0, boxFits: Boolean(upperEl) && width >= W + BOX_FRONT_W };
  }

  function bounds(floor = "upper", edge = 0) {
    const m = measure(floor, edge);
    return [m.min, m.max];
  }

  function capacity(floor = "upper", edge = 0) {
    return measure(floor, edge).capacity;
  }

  function other(floor) {
    return floor === "upper" ? "lower" : "upper";
  }

  function placeGate(floor, edge = 0) {
    const gate = gates[floor];
    if (!gate) return;
    const { rightEdge } = measure(floor, edge);
    gate.style.left = (rightEdge - BOX_ENTRY_W) + "px";
  }

  function showGate(floor, state = "active", edge = 0) {
    ensureLayers();
    const targetLayer = layer(floor);
    if (!targetLayer) return null;
    let gate = gates[floor];
    if (!gate) {
      gate = document.createElement("span");
      gate.className = "pet-gate";
      gate.setAttribute("aria-hidden", "true");
      gate.innerHTML = '<svg class="pet-box" width="40" height="32" viewBox="0 0 40 32" aria-hidden="true">' +
        '<ellipse cx="22" cy="32.5" rx="21" ry="2" fill="rgba(0,0,0,.13)"/>' +
        '<polygon points="3,3 11,8 11,32 3,28" fill="#514337"/>' +
        '<polygon points="3,3 11,8 11,10 3,5.5" fill="rgba(0,0,0,.25)"/>' +
        '<polygon points="3,3 32,3 40,8 11,8" fill="#C9A985"/>' +
        '<rect x="11" y="8" width="29" height="24" fill="#B99570"/>' +
        '<rect x="11" y="19" width="29" height="1" fill="rgba(0,0,0,.10)"/>' +
        '<line x1="11" y1="8" x2="40" y2="8" stroke="rgba(0,0,0,.12)" stroke-width=".8"/></svg>';
      targetLayer.appendChild(gate);
      gates[floor] = gate;
    }
    gate.classList.toggle("is-opening", state === "open");
    gate.classList.toggle("is-closing", state === "close");
    gate.classList.toggle("is-shaking", state === "shake");
    placeGate(floor, edge);
    return gate;
  }

  function hideGate(floor) {
    if (gates[floor]) {
      gates[floor].remove();
      gates[floor] = null;
    }
  }

  function clearGates() {
    hideGate("upper");
    hideGate("lower");
  }

  function clear() {
    clearGates();
    if (layers.upper) { layers.upper.remove(); layers.upper = null; }
    if (layers.lower) { layers.lower.remove(); layers.lower = null; }
  }

  function setPaused(paused) {
    if (upperEl) upperEl.classList.toggle("pet-paused", paused);
    if (lowerEl) lowerEl.classList.toggle("pet-paused", paused);
  }

  function observeResize(callback) {
    window.addEventListener("resize", callback);
    if (!window.ResizeObserver) return;
    const ro = new window.ResizeObserver(callback);
    if (upperEl) ro.observe(upperEl);
    if (lowerEl) ro.observe(lowerEl);
  }

  pet.petFloors = {
    upperEl,
    lowerEl,
    host,
    rect,
    withLayout,
    ensureLayers,
    layer,
    measure,
    bounds,
    capacity,
    other,
    showGate,
    placeGate,
    hideGate,
    clearGates,
    clear,
    setPaused,
    observeResize
  };
})();
