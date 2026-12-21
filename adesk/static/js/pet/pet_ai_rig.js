(function () {
  "use strict";
  const { pet } = window.ADesk;

  const J = Object.freeze({
    neck: [63, 48.3],
    shoulderNear: [54, 54],
    shoulderFar: [70.3, 54],
    elbowNear: [54, 61],
    elbowFar: [70.3, 61],
    hipNear: [57.7, 69],
    hipFar: [66, 69],
    kneeNear: [57.7, 77],
    kneeFar: [66, 77]
  });
  const RIG = Object.freeze({ width: 128, height: 88, ground: 85.3, arm: 14, sitDrop: 7, workY: 72, walkSpeed: 52, blendMs: 250, turnMs: 200 });
  const ONCE = Object.freeze({ enter: 1000, leave: 1600, warpIn: 1000, sitDown: 600, standUp: 600, rework: 1400, print: 2000 });
  const ONCE_REST = 1000;
  const PERIODS = Object.freeze({
    walk: 500, type: 440, sad: 2400, idle: 4000, write: 1600, report: 2400, happy: 1400, think: 2400, coffee: 5000,
    ...Object.fromEntries(Object.entries(ONCE).map(([act, duration]) => [act, duration + ONCE_REST]))
  });
  const MODES = ["open", "focus", "sad", "happy"];
  const PAPER = `<path class="pc-paper" d="M53 67h7.6v12.6H53z"/><path class="pc-paper-line" d="M55 70v8.6M57 70v8.6M59 70v6"/>`;
  const star = (x, y, r, k) => `<g transform="translate(${x} ${y})"><path class="pc-spark ${k}" d="M0 ${-r}Q${r * .22} ${-r * .22} ${r} 0Q${r * .22} ${r * .22} 0 ${r}Q${-r * .22} ${r * .22} ${-r} 0Q${-r * .22} ${-r * .22} 0 ${-r}z"/></g>`;
  const SPARKS = star(36, 22, 4, "pc-k1") + star(92, 14, 3.4, "pc-k2") + star(95, 36, 2.8, "pc-k3");
  const PORTAL = `<ellipse class="pc-portal-rim" cx="62.2" cy="85.3" rx="17" ry="2.4"/><ellipse class="pc-portal-hole" cx="62.2" cy="85.3" rx="13" ry="1.5"/>`;
  const pt = (x, y, r, deg) => `${(x + r * Math.cos(deg * Math.PI / 180)).toFixed(2)} ${(y + r * Math.sin(deg * Math.PI / 180)).toFixed(2)}`;
  const crescent = (x, y, r) => `M${pt(x, y, r, -20)}A${r} ${r} 0 0 1 ${pt(x, y, r, 110)}A${r * 1.3} ${r * 1.3} 0 0 0 ${pt(x, y, r, -20)}z`;
  const bubble = (x, y, r, k) => `<g class="pc-think ${k}"><circle class="pc-think-dot" cx="${x}" cy="${y}" r="${r}"/>` +
    `<path class="pc-think-shade" d="${crescent(x, y, r - .55)}"/></g>`;
  const THINK = bubble(89, 24, 1.4, "pc-t1") + bubble(94.5, 17.5, 2, "pc-t2") + bubble(102, 9, 2.8, "pc-t3");
  const SWEAT = `<g class="pc-sweat"><path class="pc-sweat-drop" d="M86.2 12C86.9 14.2 89 16 89 18.6A2.8 2.8 0 0 1 83.4 18.6C83.4 16 85.5 14.2 86.2 12z"/>` +
    `<path class="pc-sweat-shade" d="${crescent(86.2, 18.6, 2.15)}"/><ellipse class="pc-sweat-shine" cx="85" cy="17.8" rx=".75" ry="1.2"/></g>`;
  const STEAM = (x, h, k) => `<path class="pc-steam ${k}" d="M${x} -5.2q-1.5 ${-h / 4} 0 ${-h / 2}t0 ${-h / 2}"/>`;
  const CUP = `<g class="pc-steams">${STEAM(2.4, 6.8, "pc-s1")}${STEAM(4.2, 8, "pc-s2")}${STEAM(6, 6.8, "pc-s3")}</g>` +
    `<path class="pc-cup-handle-line" d="M1.2-2.4C-1.8-2.6-1.8 1.6 1.2 1.2"/><path class="pc-cup-handle" d="M1.2-2.4C-1.8-2.6-1.8 1.6 1.2 1.2"/>` +
    `<path class="pc-cup-body" d="M.6-3.8h7.2l-.6 5.2q-.3 1.2-1.6 1.2H2.8q-1.3 0-1.6-1.2z"/>` +
    `<path class="pc-cup-shade" d="M5.9-3.2h1.3l-.5 4.4q-.2.9-1.1.9H4.9q1.4-1.3 1-5.3z"/>` +
    `<path class="pc-cup-band" d="M.86-1.7h6.68l-.17 1.5H1.03z"/>` +
    `<ellipse class="pc-cup-coffee" cx="4.2" cy="-3.8" rx="3.6" ry=".95"/>`;
  const SAUCER = `<path class="pc-saucer-plate" d="M64 73.3h12.4q-.5 1.1-2 1.1H66q-1.5 0-2-1.1z"/>` +
    `<g class="pc-cup-rest" transform="translate(66 70.61)">${CUP}</g>`;
  const PRINTER = `<g class="pc-printer-body">` +
    `<path class="pc-pr-feed" d="M9.2 69.2h10.6l.8 4.4H8.4z"/>` +
    `<path class="pc-pr-case" d="M5.4 73.2h18.2q2.4 0 2.4 2.4v7.9q0 1.8-1.8 1.8H4.8Q3 85.3 3 83.5v-7.9q0-2.4 2.4-2.4z"/>` +
    `<path class="pc-pr-shade" d="M22.2 75.4H25v8.2q0 .8-.8.8H4.8q-.8 0-.8-.8v-1.1h18.2z"/>` +
    `<path class="pc-pr-slot" d="M8.4 74.6h12.2"/><path class="pc-pr-tray" d="M7.6 79h13.2v3.2H7.6z"/>` +
    `<circle class="pc-pr-led" cx="23.2" cy="77.2" r="1.2"/></g>` +
    `<g class="pc-pr-burst"><path d="M8.5 70.4l-2.6-3.2M14.5 68.8v-4.2M20.5 70.4l2.6-3.2"/></g>`;
  const FLY = `<defs><clipPath id="pc-slot-$U"><rect x="0" y="0" width="128" height="74.6"/></clipPath></defs>` +
    `<g clip-path="url(#pc-slot-$U)"><g class="pc-fly-paper">${PAPER}</g></g>`;
  const SEATS = ["tea", "work"];
  const BLEND =".pc-body, .pc-rig, .pc-pose, .pc-upper, .pc-head, .pc-arm-near, .pc-arm-far, .pc-fore-near, .pc-fore-far, " +
    ".pc-leg-near, .pc-leg-far, .pc-shin-near, .pc-shin-far, .pc-sway";
  const NO_BLEND_FROM = ["leave", "warpIn"], NO_BLEND_TO = ["enter"];
  const TURN_LIMIT = 150;
  const MID_X = 62.2;
  const CSS = `
:root[data-theme="dark"] .pc { filter: drop-shadow(0 0 1px rgba(255, 255, 255, .45)); }
@media (prefers-color-scheme: dark) { :root:not([data-theme="light"]) .pc { filter: drop-shadow(0 0 1px rgba(255, 255, 255, .45)); } }
.pc .pc-shadow { fill: rgba(0, 0, 0, .14); }
.pc .pc-paper { fill: #fffdf6; stroke: #4a4540; stroke-width: 1.6; stroke-linejoin: round; }
.pc .pc-paper-line { fill: none; stroke: #8fa6bd; stroke-width: 1.1; stroke-linecap: round; }
.pc .pc-spark { fill: #ffd75e; stroke: #b9862a; stroke-width: 1.1; stroke-linejoin: round; }
.pc .pc-portal-rim { fill: #5b5175; opacity: .55; }
.pc .pc-portal-hole { fill: #231f33; }
.pc .pc-think-dot { fill: #fffdf6; stroke: #4a4540; stroke-width: 1.4; }
.pc .pc-think-shade { fill: #ddd6cb; }
.pc .pc-sweat-drop { fill: #d4eefb; stroke: #3d6a8a; stroke-width: 1.5; stroke-linejoin: round; }
.pc .pc-sweat-shade { fill: #9ccbe6; }
.pc .pc-sweat-shine { fill: #fff; }
.pc .pc-cup-body, .pc .pc-saucer-plate { stroke: var(--pc-cup-line, #4a4540); stroke-width: 1.5; stroke-linecap: round; stroke-linejoin: round; }
.pc .pc-cup-coffee { fill: #6b4430; stroke: var(--pc-cup-line, #4a4540); stroke-width: 1.1; stroke-linecap: round; stroke-linejoin: round; }
.pc .pc-cup-body { fill: var(--pc-cup-body, #fffdf9); }
.pc .pc-cup-shade { fill: var(--pc-cup-shade, #e8dfd2); }
.pc .pc-cup-band { fill: var(--pc-cup-band, #d9775a); }
.pc .pc-saucer-plate { fill: var(--pc-cup-saucer, #f7f0e4); }
.pc .pc-cup-handle-line { fill: none; stroke: var(--pc-cup-line, #4a4540); stroke-width: 3.2; stroke-linecap: round; }
.pc .pc-cup-handle { fill: none; stroke: var(--pc-cup-body, #fffdf9); stroke-width: 1.1; stroke-linecap: round; }
.pc .pc-steam { fill: none; stroke: var(--pc-cup-steam, #7d7065); stroke-width: 1.5; stroke-linecap: round; opacity: .95; }
.pc .pc-pr-feed { fill: #fffdf6; stroke: #4a4540; stroke-width: 1.5; stroke-linejoin: round; }
.pc .pc-pr-case { fill: #cfd6df; stroke: #4a4540; stroke-width: 1.7; stroke-linejoin: round; }
.pc .pc-pr-shade { fill: #a5afbd; }
.pc .pc-pr-slot { fill: none; stroke: #4a4540; stroke-width: 1.6; stroke-linecap: round; }
.pc .pc-pr-tray { fill: #fffdf6; }
.pc .pc-pr-led { fill: #4fd672; }
.pc .pc-pr-burst { fill: none; stroke: #e89c2e; stroke-width: 1.6; stroke-linecap: round; opacity: 0; }
`;
  const chars = {};
  const plays = new WeakMap();
  let uid = 0;

  function nest(x, y, cls, body) {
    return `<g transform="translate(${x} ${y})"><g class="${cls}"><g transform="translate(${-x} ${-y})">${body || ""}</g></g></g>`;
  }

  function pivot(joint, cls, body) {
    const [x, y] = J[joint];
    return nest(x, y, cls, body);
  }

  function sway(x, y, body) {
    return nest(x, y, "pc-sway", body);
  }

  function modes(set) {
    return MODES.map(m => {
      let body = (set && (set[m] || (m === "happy" ? set.open : ""))) || "";
      if (m === "open" && set && set.blink) body = `<g class="pc-eyes-open">${body}</g><g class="pc-x-blink">${set.blink}</g>`;
      return `<g class="pc-x-${m}">${body}</g>`;
    }).join("");
  }

  function styleVars(def, alt) {
    const colors = Object.assign({}, def.colors, alt ? def.altColors : null);
    const cup = Object.entries(def.cup || {}).map(([k, v]) => `--pc-cup-${k}:${v}`);
    return Object.entries(colors).map(([k, v]) => `--${k}:${v}`).concat(cup).join(";");
  }

  function strokeCss(prefix) {
    return `.pc .${prefix}-out { stroke: var(--${prefix}-line); stroke-width: 1.7; stroke-linecap: round; stroke-linejoin: round; }
.pc .${prefix}-o { stroke: var(--${prefix}-line); stroke-width: 1.2; stroke-linecap: round; stroke-linejoin: round; }
.pc .${prefix}-brow { fill: none; stroke: var(--${prefix}-line); stroke-width: 1.15; stroke-linecap: round; stroke-linejoin: round; }
.pc .${prefix}-mouth { fill: none; stroke: var(--${prefix}-line); stroke-width: 1.05; stroke-linecap: round; stroke-linejoin: round; }`;
  }

  function typingCss(prefix, { lineA, lineB, glow, accent }) {
    return `.pc .${prefix}-ln-a, .pc .${prefix}-ln-b { fill: none; stroke-width: 1.8; stroke-linecap: round; }
.pc .${prefix}-ln-a { stroke: ${lineA}; } .pc .${prefix}-ln-b { stroke: ${lineB}; }
.pc.act-type .${prefix}-ln-1 { animation: ${prefix}-code .44s steps(2) infinite; }
.pc.act-type .${prefix}-ln-2 { animation: ${prefix}-code .44s steps(2) infinite -.15s; }
.pc.act-type .${prefix}-ln-3 { animation: ${prefix}-code .44s steps(2) infinite -.3s; }
.pc .${prefix}-glow { fill: ${glow}; opacity: .22; animation: ${prefix}-glow .88s steps(4) infinite; }
.pc .${prefix}-tap { fill: none; stroke: ${accent}; stroke-width: 1.4; stroke-linecap: round; opacity: 0; }
.pc:not(.act-type) .${prefix}-tap { display: none; }
.pc.act-type .${prefix}-tap-a { animation: ${prefix}-tap .22s ease-out infinite; }
.pc.act-type .${prefix}-tap-b { animation: ${prefix}-tap .22s ease-out infinite -.11s; }`;
  }

  function laptopSvg(prefix, base, top, screen) {
    return `<path class="${base} ${prefix}-out" d="M59.6 73.4H91.4V74.4H59.6z"/>
        <path class="${top} ${prefix}-out" d="M59.6 73.4L63.6 71.2H94.6L91.4 73.4z"/>
        <path class="${base} ${prefix}-out" d="M81 71.4h13.6l5.6-16.8h-13.6z"/><path class="${screen}" d="M82.87 70h10.8l4.67-14h-10.8z"/>
        <path class="${prefix}-ln-a ${prefix}-ln-1" d="M87.4 59.2h6.8"/><path class="${prefix}-ln-b ${prefix}-ln-2" d="M86.1 63.2h5.2"/>
        <path class="${prefix}-ln-a ${prefix}-ln-3" d="M84.8 67.2h7.0"/>`;
  }

  function typingSvg(prefix) {
    return `<path class="${prefix}-glow" d="M83.17 70L87.83 56L74 58.5L72.6 70z"/>
        <path class="${prefix}-tap ${prefix}-tap-a" d="M68.2 69.4l-1.4-2M70.6 68.8v-2.2"/>
        <path class="${prefix}-tap ${prefix}-tap-b" d="M74.4 68.8v-2.2M76.8 69.4l1.4-2"/>`;
  }

  function typingKeyframes(prefix) {
    return `@keyframes ${prefix}-code { 0%, 100% { opacity: 1; } 50% { opacity: .28; } }
@keyframes ${prefix}-tap { 0% { opacity: .95; transform: translateY(0); } 70% { opacity: 0; transform: translateY(-2.2px); } 100% { opacity: 0; } }
@keyframes ${prefix}-glow { 0%, 100% { opacity: .16; } 50% { opacity: .32; } }`;
  }

  function addStyle(key, text) {
    const style = document.createElement("style");
    style.dataset.char = key;
    style.textContent = text;
    document.head.appendChild(style);
  }

  function register(def) {
    chars[def.id] = def;
    if (def.css) addStyle(def.id, def.css);
  }

  function limb(p, side, upper, lower, jointA, jointB, clsA, clsB, hold) {
    const S = side === "near" ? "Near" : "Far";
    return pivot(jointA + S, `${clsA}-${side}`, (p[upper + S] || "") + pivot(jointB + S, `${clsB}-${side}`, (hold || "") + p[lower + S]));
  }

  function build(id, act, alt) {
    const def = chars[id];
    if (!def) return null;
    const p = def.parts || {};
    const u = String(++uid);
    const hold = `<g class="pc-hold-paper">${PAPER}</g><g class="pc-hold-pen">${p.writePen || ""}</g><g class="pc-hold-idle">${p.idleProp || ""}</g>` +
      `<g class="pc-hold-cup"><g transform="translate(54 68)"><g class="pc-cup-comp">${CUP}</g></g></g>`;
    const arm = side => limb(p, side, "armUpper", "armLower", "shoulder", "elbow", "pc-arm", "pc-fore", side === "near" ? hold : "");
    const leg = side => limb(p, side, "legUpper", "legLower", "hip", "knee", "pc-leg", "pc-shin");
    const head = (p.hairBack || "") + (p.face || "") + modes(p.expr) + (p.hairFront || "") + modes(p.exprTop) +
      `<g class="pc-fx-sweat">${SWEAT}</g>`;
    const markup =
      `<svg class="pc act-${act}${act === "coffee" ? " pc-tea" : ""}" viewBox="0 0 ${RIG.width} ${RIG.height}" xmlns="http://www.w3.org/2000/svg" aria-hidden="true" data-char="${id}" style="${styleVars(def, alt)}">` +
      `<g class="pc-root">` +
      `<g class="pc-portal">${PORTAL}</g>` +
      `<g class="pc-body">` +
      `<ellipse class="pc-shadow" cx="62.2" cy="85.8" rx="15" ry="1.8"/>` +
      `<g class="pc-prop-back">${p.propBack || ""}</g>` +
      `<g class="pc-pose"><g class="pc-rig">` +
        `<g class="pc-upper">${arm("far")}</g>` +
        `<g class="pc-legs-stand">${leg("far")}${leg("near")}</g>` +
        `<g class="pc-upper"><g class="pc-torso">${p.torso || ""}</g>` +
        pivot("neck", "pc-head", head) +
        `<g class="pc-hold-pad">${p.writePad || ""}</g></g>` +
      `</g></g>` +
      `<g class="pc-prop-front">${p.propFront || ""}</g>` +
      `<g class="pc-laptop">${p.laptop || ""}</g>` +
      `<g class="pc-tea-prop">${p.teaProp || ""}</g>` +
      `<g class="pc-saucer">${SAUCER}</g>` +
      `<g class="pc-fx-printer">${PRINTER}</g>` +
      `<g class="pc-fly">${FLY}</g>` +
      `<g class="pc-pose"><g class="pc-rig"><g class="pc-upper">${arm("near")}</g></g></g>` +
      `<g class="pc-fx-type">${p.fxType || ""}</g>` +
      `<g class="pc-fx-sad">${p.fxSad || ""}</g>` +
      `<g class="pc-fx-happy">${p.fxHappy || SPARKS}</g>` +
      `<g class="pc-fx-think">${THINK}</g>` +
      `</g></g></svg>`;
    const tpl = document.createElement("template");
    tpl.innerHTML = markup.replace(/\$U/g, u);
    return tpl.content.firstElementChild;
  }

  function actOf(svg) {
    const c = [...svg.classList].find(k => k.startsWith("act-"));
    return c ? c.slice(4) : "";
  }

  function matrixOf(el) {
    const cs = getComputedStyle(el);
    const m = new DOMMatrix(cs.transform === "none" ? undefined : cs.transform);
    const [ox, oy] = cs.transformOrigin.split(" ").map(parseFloat);
    return new DOMMatrix().translate(ox, oy).multiply(m).translate(-ox, -oy);
  }

  const angleOf = m => Math.atan2(m.b, m.a) * 180 / Math.PI;

  function shownGroups(svg) {
    const styles = new Map();
    const style = node => {
      if (!styles.has(node)) styles.set(node, getComputedStyle(node));
      return styles.get(node);
    };
    return [...svg.querySelectorAll(BLEND)].filter(el => {
      if (style(el).visibility === "hidden") return false;
      for (let e = el; e && !(e instanceof SVGSVGElement); e = e.parentElement) {
        if (style(e).display === "none") return false;
      }
      return true;
    });
  }

  function trs(m) {
    const sx = Math.hypot(m.a, m.b);
    const sy = sx ? (m.a * m.d - m.b * m.c) / sx : Math.hypot(m.c, m.d);
    return `translate(${m.e}px, ${m.f}px) rotate(${angleOf(m)}deg) scale(${sx}, ${sy})`;
  }

  function play(svg, act) {
    const from = actOf(svg);
    if (from === act) return Promise.resolve();
    const st = plays.get(svg) || { blends: [], settle: null };
    plays.set(svg, st);
    if (st.settle) st.settle();
    const blend = !NO_BLEND_FROM.includes(from) && !NO_BLEND_TO.includes(act);
    const groups = blend ? shownGroups(svg) : [];
    const start = groups.map(matrixOf);
    const old = new Set(svg.getAnimations({ subtree: true }));
    for (const a of st.blends) a.cancel();
    if (from) svg.classList.remove(`act-${from}`);
    svg.classList.add(`act-${act}`);
    const live = svg.getAnimations({ subtree: true }).filter(a => a instanceof CSSAnimation);
    const fresh = live.filter(a => !old.has(a));
    const targets = new Set(groups);
    const moving = live.filter(a => targets.has(a.effect.target) && a.playState !== "finished");
    const paused = moving.map(a => a.playState === "paused");
    for (const a of moving) { a.pause(); a.currentTime += RIG.blendMs; }
    const end = groups.map(matrixOf);
    moving.forEach((a, i) => { a.currentTime -= RIG.blendMs; if (!paused[i]) a.play(); });
    st.blends = groups.map((el, i) => {
      const far = Math.abs(angleOf(start[i]) - angleOf(end[i])) > TURN_LIMIT;
      const frame = m => ({ transform: far ? trs(m) : m.toString(), transformOrigin: "0px 0px" });
      return el.animate([frame(start[i]), frame(end[i])], { duration: RIG.blendMs, easing: "ease-in-out", id: "pc-blend" });
    });
    const ends = ONCE[act] ? fresh.filter(a => Number.isFinite(a.effect.getComputedTiming().endTime)) : st.blends;
    return new Promise(resolve => {
      let done = false;
      const settle = () => {
        if (done) return;
        done = true;
        if (st.settle === settle) st.settle = null;
        resolve();
      };
      st.settle = settle;
      Promise.all(ends.map(a => a.finished)).then(settle, settle);
    });
  }

  function face(svg, dir) {
    const flip = dir < 0;
    if (flip === (svg.style.transform === "scaleX(-1)")) return Promise.resolve();
    svg.style.transformOrigin = `${MID_X / RIG.width * 100}% 50%`;
    svg.style.transform = flip ? "scaleX(-1)" : "";
    const root = svg.querySelector(".pc-root");
    for (const a of root.getAnimations()) if (a.id === "pc-turn") a.cancel();
    const axis = `${MID_X}px 0px`;
    const turn = root.animate([{ transform: "scaleX(-1)", transformOrigin: axis }, { transform: "scaleX(1)", transformOrigin: axis }],
      { duration: RIG.turnMs, easing: "ease-in-out", id: "pc-turn" });
    return turn.finished.then(() => {}, () => {});
  }

  function seat(svg, kind) {
    if (SEATS.includes(kind)) svg.classList.toggle("pc-tea", kind === "tea");
  }

  addStyle("pc", CSS);
  pet.aiRig = { RIG, PERIODS, ONCE, chars, register, build, sway, strokeCss, typingCss, laptopSvg, typingSvg, typingKeyframes, play, face, seat };
})();
