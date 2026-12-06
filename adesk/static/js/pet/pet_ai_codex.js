(function () {
  "use strict";
  const { pet } = window.ADesk;
  const { aiRig } = pet;
  const n = v => Math.round(v * 100) / 100;

  const armUpper = (x, cloth, shade, isNear) =>
    `<path class="${cloth} cx-out" d="M${n(x - 3.1)} 52.2a3.1 2.8 0 0 1 6.2 0c.2 3 .2 6.2-.1 8.8a3.0 2.6 0 0 1-6.0 0c-.3-2.6-.3-5.8-.1-8.8z"/>` +
    (isNear
      ? `<path class="${shade}" d="M${n(x + .5)} 51.5c1.4.2 2.3 1.0 2.5 2.2.2 2.4.1 5.0-.1 7.2a2.6 2.2 0 0 1-2.2 1.8c.5-2.6.5-7.4-.2-11.2z"/>`
      : "");

  const armLower = (x, cloth, cuff, shade, skin, skinShade, isNear) =>
    `<circle class="${cloth}" cx="${x}" cy="61" r="3.0"/>` +
    `<path class="${cuff}" d="M${n(x - 3.0)} 61.0h6.0l-.3 2.5a2.8 1.2 0 0 1-5.4 0z"/>` +
    (isNear ? `<path class="${shade}" d="M${n(x + .8)} 61.0h2.2l-.3 2.4a2.4 1.1 0 0 1-2.1 1.0c.4-1.0.4-2.2.2-3.4z"/>` : "") +
    `<path class="cx-out" fill="none" d="M${n(x - 3.0)} 61.0l.3 2.5a2.8 1.2 0 0 0 5.4 0l.3-2.5"/>` +
    `<path class="cx-o" fill="none" d="M${n(x - 2.6)} 62.5q2.6.8 5.2 0"/>` +
    `<path class="${skin} cx-out" d="M${n(x - 2.1)} 63.4h4.2l-.2 3.1h-3.8z"/>` +
    (isNear ? `<path class="${skinShade}" d="M${n(x + .4)} 63.5h1.6l-.1 2.9h-1.4z"/>` : "") +
    `<path class="${skin} cx-o" d="M${n(x - 2.2)} 66.2c0-.9 1-1.3 2.2-1.3s2.2.4 2.3 1.4l.7 1.1c.5.7.1 1.5-.6 1.5l-.5-.1c-.1 1.3-1.1 2.0-2.2 2.0c-1.4 0-2.3-1.0-2.2-2.4z"/>` +
    (isNear ? `<path class="${skinShade}" d="M${n(x + .2)} 67.8c1.0.1 1.7-.4 2.0-1.2l.4.8c.2.5 0 1.0-.4 1.0l-.4-.1c-.1 1.2-1.0 1.9-2.0 1.9c-.5 0-1.0-.1-1.3-.4c.9 0 1.6-.8 1.7-2.0z"/>` : "");

  const legUpper = (x, cloth, shade, isNear) =>
    `<path class="${cloth} cx-out" d="M${n(x - 3.2)} 68.4V77a3.2 3.2 0 0 0 6.4 0v-8.6z"/>` +
    (isNear
      ? `<path class="${shade}" d="M${n(x + .7)} 69.2V77a2.8 2.6 0 0 1-1.5 2.4c.3-.8.4-1.6.4-2.4v-7.8z"/>` +
        `<path class="${shade} cx-o" d="M${n(x - 3.3)} 70.8h2.8v4.0q-1.4.6-2.8 0z"/>`
      : "");

  const legLower = (x, cloth, shade, shoe, shoeShade, isNear) =>
    `<path class="${cloth}" d="M${n(x - 3.2)} 77h6.4l-.4 4.3h-5.6z"/>` +
    `<circle class="${cloth}" cx="${x}" cy="77" r="3.2"/>` +
    (isNear ? `<path class="${shade}" d="M${n(x + .9)} 77h2.3l-.4 4.3h-1.8z"/>` : "") +
    `<path class="cx-out" fill="none" d="M${n(x - 3.2)} 77l.4 4.3M${n(x + 3.2)} 77l-.4 4.3"/>` +
    `<path class="${shoe} cx-out" d="M${n(x - 2.6)} 81.0h4.2l1.2.6c1.0.4 1.4 1.2 1.4 2.4v1.3H${n(x - 2.6)}z"/>` +
    `<path class="${shoeShade}" d="M${n(x - 2.5)} 83.9h6.6v1.3h-6.6z"/>` +
    `<path class="cx-o" fill="none" d="M${n(x - 2.5)} 83.9h6.6"/>` +
    (isNear ? `<path class="cx-accent" d="M${n(x - 2.4)} 82.6q2.2.4 4.4-.2v1.1q-2.2.5-4.4.1z"/>` : "");

  function eyeSet(opts) {
    const { ly, ry, h, lid, brow, mouth, pupilDy = 0.2, sad = false, happy = false, halfLid = false } = opts;
    const iris = (cx, cy, rx, iry) => {
      if (happy) {
        return `<path class="cx-white" d="M${n(cx - rx - .45)} ${n(cy + iry * .65)}a${n(rx + .45)} ${n(iry + .5)} 0 0 1 ${n((rx + .45) * 2)} 0q${n(-(rx + .45))} -2.3 ${n(-(rx + .45) * 2)} 0z"/>` +
          `<path fill="url(#cx-eye-g-$U)" d="M${n(cx - rx)} ${n(cy + iry * .55)}a${rx} ${iry} 0 0 1 ${n(rx * 2)} 0q${-rx} -2.0 ${n(-rx * 2)} 0z"/>` +
          `<ellipse class="cx-ink" cx="${cx}" cy="${n(cy + pupilDy)}" rx="${n(rx * .44)}" ry="${n(iry * .44)}"/>` +
          `<ellipse class="cx-hl" cx="${n(cx - rx * .36)}" cy="${n(cy - iry * .28)}" rx="1.45" ry="1.25" transform="rotate(-14 ${n(cx - rx * .36)} ${n(cy - iry * .28)})"/>`;
      }
      if (sad) {
        return `<ellipse class="cx-white" cx="${cx}" cy="${cy}" rx="${n(rx + .45)}" ry="${n(iry + .3)}"/>` +
          `<ellipse fill="url(#cx-eye-g-$U)" cx="${cx}" cy="${n(cy + .2)}" rx="${rx}" ry="${iry}"/>` +
          `<ellipse class="cx-ink" cx="${cx}" cy="${n(cy + .35)}" rx="${n(rx * .45)}" ry="${n(iry * .48)}"/>` +
          `<ellipse class="cx-hl" cx="${n(cx - rx * .34)}" cy="${n(cy + iry * .28)}" rx="1.4" ry="1.2" transform="rotate(-10 ${n(cx - rx * .34)} ${n(cy + iry * .28)})"/>`;
      }
      if (halfLid) {
        const coverY = n(cy - iry * .26);
        return `<ellipse class="cx-white" cx="${cx}" cy="${cy}" rx="${n(rx + .55)}" ry="${n(iry + .25)}"/>` +
          `<ellipse fill="url(#cx-eye-g-$U)" cx="${cx}" cy="${cy}" rx="${rx}" ry="${iry}"/>` +
          `<ellipse class="cx-ink" cx="${cx}" cy="${n(cy + .45)}" rx="${n(rx * .45)}" ry="${n(iry * .42)}"/>` +
          `<ellipse class="cx-hl" cx="${n(cx - rx * .38)}" cy="${n(cy + .05)}" rx="1.35" ry="1.1" transform="rotate(-12 ${n(cx - rx * .38)} ${n(cy + .05)})"/>` +
          `<path class="cx-skin" d="M${n(cx - rx - 1.1)} ${n(cy - iry - .9)}h${n((rx + 1.1) * 2)}v${n(coverY - (cy - iry - .9))}q${n(-(rx + 1.1))} -.4 ${n(-(rx + 1.1) * 2)} 0z"/>`;
      }
      return `<ellipse class="cx-white" cx="${cx}" cy="${cy}" rx="${n(rx + .5)}" ry="${n(iry + .3)}"/>` +
        `<ellipse fill="url(#cx-eye-g-$U)" cx="${cx}" cy="${cy}" rx="${rx}" ry="${iry}"/>` +
        `<ellipse class="cx-ink" cx="${cx}" cy="${n(cy + pupilDy)}" rx="${n(rx * .45)}" ry="${n(iry * .48)}"/>` +
        `<ellipse class="cx-hl" cx="${n(cx - rx * .36)}" cy="${n(cy - iry * .28)}" rx="1.5" ry="1.25" transform="rotate(-14 ${n(cx - rx * .36)} ${n(cy - iry * .28)})"/>`;
    };
    return iris(58.4, ly, 3.45, h) + iris(72.0, ry, 3.18, h) +
      `<path class="cx-lash" d="${lid}"/>` +
      (brow ? `<path class="cx-brow" d="${brow}"/>` : "") +
      mouth;
  }

  const css = `
.pc .cx-out { stroke: var(--cx-line); stroke-width: 1.7; stroke-linecap: round; stroke-linejoin: round; }
.pc .cx-o { stroke: var(--cx-line); stroke-width: 1.2; stroke-linecap: round; stroke-linejoin: round; }
.pc .cx-brow { fill: none; stroke: var(--cx-line); stroke-width: 1.15; stroke-linecap: round; stroke-linejoin: round; }
.pc .cx-mouth { fill: none; stroke: var(--cx-line); stroke-width: 1.05; stroke-linecap: round; stroke-linejoin: round; }
.pc .cx-lash { fill: var(--cx-line); }
.pc .cx-hair { fill: var(--cx-hair); }
.pc .cx-hair-light { fill: var(--cx-hair-light); }
.pc .cx-hair-shadow { fill: var(--cx-hair-shadow); }
.pc .cx-skin { fill: var(--cx-skin); }
.pc .cx-skin-shadow { fill: var(--cx-skin-shadow); }
.pc .cx-blush { fill: var(--cx-blush); opacity: .42; }
.pc .cx-iris { fill: var(--cx-iris); }
.pc .cx-coat { fill: var(--cx-coat); }
.pc .cx-coat-light { fill: var(--cx-coat-light); }
.pc .cx-coat-shadow { fill: var(--cx-coat-shadow); }
.pc .cx-trousers { fill: var(--cx-trousers); }
.pc .cx-trousers-shadow { fill: var(--cx-trousers-shadow); }
.pc .cx-accent { fill: var(--cx-accent); }
.pc .cx-accent-shadow { fill: var(--cx-accent-shadow); }
.pc .cx-metal { fill: var(--cx-metal); }
.pc .cx-metal-shadow { fill: var(--cx-metal-shadow); }
.pc .cx-screen { fill: var(--cx-screen); }
.pc .cx-ink { fill: var(--cx-line); }
.pc .cx-white { fill: #fffaf7; }
.pc .cx-hl { fill: #fff; }
.pc .cx-mouth-fill { fill: #e38e82; }
.pc .cx-shine { fill: none; stroke: #f2fff7; stroke-width: 1.25; stroke-linecap: round; opacity: .48; }
.pc .cx-grid { fill: none; stroke: var(--cx-coat-shadow); stroke-width: 1; }
.pc .cx-ln-a, .pc .cx-ln-b { fill: none; stroke-width: 1.8; stroke-linecap: round; }
.pc .cx-ln-a { stroke: var(--cx-iris-light); } .pc .cx-ln-b { stroke: var(--cx-screen-light); }
.pc.act-type .cx-ln-1 { animation: cx-code .44s steps(2) infinite; }
.pc.act-type .cx-ln-2 { animation: cx-code .44s steps(2) infinite -.15s; }
.pc.act-type .cx-ln-3 { animation: cx-code .44s steps(2) infinite -.3s; }
.pc .cx-glow { fill: #bff0dc; opacity: .22; animation: cx-glow .88s steps(4) infinite; }
.pc .cx-tap { fill: none; stroke: var(--cx-accent); stroke-width: 1.4; stroke-linecap: round; opacity: 0; }
.pc:not(.act-type) .cx-tap { display: none; }
.pc.act-type .cx-tap-a { animation: cx-tap .22s ease-out infinite; }
.pc.act-type .cx-tap-b { animation: cx-tap .22s ease-out infinite -.11s; }
.pc .cx-top { fill: var(--cx-coat-light); }
.pc .cx-cushion { fill: var(--cx-trousers); } .pc .cx-cushion-d { fill: var(--cx-trousers-shadow); }
.pc .cx-sigh { animation: cx-sigh-away 2.8s ease-out infinite; }
.pc .cx-sigh-puff { fill: var(--cx-coat-light); stroke: var(--cx-line); stroke-width: 1.5; stroke-linejoin: round; }
.pc .cx-sigh-shade { fill: var(--cx-coat); opacity: .65; }
.pc[data-char="codex"].act-idle .pc-arm-near { animation: cx-idle-arm 2s ease-in-out infinite; }
.pc[data-char="codex"].act-idle .pc-fore-near { animation: cx-idle-fore 2s ease-in-out infinite; }
.pc[data-char="codex"].act-idle .pc-arm-far { transform: rotate(-8deg); }
.pc[data-char="codex"].act-idle .pc-fore-far { transform: rotate(44deg); }
.pc[data-char="codex"].act-idle .pc-head { animation: cx-idle-head 4s ease-in-out infinite; }
@keyframes cx-idle-arm { 0%, 100% { transform: rotate(10deg); } 50% { transform: rotate(12deg); } }
@keyframes cx-idle-fore { 0%, 100% { transform: rotate(-46deg); } 50% { transform: rotate(-48deg); } }
@keyframes cx-idle-head { 0%, 30%, 100% { transform: rotate(0deg); } 44%, 58% { transform: translateX(-.4px) rotate(-3deg); } 72%, 84% { transform: translateX(.4px) rotate(2.5deg); } }
@keyframes cx-code { 0%, 100% { opacity: 1; } 50% { opacity: .28; } }
@keyframes cx-tap { 0% { opacity: .95; transform: translateY(0); } 70% { opacity: 0; transform: translateY(-2.2px); } 100% { opacity: 0; } }
@keyframes cx-glow { 0%, 100% { opacity: .16; } 50% { opacity: .32; } }
@keyframes cx-sigh-away {
  0%, 31%, 77%, 100% { opacity: 0; }
  41% { opacity: 1; transform: translate(-3px, -2px) scale(.93); }
  76% { transform: translate(13px, 3px) scale(1); }
}
`;

  aiRig.register({
    id: "codex",
    altColors: {
      "cx-line": "#362b40", "cx-hair": "#4e3c60", "cx-hair-light": "#806995", "cx-hair-shadow": "#392d4b",
      "cx-skin": "#ffe5ce", "cx-skin-shadow": "#eab5a3", "cx-blush": "#e6a194",
      "cx-iris": "#8270b3", "cx-iris-light": "#bfb0eb",
      "cx-coat": "#a08cc0", "cx-coat-light": "#eee4f6", "cx-coat-shadow": "#6d588c",
      "cx-trousers": "#5f5878", "cx-trousers-shadow": "#453f59",
      "cx-accent": "#f1bc64", "cx-accent-shadow": "#cc943e",
      "cx-metal": "#817893", "cx-metal-shadow": "#5f5770",
      "cx-screen": "#485064", "cx-screen-light": "#ace3cc"
    },
    colors: {
      "cx-line": "#293b36", "cx-hair": "#38574e", "cx-hair-light": "#658d7b", "cx-hair-shadow": "#2a443e",
      "cx-skin": "#f9dfc8", "cx-skin-shadow": "#d9a38e", "cx-blush": "#db9b90",
      "cx-iris": "#477e71", "cx-iris-light": "#8fd4be",
      "cx-coat": "#7eb5a0", "cx-coat-light": "#e3f2e7", "cx-coat-shadow": "#467c71",
      "cx-trousers": "#4b635f", "cx-trousers-shadow": "#334744",
      "cx-accent": "#e6a27f", "cx-accent-shadow": "#c17c5b",
      "cx-metal": "#688781", "cx-metal-shadow": "#49635f",
      "cx-screen": "#354c4d", "cx-screen-light": "#f4d99e"
    },
    cup: { line: "var(--cx-line)", body: "#3f5855", shade: "#2c3f3d", band: "var(--cx-accent)", saucer: "var(--cx-metal-shadow)", steam: "#8a9a94" },
    css,
    parts: {
      hairBack: `<defs>
          <linearGradient id="cx-hair-g-$U" x1="0" y1="0" x2=".25" y2="1">
            <stop offset="0%" style="stop-color:var(--cx-hair-light)"/>
            <stop offset="46%" style="stop-color:var(--cx-hair)"/>
            <stop offset="100%" style="stop-color:var(--cx-hair-shadow)"/>
          </linearGradient>
          <linearGradient id="cx-eye-g-$U" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" style="stop-color:var(--cx-line)"/>
            <stop offset="34%" style="stop-color:var(--cx-iris)"/>
            <stop offset="100%" style="stop-color:var(--cx-iris-light)"/>
          </linearGradient>
        </defs>
        <path class="cx-hair-shadow cx-out" d="M42.6 29.8c-1.8-10.4 6.6-17.8 20.2-18.0c13.6-.2 21.4 6.8 21.2 17.6c1.8 1.4 2.4 3.0 1.8 4.8c-1.2.4-2.4.2-3.4-.4c-.2 1.8-.8 3.2-2.0 4.2c-1.4-.2-2.4-1.0-3.0-2.0l-4.2 3.4l-19.6-.2c-1.4 1.2-3.2 1.6-4.8 1.2c.2-1.4.8-2.6 1.6-3.4c-2.4.4-4.4-.2-5.6-1.6c.4-1.4 1.2-2.4 2.0-3.2c-1.8-.4-3.0-1.2-3.2-2.4z"/>
        <path class="cx-hair" d="M44.2 29.4c-1.0-9.0 5.4-15.6 15.0-16.8c-5.8 3.2-9.6 9.4-10.0 17.2c-.2 1.8-1.6 3.0-3.2 3.4c1.0.4 2.0.4 3.0 0c-.8 1.4-1.4 2.6-1.2 3.8c-1.4 0-2.4-.6-2.8-1.6c.2-1.2.8-2.2 1.6-3.0c-1.4-.4-2.2-1.2-2.4-3.0z"/>`,

      face: `<path class="cx-skin cx-out" d="M60.6 46.0h5.0v3.6h-5.0z"/>
        <path class="cx-skin-shadow" d="M60.8 46.0h4.8v2.2q-2.4 1.1-4.8 0z"/>
        <path class="cx-skin cx-out" d="M48.8 27.6c1.2-8.4 8.8-12.0 16.4-11.6c8.6.4 13.8 5.8 14.2 13.8c.3 6.8-1.8 12.6-6.8 15.6c-3.8 2.2-9.6 2.6-14.0.6c-4.8-2.2-8.8-6.4-9.8-11.8c-2.0-.2-3.0-1.6-2.9-3.5c.1-1.8 1.3-2.9 2.9-3.1z"/>
        <path class="cx-skin-shadow" d="M50.0 25.0q4.6-2.2 10.0-.6q5.4-2.0 10.8-.2q4.2-1.0 7.6 1.4l-.2 2.0q-4.2-1.8-8.4-.4q-5.0-1.6-9.8.4q-5.0-1.6-10.0.6z"/>
        <path class="cx-skin-shadow" d="M56.8 45.2q6.6 2.2 14.0-.4q4.8-2.4 6.6-8.0c.4 4.2-1.4 7.8-6.0 9.8c-4.2 1.8-10.2 1.8-14.6-1.4z"/>
        <ellipse class="cx-blush" cx="55.4" cy="39.8" rx="2.7" ry="1.25"/>
        <ellipse class="cx-blush" cx="75.2" cy="39.6" rx="2.3" ry="1.15"/>`,

      expr: {
        open: eyeSet({
          ly: 35.2, ry: 35.2, h: 3.7, halfLid: true,
          lid: "M53.0 33.4c1.6-.6 4.0-.7 6.8-.4c1.4.2 2.3.5 3.0 1.1c-1.2.2-2.6.3-4.3.3c-2.0 0-3.8.1-5.0.5c-.5 0-.8-.7-.5-1.5z" +
            "M68.0 34.1c.7-.6 1.8-.9 3.2-1.1c2.5-.3 4.7-.1 6.0.5c.3.7 0 1.4-.5 1.3c-1.1-.4-2.6-.5-4.4-.5c-1.6 0-3.0-.1-4.3-.2z",
          brow: "M54.6 28.6q3.4-.6 7.2.4M68.6 29.0q3.2-.8 6.6-.4",
          mouth: `<path class="cx-mouth" d="M62.8 42.3l2.6-.1q1.4-.2 2.4-1.7"/>`
        }),
        blink: `<path class="cx-lash" d="M53.8 35.0q4.2 1.8 8.0 0q-3.8.7-8.0 0zM68.4 35.0q3.8 1.7 7.4 0q-3.6.7-7.4 0z"/>
          <path class="cx-brow" d="M54.6 28.8q3.4-.6 7.2.4M68.6 29.2q3.2-.8 6.6-.4"/>
          <path class="cx-mouth" d="M62.8 42.3l2.6-.1q1.4-.2 2.4-1.7"/>`,
        focus: eyeSet({
          ly: 35.5, ry: 35.5, h: 3.0, pupilDy: 0.3,
          lid: "M53.4 34.0c1.4-1.3 3.7-1.7 6.3-1.4c1.3.1 2.2.5 2.9 1.1c-1.2-.2-2.6-.3-4.1-.2c-2.0.1-3.5.5-4.6 1.2z" +
            "M68.2 33.7c.7-.6 1.8-1.0 3.0-1.1c2.4-.3 4.5.1 5.6 1.4l-.6.6c-1.0-.7-2.5-1.1-4.3-1.1c-1.3 0-2.6.1-3.7.2z",
          brow: "M54.6 30.6q3.5-.3 7.2.8M68.6 31.4q3.3-1.0 6.6-.8",
          mouth: `<path class="cx-mouth" d="M64.0 42.2h3.2"/>`
        }),
        sad: eyeSet({
          ly: 35.6, ry: 35.6, h: 3.15, sad: true,
          lid: "M53.6 35.0c1.2-1.7 3.5-2.3 6.2-2.0c1.2.2 2.1.6 2.7 1.2c-1.1-.2-2.4-.3-3.7-.2c-1.9.1-3.4.7-4.5 1.8z" +
            "M68.3 34.2c.7-.6 1.7-1.0 2.9-1.2c2.4-.3 4.5.4 5.5 2.0l-.7.6c-1.0-1.0-2.5-1.6-4.3-1.6c-1.2 0-2.3 0-3.4.2z",
          brow: "",
          mouth: `<path class="cx-mouth" d="M63.8 43.0q1.8-1.3 3.6 0"/>`
        }),
        happy: eyeSet({
          ly: 34.8, ry: 34.8, h: 3.6, happy: true, pupilDy: -0.1,
          lid: "M53.4 33.6c1.1-2.5 3.6-3.7 6.3-3.3c1.3.2 2.3.8 2.9 1.8c-1.2-.6-2.5-.9-3.9-.9c-2.0 0-3.6.9-4.6 2.6z" +
            "M68.2 32.1c.7-1.0 1.7-1.6 3.0-1.8c2.5-.4 4.6.9 5.5 3.3l-.7.2c-.9-1.6-2.4-2.5-4.3-2.5c-1.3 0-2.5.3-3.5.8z",
          brow: "M54.6 28.4q3.4-1.4 7.0.2M68.6 28.6q3.2-1.5 6.6-.2",
          mouth: `<path class="cx-mouth cx-mouth-fill" d="M63.0 41.2q2.6 2.5 5.0-.4q-2.5.7-5.0.4z"/>`
        })
      },

      hairFront: `
        <!-- 다발 사이 안쪽 그림자 -->
        <path class="cx-hair-shadow" d="M50.0 23.0q2.4 4.6 4.4 5.8q1.6-2.2 3.0-4.4q1.8 2.8 3.6 4.4q1.8-2.4 3.4-4.6q2.0 3.0 3.8 4.6q1.6-2.0 3.0-4.2q1.8 2.4 3.4 3.8q1.4-2.4 2.2-5.4z"/>
        <!-- 앞머리 본체: 끝이 뾰족한 다발 6개, 층진 실루엣 -->
        <path fill="url(#cx-hair-g-$U)" class="cx-out" d="M46.6 30.2c-.8-11.2 4.6-17.8 14.0-18.8c1.8-.2 3.4-.6 5.2-.4c8.6.8 15.2 6.0 16.0 16.4c.6 1.4.8 2.8.4 4.2c-1.2-1.6-2.4-3.0-3.8-4.2c-.2 2.0-.8 3.8-1.8 5.2c-.9-1.8-1.6-3.6-2.2-5.2c-1.0 2.2-2.2 4.0-3.8 5.0c-.8-2.0-1.3-4.2-1.6-6.2c-1.4 2.8-3.0 5.2-5.2 6.4c-.7-1.8-1.0-4.0-.8-5.8c-1.6 2.2-3.4 4.0-5.4 4.8c-.5-1.6-.6-3.4-.2-5.2c-1.6 2.0-3.2 4.0-4.8 5.4c-.7-1.2-1.2-2.4-1.5-3.4c-1.0 1.4-2.0 2.6-3.5 3.8z"/>
        <!-- 윤기 곡선 1개 -->
        <path class="cx-shine" d="M53.0 19.6q5.2-3.4 10.6-1.8q5.0-2.0 10.0.4"/>
        <!-- 앞쪽(왼쪽) 옆머리 다발: 귀 높이 근처까지 짧고 단정하게 정돈된 구레나룻 다발 -->
        ${aiRig.sway(48.0, 27.5, `
          <path fill="url(#cx-hair-g-$U)" class="cx-out" d="M49.2 24.8c-2.6 1.8-4.2 4.2-4.2 7.0c-1.0 1.2-1.2 2.4-.4 3.6c1.2-.2 2.2-.8 2.8-1.6c.2 1.6.6 3.0 1.6 4.0c1.0-.8 1.4-2.0 1.4-3.4c-.2-1.8 0-3.8.4-5.6c.2-1.4-.2-2.8-1.6-4.0z"/>
        `)}
        <!-- 뒤쪽(오른쪽) 옆머리 다발: 귀 높이 근처까지 짧고 단정하게 정돈된 다발 -->
        ${aiRig.sway(79.4, 27.0, `
          <path fill="url(#cx-hair-g-$U)" class="cx-out" d="M78.6 24.4c2.6 1.8 4.0 4.2 3.8 7.0c1.0 1.2 1.2 2.4.4 3.6c-1.0-.2-1.8-.8-2.4-1.6c-.2 1.4-.6 2.8-1.4 3.8c-1.0-.8-1.4-1.8-1.4-3.2c.2-1.8 0-3.6-.4-5.4c-.2-1.4.2-2.8 1.4-4.2z"/>
        `)}
        <!-- 정수리 삐침 1가닥 -->
        <path fill="url(#cx-hair-g-$U)" class="cx-out" d="M64.0 11.4c1.6-4.8 5.4-6.6 8.8-5.8c-2.8 1.6-4.4 3.8-5.2 6.4z"/>
        <!-- 유지할 표지: 접이식 자 머리핀 -->
        <g transform="translate(52.4 19.6) rotate(-20)">
          <rect class="cx-coat-light cx-o" x="-5.4" y=".6" width="8.6" height="3.0" rx=".9"/>
          <rect class="cx-accent cx-o" x="-5.0" y="-2.2" width="11.0" height="3.6" rx=".9"/>
        </g>`,

      exprTop: {
        sad: `<path class="cx-brow" d="M54.4 29.8q3.4-.5 6.4-2.2M69.0 27.6q3.0 1.7 6.4 2.2"/>`
      },

      torso: `
        <!-- 뒤로 접힌 후드 칼라 -->
        <path class="cx-coat-shadow cx-out" d="M53.4 49.0c2.2-2.2 6.0-2.8 9.6-2.8s7.2.6 9.2 2.8l-1.2 3.2H54.6z"/>
        <!-- 집업 후드 본체 -->
        <path class="cx-coat cx-out" d="M52.8 50.2q9.6-2.2 18.8 0l1.6 17.6q-11.0 2.0-22.0 0z"/>
        <!-- 후드 오른쪽 아래 그림자 1단 -->
        <path class="cx-coat-shadow" d="M66.4 50.8l4.8.4l1.6 16.2q-3.8.8-7.6.9c1.2-5.4 1.6-11.4 1.2-17.5z"/>
        <!-- 후드 밑단 시보리 띠 -->
        <path class="cx-coat-shadow" d="M51.4 65.4q10.8 1.8 21.6 0l.2 2.4q-11.0 2.0-22.0 0z"/>
        <path class="cx-o" fill="none" d="M51.4 65.4q10.8 1.8 21.6 0"/>
        <!-- 후드 목 안쪽 V자 밝은 티셔츠 + 지퍼 라인 -->
        <path class="cx-coat-light cx-o" d="M58.0 49.6h9.0l-4.5 6.2z"/>
        <path class="cx-o" fill="none" d="M57.6 50.2l4.9 6.2v11.6M67.4 50.2l-4.9 6.2"/>
        <rect class="cx-metal" x="61.7" y="55.4" width="1.6" height="2.4" rx=".4"/>
        <!-- 사원증 목걸이: 줄 + 가슴 ID 카드 -->
        <path class="cx-o" fill="none" d="M59.2 49.8l4.2 6.8l3.2-6.8"/>
        <rect class="cx-white cx-o" x="61.4" y="56.4" width="5.2" height="3.8" rx=".6"/>
        <path class="cx-accent" d="M61.7 56.7h4.6v1.1h-4.6z"/>
        <!-- 유지할 표지: 모눈 주머니 + 살구색 태그 -->
        <path class="cx-coat-light cx-o" d="M53.8 60.0h7.8l.4 6.2l-4.2 1.2l-4.2-1.4z"/>
        <path class="cx-grid" d="M56.4 60.5v6.0M59.0 60.5v6.1M54.3 62.5h7.0M54.2 64.9h7.2"/>
        <path class="cx-accent" d="M59.6 59.0h1.5v2.8h-1.5z"/>`,

      armUpperNear: armUpper(54, "cx-coat", "cx-coat-shadow", true),
      armLowerNear: armLower(54, "cx-coat", "cx-coat-light", "cx-coat-shadow", "cx-skin", "cx-skin-shadow", true),
      armUpperFar: armUpper(70.3, "cx-coat-shadow", "cx-coat-shadow", false),
      armLowerFar: armLower(70.3, "cx-coat-shadow", "cx-coat", "cx-coat-shadow", "cx-skin-shadow", "cx-skin-shadow", false),
      legUpperNear: legUpper(57.7, "cx-trousers", "cx-trousers-shadow", true),
      legLowerNear: legLower(57.7, "cx-trousers", "cx-trousers-shadow", "cx-coat-light", "cx-metal", true),
      legUpperFar: legUpper(66, "cx-trousers-shadow", "cx-trousers-shadow", false),
      legLowerFar: legLower(66, "cx-trousers-shadow", "cx-trousers-shadow", "cx-metal", "cx-metal-shadow", false),

      writePad: `<g transform="translate(70.4 57.5) rotate(10)">
        <rect class="cx-coat-shadow cx-o" x="2.8" y="-6" width="2.4" height="12" rx=".6"/>
        <rect class="cx-coat-light cx-o" x="-.6" y="-5.4" width="4" height="11" rx=".4"/>
        <rect class="cx-metal cx-o" x="-.2" y="-6.8" width="3.6" height="2.2" rx=".5"/>
      </g>`,
      writePen: `<path class="cx-coat-light cx-o" d="M55 68q2.6 3.6 5.6 2.6q-1.6-2.6-5.6-2.6z"/>
        <path class="cx-o" fill="none" d="M51.4 68h6.6"/>
        <path class="cx-accent" d="M52.6 67.2h1.4v1.6h-1.4z"/>
        <path class="cx-metal cx-o" d="M49 68l2.8-1v2z"/>`,

      propBack: `<path class="cx-metal-shadow cx-o" d="M45 73.6h1.8l3 5.6h-1.8z"/>
        <g transform="rotate(-7 44.6 74)"><path class="cx-cushion cx-out" d="M41.4 58.2h6.6q1.4 0 1.4 1.4v13.6q0 1.4-1.4 1.4h-6.6q-1.4 0-1.4-1.4V59.6q0-1.4 1.4-1.4z"/></g>
        <path class="cx-metal cx-o" d="M53.4 81.2h2.8v2h-2.8z"/>
        <path class="cx-metal-shadow cx-out" d="M45.2 82.8h18.8q.8 0 .8.6t-.8.6H45.2q-.8 0-.8-.6t.8-.6z"/>
        <circle class="cx-cushion-d cx-o" cx="46" cy="84.5" r=".9"/><circle class="cx-cushion-d cx-o" cx="54.8" cy="84.5" r=".9"/><circle class="cx-cushion-d cx-o" cx="63.2" cy="84.5" r=".9"/>
        <path class="cx-cushion cx-out" d="M45 78.8h19.8q1.3 0 1.3 1.3t-1.3 1.3H45q-1.3 0-1.3-1.3t1.3-1.3z"/>`,

      propFront: `<path class="cx-metal-shadow cx-out" d="M59.4 76.6h2.4l.4 8.7h-2.4z"/><path class="cx-metal-shadow cx-out" d="M96.6 76.6h2.4l-.4 8.7h-2.4z"/>
        <path class="cx-metal cx-out" d="M85.6 76.6h11v5.8h-11z"/><path class="cx-o" fill="none" d="M89 79.5h4.2"/>
        <path class="cx-top cx-out" d="M57 74.4h44.4v2.4H57z"/><path class="cx-metal" d="M57.7 76h43v.7h-43z"/>`,

      laptop: `<path class="cx-metal-shadow cx-out" d="M59.6 73.4H91.4V74.4H59.6z"/>
        <path class="cx-metal cx-out" d="M59.6 73.4L63.6 71.2H94.6L91.4 73.4z"/>
        <path class="cx-metal-shadow cx-out" d="M81 71.4h13.6l5.6-16.8h-13.6z"/><path class="cx-screen" d="M82.87 70h10.8l4.67-14h-10.8z"/>
        <path class="cx-ln-a cx-ln-1" d="M87.4 59.2h6.8"/><path class="cx-ln-b cx-ln-2" d="M86.1 63.2h5.2"/>
        <path class="cx-ln-a cx-ln-3" d="M84.8 67.2h7.0"/>`,

      teaProp: `<path class="cx-metal cx-out" d="M78.6 72.7h18.6q.9 0 .9.9v.8H77.7v-.8q0-.9.9-.9z"/><path class="cx-metal-shadow" d="M78.4 73.8h19.4v.5H78.4z"/>`,

      fxType: `<path class="cx-glow" d="M83.17 70L87.83 56L74 58.5L72.6 70z"/>
        <path class="cx-tap cx-tap-a" d="M68.2 69.4l-1.4-2M70.6 68.8v-2.2"/>
        <path class="cx-tap cx-tap-b" d="M74.4 68.8v-2.2M76.8 69.4l1.4-2"/>`,

      fxSad: `<g transform="translate(4 .5)">
        <g class="cx-sigh">
          <path class="cx-sigh-puff" d="M86.7 51.5q7.6.7 9.3.1q-.4-2.6 2.1-3.6q2.4-.9 4 1.3q2.5.5 2.3 3.1q-.6 2.5-3.2 2.6q-2.5 1.4-4.6-.6q-6.1.2-9.9-2.9Z"/>
          <path class="cx-sigh-shade" d="M95.6 52.8q3.6 1.6 7.4-.2q-.6 1.8-2.6 2.0q-2.2 1.0-4.2-.8z"/>
          <path class="cx-o" fill="none" d="M89 55.6l4 .75" opacity=".85"/>
        </g>
      </g>`
    }
  });
})();
