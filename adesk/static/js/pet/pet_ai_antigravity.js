(function () {
  "use strict";
  const { pet } = window.ADesk;
  const { aiRig } = pet;
  const n = v => Math.round(v * 100) / 100;
  const star = (x, y, r, k) => `<path class="ag-star ${k}" d="M${x} ${n(y - r)}Q${n(x + r * .22)} ${n(y - r * .22)} ${n(x + r)} ${y}` +
    `Q${n(x + r * .22)} ${n(y + r * .22)} ${x} ${n(y + r)}Q${n(x - r * .22)} ${n(y + r * .22)} ${n(x - r)} ${y}Q${n(x - r * .22)} ${n(y - r * .22)} ${x} ${n(y - r)}z"/>`;

  const armUpper = (x, cloth, shade, isNear) =>
    `<path class="${cloth} ag-out" d="M${n(x - 3.0)} 52.2a3.0 2.8 0 0 1 6.0 0c.3 3.0.2 6.2-.1 8.8a2.9 2.6 0 0 1-5.8 0c-.3-2.6-.4-5.8-.1-8.8z"/>` +
    (isNear
      ? `<path class="${shade}" d="M${n(x + .5)} 51.4c1.3.2 2.2 1.0 2.4 2.2.2 2.4.1 5.0-.1 7.2a2.5 2.2 0 0 1-2.1 1.8c.5-2.6.5-7.4-.2-11.2z"/>`
      : "");

  const armLower = (x, cloth, shade, stripe, skin, skinShade, isNear) =>
    `<path class="${cloth}" d="M${n(x - 2.9)} 61h5.8l-.4 4.2a2.5 1.8 0 0 1-5.0 0z"/>` +
    `<circle class="${cloth}" cx="${x}" cy="61" r="2.9"/>` +
    (isNear ? `<path class="${shade}" d="M${n(x + .7)} 61h2.2l-.4 4.2a2.5 1.8 0 0 1-2.2 1.6c.5-1.6.6-3.8.4-5.8z"/>` : "") +
    `<path class="${stripe}" d="M${n(x - 2.5)} 63.6h5.0l-.1 1.4h-4.8z"/>` +
    `<path class="ag-o" fill="none" d="M${n(x - 2.5)} 63.6h5.0"/>` +
    `<path class="ag-out" fill="none" d="M${n(x - 2.9)} 61l.4 4.2a2.5 1.8 0 0 0 5.0 0l.4-4.2"/>` +
    `<path class="${skin} ag-o" d="M${n(x - 2.2)} 66.2c0-.9 1.0-1.3 2.2-1.3s2.2.4 2.3 1.4l.7 1.1c.5.7.1 1.5-.6 1.5l-.5-.1c-.1 1.3-1.1 2.0-2.2 2.0c-1.4 0-2.3-1.0-2.2-2.4z"/>` +
    (isNear ? `<path class="${skinShade}" d="M${n(x + .2)} 67.8c1.0.1 1.7-.4 2.0-1.2l.4.8c.2.5 0 1.0-.4 1.0l-.4-.1c-.1 1.2-1.0 1.9-2.0 1.9c-.5 0-1.0-.1-1.3-.4c.9 0 1.6-.8 1.7-2.0z"/>` : "");

  const legUpper = (x, skin, shade, isNear) =>
    `<path class="${skin} ag-out" d="M${n(x - 2.2)} 69.2V77a2.2 2.2 0 0 0 4.4 0v-7.8z"/>` +
    (isNear ? `<path class="${shade}" d="M${n(x + .5)} 70.0V77a1.9 1.8 0 0 1-1.1 1.7c.2-.6.3-1.2.3-1.8v-6.9z"/>` : "");

  const legLower = (x, skin, boot, cuff, sole, stripe, isNear) =>
    `<path class="${skin}" d="M${n(x - 2.2)} 77h4.4v2.4h-4.4z"/>` +
    `<circle class="${skin}" cx="${x}" cy="77" r="2.2"/>` +
    `<path class="ag-out" fill="none" d="M${n(x - 2.2)} 77v2.4M${n(x + 2.2)} 77v2.4"/>` +
    `<path class="${cuff} ag-o" d="M${n(x - 2.7)} 79.1h5.4v2.1h-5.4z"/>` +
    `<path class="${boot} ag-out" d="M${n(x - 2.6)} 80.8h4.5l1.1.7c.9.5 1.2 1.3 1.2 2.5v1.3H${n(x - 2.6)}z"/>` +
    `<path class="${sole}" d="M${n(x - 2.5)} 84.0h6.6v1.2h-6.6z"/>` +
    `<path class="ag-o" fill="none" d="M${n(x - 2.5)} 84.0h6.6"/>` +
    `<path class="${stripe}" d="M${n(x - 2.4)} 82.8h6.2v.9h-6.2z"/>` +
    (isNear ? `<rect class="ag-gold" x="${n(x + .2)}" y="81.0" width="1.8" height="1.5" rx=".3"/>` : "");

  function eyeSet(opts) {
    const { ly, ry, h, lid, brow, mouth, pupilDy = 0.15, sad = false, happy = false } = opts;
    const iris = (cx, cy, rx, iry) => {
      if (happy) {
        return `<path class="ag-sclera" d="M${n(cx - rx - .5)} ${n(cy + iry * .65)}a${n(rx + .5)} ${n(iry + .55)} 0 0 1 ${n((rx + .5) * 2)} 0q${n(-(rx + .5))} -2.4 ${n(-(rx + .5) * 2)} 0z"/>` +
          `<path fill="url(#ag-eye-g-$U)" d="M${n(cx - rx)} ${n(cy + iry * .55)}a${rx} ${iry} 0 0 1 ${n(rx * 2)} 0q${-rx} -2.1 ${n(-rx * 2)} 0z"/>` +
          `<ellipse class="ag-ink" cx="${cx}" cy="${n(cy + pupilDy)}" rx="${n(rx * .44)}" ry="${n(iry * .44)}"/>` +
          `<ellipse class="ag-hl" cx="${n(cx - rx * .38)}" cy="${n(cy - iry * .30)}" rx="1.7" ry="1.5" transform="rotate(-15 ${n(cx - rx * .38)} ${n(cy - iry * .30)})"/>`;
      }
      if (sad) {
        return `<ellipse class="ag-sclera" cx="${cx}" cy="${cy}" rx="${n(rx + .5)}" ry="${n(iry + .3)}"/>` +
          `<ellipse fill="url(#ag-eye-g-$U)" cx="${cx}" cy="${n(cy + .2)}" rx="${rx}" ry="${iry}"/>` +
          `<ellipse class="ag-ink" cx="${cx}" cy="${n(cy + .4)}" rx="${n(rx * .45)}" ry="${n(iry * .48)}"/>` +
          `<ellipse class="ag-hl" cx="${n(cx - rx * .34)}" cy="${n(cy + iry * .30)}" rx="1.6" ry="1.35" transform="rotate(-10 ${n(cx - rx * .34)} ${n(cy + iry * .30)})"/>`;
      }
      return `<ellipse class="ag-sclera" cx="${cx}" cy="${cy}" rx="${n(rx + .55)}" ry="${n(iry + .35)}"/>` +
        `<ellipse fill="url(#ag-eye-g-$U)" cx="${cx}" cy="${cy}" rx="${rx}" ry="${iry}"/>` +
        `<ellipse class="ag-ink" cx="${cx}" cy="${n(cy + pupilDy)}" rx="${n(rx * .45)}" ry="${n(iry * .48)}"/>` +
        `<ellipse class="ag-hl" cx="${n(cx - rx * .38)}" cy="${n(cy - iry * .32)}" rx="1.75" ry="1.55" transform="rotate(-15 ${n(cx - rx * .38)} ${n(cy - iry * .32)})"/>`;
    };
    return iris(57.8, ly, 3.6, h) + iris(72.4, ry, 3.3, h) +
      `<path class="ag-lash" d="${lid}"/>` +
      (brow ? `<path class="ag-brow" d="${brow}"/>` : "") +
      mouth;
  }

  const css = `
.pc .ag-out { stroke: var(--ag-line); stroke-width: 1.7; stroke-linecap: round; stroke-linejoin: round; }
.pc .ag-o { stroke: var(--ag-line); stroke-width: 1.2; stroke-linecap: round; stroke-linejoin: round; }
.pc .ag-brow { fill: none; stroke: var(--ag-line); stroke-width: 1.15; stroke-linecap: round; stroke-linejoin: round; }
.pc .ag-mouth { fill: none; stroke: var(--ag-line); stroke-width: 1.05; stroke-linecap: round; stroke-linejoin: round; }
.pc .ag-lash { fill: var(--ag-line); }
.pc .ag-hair { fill: var(--ag-hair); }
.pc .ag-hair-dark { fill: var(--ag-hair-dark); }
.pc .ag-hair-hi { fill: var(--ag-hair-hi); }
.pc .ag-skin { fill: var(--ag-skin); }
.pc .ag-skin-shade { fill: var(--ag-skin-shade); }
.pc .ag-blush { fill: var(--ag-blush); opacity: .48; }
.pc .ag-outfit { fill: var(--ag-outfit); }
.pc .ag-outfit-shade { fill: var(--ag-outfit-shade); }
.pc .ag-sub { fill: var(--ag-sub); }
.pc .ag-sub-light { fill: var(--ag-sub-light); }
.pc .ag-hat { fill: var(--ag-hat); }
.pc .ag-hat-dark { fill: var(--ag-hat-dark); }
.pc .ag-accent { fill: var(--ag-accent); }
.pc .ag-accent-dark { fill: var(--ag-accent-dark); }
.pc .ag-gold { fill: var(--ag-gold); }
.pc .ag-gold-dark { fill: var(--ag-gold-dark); }
.pc .ag-ink { fill: var(--ag-line); }
.pc .ag-sclera { fill: #ffffff; }
.pc .ag-hl { fill: #ffffff; }
.pc .ag-mouth-fill { fill: #f08a96; }
.pc .ag-shine { fill: none; stroke: #dce7ff; stroke-width: 1.3; stroke-linecap: round; opacity: .58; }
.pc .ag-laptop { fill: var(--ag-laptop); }
.pc .ag-laptop-dark { fill: var(--ag-laptop-dark); }
.pc .ag-screen { fill: var(--ag-screen); }
.pc .ag-ln-a, .pc .ag-ln-b { fill: none; stroke-width: 1.8; stroke-linecap: round; }
.pc .ag-ln-a { stroke: var(--ag-screen-glow); } .pc .ag-ln-b { stroke: var(--ag-gold); }
.pc.act-type .ag-ln-1 { animation: ag-code .44s steps(2) infinite; }
.pc.act-type .ag-ln-2 { animation: ag-code .44s steps(2) infinite -.15s; }
.pc.act-type .ag-ln-3 { animation: ag-code .44s steps(2) infinite -.3s; }
.pc .ag-glow { fill: var(--ag-screen-glow); opacity: .22; animation: ag-glow .88s steps(4) infinite; }
.pc .ag-tap { fill: none; stroke: var(--ag-accent-dark); stroke-width: 1.4; stroke-linecap: round; opacity: 0; }
.pc:not(.act-type) .ag-tap { display: none; }
.pc.act-type .ag-tap-a { animation: ag-tap .22s ease-out infinite; }
.pc.act-type .ag-tap-b { animation: ag-tap .22s ease-out infinite -.11s; }
.pc .ag-moon { fill: #fff0b8; } .pc .ag-moon-d { fill: #f3cf68; }
.pc .ag-beam { fill: var(--ag-accent-dark); opacity: .34; } .pc .ag-ray { opacity: .16; }
.pc .ag-glass { fill: #c2f2ec; fill-opacity: .92; } .pc .ag-rim { fill: none; stroke: var(--ag-accent-dark); stroke-width: 1.25; stroke-linecap: round; }
:root[data-theme="dark"] .pc .ag-beam { fill: var(--ag-screen-glow); opacity: .32; }
:root[data-theme="dark"] .pc .ag-ray { opacity: .14; }
:root[data-theme="dark"] .pc .ag-glass { fill: #d4fbf5; fill-opacity: .86; }
:root[data-theme="dark"] .pc .ag-rim, :root[data-theme="dark"] .pc .ag-tap { stroke: var(--ag-accent); }
@media (prefers-color-scheme: dark) {
  :root:not([data-theme="light"]) .pc .ag-beam { fill: var(--ag-screen-glow); opacity: .32; }
  :root:not([data-theme="light"]) .pc .ag-ray { opacity: .14; }
  :root:not([data-theme="light"]) .pc .ag-glass { fill: #d4fbf5; fill-opacity: .86; }
  :root:not([data-theme="light"]) .pc .ag-rim, :root:not([data-theme="light"]) .pc .ag-tap { stroke: var(--ag-accent); }
}
.pc .ag-star { fill: var(--ag-gold); stroke: var(--ag-gold-dark); stroke-width: .9; stroke-linejoin: round; }
.pc .ag-k1, .pc .ag-k2 { transform-box: fill-box; transform-origin: center; animation: ag-twinkle 1.4s ease-in-out infinite; }
.pc .ag-k2 { animation-delay: -.7s; }
.pc .ag-planet { fill: var(--ag-hat); } .pc .ag-planet-d { fill: var(--ag-hat-dark); }
.pc .ag-ring, .pc .ag-ring-b { fill: none; stroke: var(--ag-gold); stroke-width: 1.1; stroke-linecap: round; } .pc .ag-ring-b { opacity: .55; }
.pc .ag-orb { animation: ag-orb 2.4s ease-in-out infinite; }
.pc .ag-gloom { fill: var(--ag-gloom); }
.pc .ag-compass-needle { transform-origin: 0px 0px; animation: ag-needle 2s ease-in-out infinite; }
.pc[data-char="antigravity"].act-idle .pc-arm-near { animation: ag-idle-arm 2s ease-in-out infinite; }
.pc[data-char="antigravity"].act-idle .pc-fore-near { animation: ag-idle-fore 2s ease-in-out infinite; }
.pc[data-char="antigravity"].act-idle .pc-arm-far { transform: rotate(5deg); }
.pc[data-char="antigravity"].act-idle .pc-fore-far { transform: rotate(-10deg); }
.pc[data-char="antigravity"].act-idle .pc-head { animation: ag-idle-head 4s ease-in-out infinite; }
.pc.act-type .ag-laptop-float { animation: ag-laptop-hover 2.2s ease-in-out infinite; }
.pc.act-sad .ag-gloom-cloud { animation: ag-cloud-bob 2.4s ease-in-out infinite; }
.pc.act-sad .ag-gloom-rain { animation: ag-rain-fall 1.2s linear infinite; }
.pc.act-sad .ag-gloom-sigh { transform-origin: 85px 46px; animation: ag-sigh-rise 2.4s ease-out infinite -.9s; }
@keyframes ag-idle-arm { 0%, 100% { transform: rotate(-36deg); } 50% { transform: rotate(-34deg); } }
@keyframes ag-idle-fore { 0%, 100% { transform: rotate(-54deg); } 50% { transform: rotate(-56deg); } }
@keyframes ag-idle-head { 0%, 54%, 86%, 100% { transform: translate(.6px, .8px) rotate(16deg); } 62%, 76% { transform: translate(0px, -.3px) rotate(-2deg); } }
@keyframes ag-needle { 0%, 100% { transform: rotate(-18deg); } 50% { transform: rotate(16deg); } }
@keyframes ag-laptop-hover { 0%, 100% { transform: translateY(0); } 50% { transform: translateY(-1.2px); } }
@keyframes ag-code { 0%, 100% { opacity: 1; } 50% { opacity: .28; } }
@keyframes ag-tap { 0% { opacity: .95; transform: translateY(0); } 70% { opacity: 0; transform: translateY(-2.2px); } 100% { opacity: 0; } }
@keyframes ag-glow { 0%, 100% { opacity: .16; } 50% { opacity: .32; } }
@keyframes ag-twinkle { 0%, 100% { transform: scale(.35); opacity: .3; } 50% { transform: scale(1); opacity: 1; } }
@keyframes ag-orb { 0%, 100% { transform: translateY(0); } 50% { transform: translateY(-1.2px); } }
@keyframes ag-cloud-bob { 0%, 100% { transform: translateY(0); } 50% { transform: translateY(2.0px); } }
@keyframes ag-rain-fall { 0% { transform: translateY(-2px); opacity: .2; } 40% { opacity: .85; } 100% { transform: translateY(4px); opacity: .1; } }
@keyframes ag-sigh-rise { 0% { transform: translate(0, 2px) scale(.75); opacity: 0; } 35% { opacity: .9; } 100% { transform: translate(5px, -5px) scale(1.08); opacity: 0; } }
`;

  aiRig.register({
    id: "antigravity",
    colors: {
      "ag-hair": "#445594",
      "ag-hair-dark": "#2c3869",
      "ag-hair-hi": "#7c91de",
      "ag-skin": "#ffe6d5",
      "ag-skin-shade": "#f2c5aa",
      "ag-blush": "#ff9cb3",
      "ag-outfit": "#f4f7fc",
      "ag-outfit-shade": "#d5e0f0",
      "ag-sub": "#2f3a59",
      "ag-sub-light": "#475680",
      "ag-hat": "#384780",
      "ag-hat-dark": "#242f59",
      "ag-accent": "#2ee6c5",
      "ag-accent-dark": "#15a892",
      "ag-gold": "#ffc247",
      "ag-gold-dark": "#d4941f",
      "ag-eye-top": "#1a5899",
      "ag-eye-mid": "#28a9e8",
      "ag-eye-bot": "#8df5ff",
      "ag-line": "#232740",
      "ag-laptop": "#47557a",
      "ag-laptop-dark": "#2b344d",
      "ag-screen": "#1b283d",
      "ag-screen-glow": "#42f5d7",
      "ag-gloom": "#7b8db0",
      "ag-gloom-dark": "#4f5f80"
    },
    altColors: {
      "ag-hair": "#b8534a",
      "ag-hair-dark": "#7d322d",
      "ag-hair-hi": "#e88e84",
      "ag-skin": "#ffe8d8",
      "ag-skin-shade": "#f0c2a8",
      "ag-blush": "#ff8ea1",
      "ag-outfit": "#f6f1fc",
      "ag-outfit-shade": "#dfd3f2",
      "ag-sub": "#423354",
      "ag-sub-light": "#5f4b78",
      "ag-hat": "#633d6e",
      "ag-hat-dark": "#43264d",
      "ag-accent": "#ffb347",
      "ag-accent-dark": "#d97c1e",
      "ag-gold": "#7ce8c3",
      "ag-gold-dark": "#49b592",
      "ag-eye-top": "#1d6b56",
      "ag-eye-mid": "#2ec492",
      "ag-eye-bot": "#a6ffe0",
      "ag-line": "#2e2036",
      "ag-laptop": "#5e4f73",
      "ag-laptop-dark": "#3b2f4d",
      "ag-screen": "#281e38",
      "ag-screen-glow": "#ffcf6e",
      "ag-gloom": "#8c7a9e",
      "ag-gloom-dark": "#5e4f70"
    },
    cup: { line: "var(--ag-line)", body: "var(--ag-hat)", shade: "var(--ag-hat-dark)", band: "var(--ag-gold)", saucer: "#dffbf6", steam: "#7fdccc" },
    css,
    parts: {
      hairBack: `<defs>
          <linearGradient id="ag-hair-g-$U" x1="0" y1="0" x2=".25" y2="1">
            <stop offset="0%" style="stop-color:var(--ag-hair-hi)"/>
            <stop offset="46%" style="stop-color:var(--ag-hair)"/>
            <stop offset="100%" style="stop-color:var(--ag-hair-dark)"/>
          </linearGradient>
          <linearGradient id="ag-eye-g-$U" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" style="stop-color:var(--ag-eye-top)"/>
            <stop offset="48%" style="stop-color:var(--ag-eye-mid)"/>
            <stop offset="100%" style="stop-color:var(--ag-eye-bot)"/>
          </linearGradient>
        </defs>
        <!-- 왼쪽 뒤로 자연스럽게 내려오는 다발 포니테일 + 민트 묶음 리본 -->
        ${aiRig.sway(46.2, 34.0, `
          <path fill="url(#ag-hair-g-$U)" class="ag-out" d="M47.0 32.8c-4.2 1.8-6.8 6.2-7.2 11.8c-.2 2.4.2 4.4 1.2 5.9c1.4-.6 2.4-1.5 3.0-2.7c.2 1.2.8 2.1 1.8 2.7c1.6-1.4 2.4-3.7 2.4-6.2c.4-3.7 1.2-7.3-1.2-11.5z"/>
          <path class="ag-hair-dark" d="M45.2 35.6c-2.2 2.5-3.4 6.4-2.8 11.0c.8-1.4 1.6-3.1 2.2-5.2c.6-2.1 1.0-4.2.6-5.8z"/>
          <path d="M44.2 36.2q-2.8 4.3-2.2 10.2" fill="none" stroke="var(--ag-accent)" stroke-width="1.15" stroke-linecap="round"/>
          <path class="ag-accent ag-o" d="M44.8 32.2q1.8-1.0 3.2.4q-.4 1.8-2.0 2.4q-1.8-.4-1.2-2.8z"/>
          <circle class="ag-gold" cx="46.2" cy="33.4" r=".9"/>
        `)}
        <!-- 뒤통수 뒷머리: 아래 끝이 층진 단정한 윤곽 -->
        <path class="ag-hair-dark ag-out" d="M45.6 31.8c-1.4-11.6 6.4-19.2 18.2-19.4c12.0-.2 19.2 6.8 18.6 18.6c-.2 4.6-1.4 9.6-4.2 13.4c-1.8 2.4-4.8 3.6-8.4 3.8c-4.2.2-9.6.4-13.6.2c-3.8-.2-7.0-1.6-8.6-4.4c-1.8-3.4-2.2-7.6-2.0-12.2z"/>`,

      face: `<path class="ag-skin ag-out" d="M60.6 46.2h5.2v3.4h-5.2z"/>
        <path class="ag-skin-shade" d="M60.8 46.2h5.0v2.0q-2.5 1.1-5.0 0z"/>
        <path class="ag-skin ag-out" d="M48.0 27.6c1.2-8.6 9.4-12.2 17.4-11.8c9.2.4 14.8 6.2 15.2 14.2c.4 7.6-2.0 13.6-8.0 16.2c-4.6 2.0-11.4 2.0-16.0-.2c-5.0-2.4-8.2-6.6-8.6-11.8c-2.2-.2-3.2-1.8-3.1-3.8c.1-1.9 1.4-2.9 3.1-2.8z"/>
        <path class="ag-skin-shade" d="M49.4 25.2q5.0-2.4 10.6-.8q5.8-2.0 11.6-.2q4.6-1.0 8.4 1.6l-.2 2.0q-4.6-2.0-9.2-.6q-5.4-1.8-10.6.4q-5.2-1.8-10.6.6z"/>
        <path class="ag-skin-shade" d="M56.4 45.2q7.4 2.2 15.6-.4q5.4-2.2 7.2-8.0c.6 4.4-1.6 8.0-6.8 10.0c-4.6 1.8-11.2 1.8-16.0-1.6z"/>
        <ellipse class="ag-blush" cx="54.8" cy="40.0" rx="3.1" ry="1.45"/>
        <ellipse class="ag-blush" cx="76.0" cy="39.8" rx="2.6" ry="1.35"/>`,

      expr: {
        open: eyeSet({
          ly: 34.8, ry: 34.8, h: 4.3,
          lid: "M52.6 33.6c1.0-3.2 3.5-4.6 6.4-4.2c1.6.2 2.7 1.1 3.3 2.2c-1.1-.6-2.4-.9-3.9-.9c-2.2 0-3.9 1.1-4.9 3.1c-.4.4-.8.3-.9-.2z" +
            "M68.2 31.6c.7-1.1 1.8-2.0 3.3-2.2c2.8-.4 5.1 1.0 6.0 4.2c-.1.5-.6.6-.9.2c-1.0-1.9-2.6-3.0-4.6-3.0c-1.4 0-2.6.3-3.8.8z",
          brow: "M54.2 28.4q3.6-1.5 7.2.2M68.8 28.6q3.4-1.6 6.8-.2",
          mouth: `<path class="ag-mouth ag-mouth-fill" d="M63.4 41.4q2.2 2.2 4.4 0q-2.2.4-4.4 0z"/>`
        }),
        blink: `<path class="ag-lash" d="M53.4 35.0q4.4 2.4 8.4 0q-4.0 1.0-8.4 0zM68.4 35.0q4.0 2.3 7.8 0q-3.8 1.0-7.8 0z"/>
          <path class="ag-brow" d="M54.2 28.6q3.6-1.4 7.2.2M68.8 28.8q3.4-1.5 6.8-.2"/>
          <path class="ag-mouth ag-mouth-fill" d="M63.4 41.4q2.2 2.2 4.4 0q-2.2.4-4.4 0z"/>`,
        focus: eyeSet({
          ly: 35.4, ry: 35.4, h: 3.55, pupilDy: 0.3,
          lid: "M52.8 34.0c1.3-1.8 3.6-2.4 6.2-2.0c1.4.2 2.5.7 3.2 1.6c-1.1-.3-2.4-.5-3.8-.5c-2.0 0-3.7.6-4.9 1.6z" +
            "M68.3 33.6c.7-.9 1.9-1.4 3.3-1.6c2.5-.4 4.6.3 5.7 2.0l-.7.7c-1.1-.9-2.6-1.5-4.5-1.5c-1.3 0-2.5.1-3.8.4z",
          brow: "M54.4 30.2q3.5-.3 7.2.8M68.6 31.0q3.5-1.0 7.0-.8",
          mouth: `<path class="ag-mouth" d="M64.2 42.2q1.4-.4 2.8 0"/>`
        }),
        sad: eyeSet({
          ly: 35.5, ry: 35.5, h: 3.6, sad: true,
          lid: "M53.0 35.0c1.2-2.0 3.5-2.8 6.2-2.5c1.3.2 2.3.7 3.0 1.4c-1.0-.2-2.2-.3-3.5-.2c-2.0.1-3.6.9-4.8 2.2z" +
            "M68.3 33.9c.7-.7 1.8-1.2 3.1-1.4c2.6-.3 4.8.6 5.8 2.5l-.8.7c-1.1-1.2-2.7-1.9-4.6-2.0c-1.3-.1-2.4 0-3.5.2z",
          brow: "",
          mouth: `<path class="ag-mouth" d="M63.8 42.9q1.8-1.4 3.6 0"/>`
        }),
        happy: eyeSet({
          ly: 34.4, ry: 34.4, h: 4.2, happy: true, pupilDy: -0.1,
          lid: "M52.8 33.4c1.1-3.0 3.5-4.5 6.3-4.1c1.5.2 2.6 1.0 3.2 2.2c-1.1-.7-2.4-1.1-3.8-1.1c-2.1 0-3.8 1.0-4.9 3.0z" +
            "M68.2 31.5c.7-1.2 1.8-2.0 3.3-2.2c2.6-.4 4.9 1.1 5.8 4.1l-.8.2c-.9-1.9-2.6-3.0-4.6-3.0c-1.4 0-2.6.4-3.7 1.0z",
          brow: "M54.2 27.6q3.6-1.8 7.2.2M68.8 27.8q3.4-1.9 6.8 0",
          mouth: `<path class="ag-mouth ag-mouth-fill" d="M62.8 40.9q2.8 3.1 5.6 0q-2.8.6-5.6 0z"/>`
        })
      },

      hairFront: `
        <!-- 다발 사이 안쪽 그림자 -->
        <path class="ag-hair-dark" d="M50.2 23.0q2.6 4.6 4.4 5.8q1.8-2.0 3.2-4.4q1.8 2.8 3.6 4.2q2.0-2.2 3.6-4.4q2.0 3.0 4.0 4.6q1.8-2.0 3.2-4.2q1.8 2.6 3.6 4.2q1.6-2.6 2.4-5.8z"/>
        <!-- 앞머리 본체: 끝이 뾰족한 경쾌한 다발 6개 -->
        <path fill="url(#ag-hair-g-$U)" class="ag-out" d="M46.4 30.8c-.6-12.8 7.8-18.0 17.8-18.0c10.2 0 17.4 5.2 17.8 17.0c-1.3-1.8-2.5-3.2-3.8-4.2c-.3 2.4-1.0 4.4-2.2 5.8c-.9-1.8-1.7-3.8-2.4-5.4c-1.1 2.0-2.4 3.8-4.0 4.6c-.6-1.8-1.2-4.0-1.5-5.8c-1.4 2.8-3.2 5.2-5.2 6.2c-.8-1.8-1.1-4.0-1.0-5.8c-1.6 2.0-3.4 3.8-5.4 4.6c-.6-1.6-.8-3.6-.3-5.4c-1.7 2.0-3.3 4.0-5.0 5.2c-.8-1.2-1.3-2.2-1.7-3.0c-.9 1.6-1.7 3.0-3.1 4.2z"/>
        <!-- 윤기 곡선 1개 -->
        <path class="ag-shine" d="M53.4 20.6q5.4-3.0 10.6-1.2q5.2-2.0 10.2.8"/>
        <!-- 흔들리는 앞쪽(왼쪽) 옆머리 다발: 뺨을 감싸며 부드럽게 안쪽으로 감기는 곡선 다발 -->
        ${aiRig.sway(47.4, 27.5, `
          <path fill="url(#ag-hair-g-$U)" class="ag-out" d="M49.0 24.8c-2.6 2.2-4.0 5.4-3.8 9.0c-.8 2.2-.6 4.8.6 7.0c.8 1.6 2.0 3.0 3.6 3.8c-.2-2.0-.4-3.8 0-5.4c.4-1.8.8-3.6 1.2-5.6c.4-2.8.4-5.8-1.6-8.8z"/>
        `)}
        <!-- 흔들리는 뒤쪽(오른쪽) 옆머리 다발: 뺨을 따라 뾰족하게 흐르는 다발 -->
        ${aiRig.sway(79.8, 27.0, `
          <path fill="url(#ag-hair-g-$U)" class="ag-out" d="M78.8 24.6c2.6 2.2 4.0 5.4 3.8 9.0c.8 2.2.6 4.8-.6 7.0c-.8 1.6-1.8 2.8-3.2 3.6c.2-2.0.4-3.8 0-5.4c-.4-1.8-.8-3.6-1.2-5.6c-.4-2.8-.2-5.6 1.2-8.6z"/>
        `)}
        <!-- 정수리 삐침 1가닥 -->
        <path fill="url(#ag-hair-g-$U)" class="ag-o" d="M71.2 14.4c1.6-3.4 4.6-4.8 7.0-4.4c-2.2 1.4-3.4 3.0-4.0 5.4z"/>
        <!-- 유지할 표지: 천문 베레모 + 민트 테두리 띠 + 금색 초승달 핀 -->
        <g transform="rotate(-9 59.5 16.4)">
          <path class="ag-hat ag-out" d="M43.6 16.8c0-3.8 7.2-6.4 15.8-6.4s15.6 2.6 15.6 6.4c0 2.5-4.4 4.6-15.6 4.6s-15.8-2.1-15.8-4.6z"/>
          <path class="ag-hat-dark" d="M45.2 17.8c3.8 2.0 11.4 2.6 18.8 1.8c5.2-.6 9.4-1.9 10.4-3.8c.6 1.2.4 2.3-1.2 3.4c-2.8 1.6-8.2 2.1-13.8 2.1c-6.8 0-12.4-1.2-14.2-3.5z"/>
          <path d="M46.2 19.4q13.2 2.3 26.4 0" fill="none" stroke="var(--ag-accent)" stroke-width="1.6" stroke-linecap="round"/>
          <path class="ag-hat-dark ag-o" d="M58.2 10.4q.7-1.9 2.2-1.7q-.5 1.0-.4 1.7z"/>
          <!-- 금색 초승달 핀 + 작은 별 점 -->
          <path class="ag-gold ag-o" d="M68.4 12.2c-2.6.2-4.0 2.5-2.6 4.4c1.2 1.6 3.8 1.4 4.8-.2c-1.8.3-3.2-.7-3.3-2.1c-.1-1.0.4-1.7 1.1-2.1z"/>
          <circle class="ag-gold" cx="50.4" cy="15.8" r="1.0"/>
        </g>`,

      exprTop: {
        sad: `<path class="ag-brow" d="M54.0 29.2q3.5-.5 6.6-2.2M69.2 27.0q3.1 1.7 6.6 2.2"/>`
      },

      torso: `
        <!-- 짧은 탐험복 하의(반바지/스커트) -->
        <path class="ag-sub ag-out" d="M53.2 63.0h18.2l2.4 8.6q-5.8 1.8-11.6 1.8q-5.8 0-11.4-1.8z"/>
        <path class="ag-hat-dark" d="M64.6 63.4h6.4l2.4 8.0q-3.2 1.0-6.8 1.4l-2.0-9.4z"/>
        <!-- 뒤쪽 민트 리본(아래로 자연스럽게 처지며 sway 흔들림만 사용) -->
        ${aiRig.sway(51.8, 62.6, `
          <path class="ag-accent ag-out" d="M51.8 62.0c-4.2 1.6-6.8 4.8-7.4 8.2l3.8.6c1.2-2.6 2.6-4.8 4.4-6.4z"/>
          <path class="ag-accent-dark" d="M46.6 68.4l1.6 1.8c1.2-2.4 2.4-4.4 4.0-5.8l-.6-.8c-1.8 1.4-3.4 3.0-5.0 4.8z"/>
        `)}
        <!-- 별 무늬 숄 망토 본체 -->
        <path class="ag-outfit ag-out" d="M53.2 50.4q9.4-2.2 18.6 0l4.2 13.4q-6.6 2.6-13.6 2.6q-7.0 0-13.4-2.6z"/>
        <!-- 망토 오른쪽 아래 그림자 1단 -->
        <path class="ag-outfit-shade" d="M66.2 51.0l5.4.4l4.0 12.2q-4.6 1.8-10.0 2.4c1.2-4.8 1.4-9.8.6-15.0z"/>
        <path class="ag-outfit-shade" d="M50.2 61.2q12.0 3.0 24.4 0l1.0 2.4q-13.0 3.0-26.4 0z"/>
        <!-- 망토 가장자리 민트 띠 -->
        <path d="M50.4 63.0q12.0 2.8 24.2 0" fill="none" stroke="var(--ag-accent)" stroke-width="1.5" stroke-linecap="round"/>
        <!-- 망토 앞여밈 -->
        <path class="ag-o" fill="none" d="M63.4 52.0l.8 14.0"/>
        <!-- 망토 위 금색 별 무늬 3개(4꼭지 별 2개 + 작은 별 점 1개) -->
        <path class="ag-gold" d="M55.6 57.2l.6 1.3l1.3.6l-1.3.6l-.6 1.3l-.6-1.3l-1.3-.6l1.3-.6z"/>
        <path class="ag-gold" d="M70.6 58.6l.5 1.1l1.1.5l-1.1.5l-.5 1.1l-.5-1.1l-1.1-.5l1.1-.5z"/>
        <circle class="ag-gold" cx="60.0" cy="61.6" r=".8"/>
        <!-- 옷깃 + 금색 천문 브로치 -->
        <path class="ag-sub ag-o" d="M56.8 49.4q3.0-.6 5.8 1.8q-2.2 2.2-5.2 2.0q-1.2-1.8-.6-3.8z"/>
        <path class="ag-sub ag-o" d="M68.4 49.4q-3.0-.6-5.8 1.8q2.2 2.2 5.2 2.0q1.2-1.8.6-3.8z"/>
        <circle class="ag-gold ag-o" cx="63.4" cy="54.2" r="2.5"/>
        <circle class="ag-sub" cx="63.4" cy="54.2" r="1.0"/>`,

      armUpperNear: armUpper(54, "ag-outfit", "ag-outfit-shade", true),
      armLowerNear: armLower(54, "ag-outfit", "ag-outfit-shade", "ag-accent", "ag-skin", "ag-skin-shade", true),
      armUpperFar: armUpper(70.3, "ag-outfit-shade", "ag-outfit-shade", false),
      armLowerFar: armLower(70.3, "ag-outfit-shade", "ag-outfit-shade", "ag-accent-dark", "ag-skin-shade", "ag-skin-shade", false),
      legUpperNear: legUpper(57.7, "ag-skin", "ag-skin-shade", true),
      legLowerNear: legLower(57.7, "ag-skin", "ag-sub", "ag-sub-light", "ag-hat-dark", "ag-accent", true),
      legUpperFar: legUpper(66, "ag-skin-shade", "ag-skin-shade", false),
      legLowerFar: legLower(66, "ag-skin-shade", "ag-hat-dark", "ag-sub", "ag-ink", "ag-accent-dark", false),

      idleProp: `<g transform="translate(54 68) rotate(90)">
        <g transform="translate(5.0 -1.8)">
          <!-- 위로 활짝 열린 둥근 나침반 뚜껑 -->
          <g transform="translate(-2.4 -3.2) rotate(-32)">
            <ellipse class="ag-gold ag-o" cx="0" cy="-2.7" rx="3.5" ry="2.2"/>
            <ellipse class="ag-gold-dark" cx=".4" cy="-2.5" rx="2.4" ry="1.3" opacity=".55"/>
          </g>
          <!-- 고리와 경첩 -->
          <circle class="ag-gold ag-o" cx="-3.6" cy="-1.2" r="1.2"/>
          <!-- 회중 나침반 본체 + 밝은 다이얼 + 흔들리는 바늘 -->
          <circle class="ag-gold ag-out" cx="0" cy=".2" r="4.0"/>
          <circle class="ag-gold-dark" cx=".6" cy=".8" r="3.2" opacity=".45"/>
          <circle class="ag-outfit ag-o" cx="0" cy=".2" r="2.9"/>
          <g transform="translate(0 .2)">
            <g class="ag-compass-needle">
              <path class="ag-accent" d="M0-2.3l.85 2.3l-.85.5l-.85-.5z"/>
              <path class="ag-sub" d="M0 2.3l.75-2.0l-.75-.4l-.75.4z"/>
              <circle class="ag-gold" cx="0" cy="0" r=".6"/>
            </g>
          </g>
        </g>
      </g>`,

      writePad: `<g transform="translate(70.4 57.5) rotate(10)">
        <rect class="ag-sub ag-o" x="2.9" y="-5.8" width="2.3" height="11.6" rx=".8"/>
        <rect class="ag-outfit ag-o" x="-.6" y="-5.8" width="4.0" height="11.6" rx=".5"/>
        <path class="ag-gold" d="M1.4-4.6l.4.8l.8.4l-.8.4l-.4.8l-.4-.8l-.8-.4l.8-.4z"/>
      </g>`,
      writePen: `<path class="ag-accent ag-o" d="M55 68q2.4 3.6 5.6 2.8q-1.6-2.6-5.6-2.8z"/>
        <path class="ag-o" fill="none" d="M51.4 68h6.6"/>
        <path class="ag-gold ag-o" d="M49 68l2.8-1v2z"/>`,

      propBack: `<ellipse class="ag-beam" cx="54" cy="85" rx="9" ry="1.1"/>
        <path class="ag-moon ag-out" d="M43.2 59.4C38.4 70.6 42.6 83.1 53.5 83.2C59.4 83.3 64.2 81 66.6 78.2C62 80 57 79.8 53.6 79C47.4 77.4 43.8 69.5 43.2 59.4z"/>
        <path class="ag-moon-d" d="M41.8 69.4C43 77.4 47.8 82.1 53.5 82.2C58.4 82.3 62.4 80.8 64.9 78.9C60.6 80.7 55 80.5 51.6 79.3C47.4 77.8 43.9 74.4 41.8 69.4z"/>
        ${star(39.4, 60.6, 1.8, "ag-k1")}${star(37.6, 67.4, 1.2, "ag-k2")}`,

      propFront: `<ellipse class="ag-beam" cx="79" cy="84.6" rx="16" ry="2"/><path class="ag-beam ag-ray" d="M66 76.4h26l4.4 8.2H61.6z"/>
        <path class="ag-glass ag-out" d="M57.6 74.3h43.2q1.2 0 1.2 1.1t-1.2 1.1H57.6q-1.2 0-1.2-1.1t1.2-1.1z"/><path class="ag-rim" d="M58.4 74.95h41.6"/>
        ${star(104.6, 70.4, 1.5, "ag-k2")}${star(55, 71.2, 1.1, "ag-k1")}`,

      laptop: `<g class="ag-laptop-float">
          <path class="ag-laptop-dark ag-out" d="M59.6 73.4H91.4V74.4H59.6z"/>
          <path class="ag-laptop ag-out" d="M59.6 73.4L63.6 71.2H94.6L91.4 73.4z"/>
          <path class="ag-laptop-dark ag-out" d="M81 71.4h13.6l5.6-16.8h-13.6z"/><path class="ag-screen" d="M82.87 70h10.8l4.67-14h-10.8z"/>
          <path class="ag-ln-a ag-ln-1" d="M87.4 59.2h6.8"/><path class="ag-ln-b ag-ln-2" d="M86.1 63.2h5.2"/>
          <path class="ag-ln-a ag-ln-3" d="M84.8 67.2h7.0"/>
        </g>`,

      teaProp: `<g class="ag-orb"><ellipse class="ag-ring-b" cx="94.2" cy="66" rx="4.2" ry="1.2" transform="rotate(-14 94.2 66)"/>
        <circle class="ag-planet ag-o" cx="94.2" cy="66" r="2.4"/><path class="ag-planet-d" d="M92.4 67.2q1.6 1.3 3.7.2q-.6 1.4-2 1.4t-1.7-1.6z"/>
        <path class="ag-ring" d="M90.2 67.3q4 .2 8.1-2.5"/></g>`,

      fxType: `<path class="ag-glow" d="M83.17 70L87.83 56L74 58.5L72.6 70z"/>
        <path class="ag-tap ag-tap-a" d="M68.2 69.4l-1.4-2M70.6 68.8v-2.2"/>
        <path class="ag-tap ag-tap-b" d="M74.4 68.8v-2.2M76.8 69.4l1.4-2"/>`,

      fxSad: `<g class="ag-gloom-cloud">
          <path class="ag-gloom ag-o" d="M90 22 C87 22 85 19.8 86 17.4 C86.8 15.4 89 14.5 91 15 C92.2 12.2 95.8 11 98.8 12.2 C101.2 13 102.5 15 102.6 17 C104.8 17.2 106.5 18.8 106.2 21 C106 22.8 104.2 23.5 102 23.5 L90 23.5 Z"/>
          <g class="ag-gloom-rain">
            <line x1="90.5" y1="26.5" x2="89.5" y2="32.5" stroke="var(--ag-gloom-dark)" stroke-width="1.2" stroke-linecap="round"/>
            <line x1="96.0" y1="27.5" x2="95.0" y2="33.5" stroke="var(--ag-gloom-dark)" stroke-width="1.2" stroke-linecap="round"/>
            <line x1="101.5" y1="26.5" x2="100.5" y2="32.5" stroke="var(--ag-gloom-dark)" stroke-width="1.2" stroke-linecap="round"/>
          </g>
        </g>
        <g class="ag-gloom-sigh">
          <path d="M84 46.5 C82.5 46.3 82.2 44.3 83.6 43.7 C84.2 42.1 86.6 41.9 87.6 43.3 C89.2 43.3 89.8 45.3 88.6 46.3 C87.8 47.0 85.4 46.9 84 46.5 Z" fill="#ffffff" stroke="var(--ag-gloom-dark)" stroke-width="0.9"/>
        </g>`
    }
  });
})();
