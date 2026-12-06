(function () {
  "use strict";
  const { pet } = window.ADesk;
  const { aiRig } = pet;
  const n = v => Math.round(v * 100) / 100;

  const armUpper = (x, cloth, shade, isNear) =>
    `<path class="${cloth} cl-out" d="M${n(x - 3)} 52.2a3 2.8 0 0 1 6 0c.3 3 .2 6.2-.1 8.8a2.9 2.6 0 0 1-5.8 0c-.3-2.6-.4-5.8-.1-8.8z"/>` +
    (isNear
      ? `<path class="${shade}" d="M${n(x + .5)} 51.4c1.3.2 2.2 1 2.4 2.2.2 2.4.1 5-.1 7.2a2.5 2.2 0 0 1-2.1 1.8c.5-2.6.5-7.4-.2-11.2z"/>`
      : "");

  const armLower = (x, cloth, shade, skin, skinShade, isNear) =>
    `<path class="${cloth}" d="M${n(x - 2.9)} 61h5.8l-.4 4.2a2.5 1.8 0 0 1-5 0z"/>` +
    `<circle class="${cloth}" cx="${x}" cy="61" r="2.9"/>` +
    (isNear ? `<path class="${shade}" d="M${n(x + .7)} 61h2.2l-.4 4.2a2.5 1.8 0 0 1-2.2 1.6c.5-1.6.6-3.8.4-5.8z"/>` : "") +
    `<path class="${shade}" d="M${n(x - 2.6)} 63.3h5.2l-.2 2a2.4 1.5 0 0 1-4.8 0z"/>` +
    `<path class="cl-o" fill="none" d="M${n(x - 2.6)} 63.3h5.2"/>` +
    `<path class="cl-out" fill="none" d="M${n(x - 2.9)} 61l.4 4.2a2.5 1.8 0 0 0 5 0l.4-4.2"/>` +
    `<path class="${skin} cl-o" d="M${n(x - 2.2)} 66.2c0-.9 1-1.3 2.2-1.3s2.2.4 2.3 1.4l.7 1.1c.5.7.1 1.5-.6 1.5l-.5-.1c-.1 1.3-1.1 2-2.2 2c-1.4 0-2.3-1-2.2-2.4z"/>` +
    (isNear ? `<path class="${skinShade}" d="M${n(x + .2)} 67.8c1 .1 1.7-.4 2-1.2l.4.8c.2.5 0 1-.4 1l-.4-.1c-.1 1.2-1 1.9-2 1.9-.5 0-1-.1-1.3-.4.9 0 1.6-.8 1.7-2z"/>` : "");

  const legUpper = (x, skin, shade, isNear) =>
    `<path class="${skin} cl-out" d="M${n(x - 2.1)} 69.5V77a2.1 2.1 0 0 0 4.2 0v-7.5z"/>` +
    (isNear ? `<path class="${shade}" d="M${n(x + .5)} 70.2V77a1.8 1.8 0 0 1-1.1 1.7c.2-.6.3-1.2.3-1.8v-6.7z"/>` : "");

  const legLower = (x, skin, sock, shoe, shoeShade, isNear) =>
    `<path class="${skin}" d="M${n(x - 2.1)} 77h4.2v2.4h-4.2z"/>` +
    `<circle class="${skin}" cx="${x}" cy="77" r="2.1"/>` +
    `<path class="${sock}" d="M${n(x - 2.2)} 79.1h4.4v2.6h-4.4z"/>` +
    `<path class="cl-o" fill="none" d="M${n(x - 2.2)} 79.1h4.4"/>` +
    `<path class="cl-out" fill="none" d="M${n(x - 2.1)} 77l-.1 4.4M${n(x + 2.1)} 77l.1 4.4"/>` +
    `<path class="${shoe} cl-out" d="M${n(x - 2.6)} 81.2c.6.8 2.4.8 3.6.1l1.4.4c1.2.3 1.8 1.1 1.8 2.3v1.3H${n(x - 2.6)}z"/>` +
    `<path class="${shoeShade}" d="M${n(x - 2.5)} 84h6.6v1.2h-6.6z"/>` +
    `<path class="cl-o" fill="none" d="M${n(x - 2.5)} 84h6.6"/>` +
    (isNear
      ? `<path class="cl-acc-d" d="M${n(x - .8)} 81.8h2.5v1.3h-2.5z"/>` +
        `<rect class="cl-nib" x="${n(x + .1)}" y="81.6" width="1.7" height="1.5" rx=".3"/>`
      : "");

  function eyeSet(opts) {
    const { ly, ry, h, lid, brow, mouth, pupilDy = 0.2, sad = false, happy = false } = opts;
    const iris = (cx, cy, rx, iry) => {
      if (happy) {
        return `<path class="cl-sclera" d="M${n(cx - rx - .5)} ${n(cy + iry * .65)}a${n(rx + .5)} ${n(iry + .55)} 0 0 1 ${n((rx + .5) * 2)} 0q${n(-(rx + .5))} -2.4 ${n(-(rx + .5) * 2)} 0z"/>` +
          `<path fill="url(#cl-eye-g-$U)" d="M${n(cx - rx)} ${n(cy + iry * .55)}a${rx} ${iry} 0 0 1 ${n(rx * 2)} 0q${-rx} -2.1 ${n(-rx * 2)} 0z"/>` +
          `<ellipse class="cl-ink" cx="${cx}" cy="${n(cy + pupilDy)}" rx="${n(rx * .45)}" ry="${n(iry * .44)}"/>` +
          `<ellipse class="cl-hl" cx="${n(cx - rx * .38)}" cy="${n(cy - iry * .28)}" rx="1.65" ry="1.45" transform="rotate(-15 ${n(cx - rx * .38)} ${n(cy - iry * .28)})"/>`;
      }
      if (sad) {
        return `<ellipse class="cl-sclera" cx="${cx}" cy="${cy}" rx="${n(rx + .5)}" ry="${n(iry + .3)}"/>` +
          `<ellipse fill="url(#cl-eye-g-$U)" cx="${cx}" cy="${n(cy + .2)}" rx="${rx}" ry="${iry}"/>` +
          `<ellipse class="cl-ink" cx="${cx}" cy="${n(cy + .4)}" rx="${n(rx * .46)}" ry="${n(iry * .48)}"/>` +
          `<ellipse class="cl-hl" cx="${n(cx - rx * .34)}" cy="${n(cy + iry * .32)}" rx="1.6" ry="1.35" transform="rotate(-10 ${n(cx - rx * .34)} ${n(cy + iry * .32)})"/>`;
      }
      return `<ellipse class="cl-sclera" cx="${cx}" cy="${cy}" rx="${n(rx + .55)}" ry="${n(iry + .35)}"/>` +
        `<ellipse fill="url(#cl-eye-g-$U)" cx="${cx}" cy="${cy}" rx="${rx}" ry="${iry}"/>` +
        `<ellipse class="cl-ink" cx="${cx}" cy="${n(cy + pupilDy)}" rx="${n(rx * .46)}" ry="${n(iry * .48)}"/>` +
        `<ellipse class="cl-hl" cx="${n(cx - rx * .38)}" cy="${n(cy - iry * .32)}" rx="1.65" ry="1.45" transform="rotate(-15 ${n(cx - rx * .38)} ${n(cy - iry * .32)})"/>`;
    };
    return iris(57.8, ly, 3.55, h) + iris(72.4, ry, 3.30, h) +
      `<path class="cl-lash" d="${lid}"/>` +
      (brow ? `<path class="cl-brow" d="${brow}"/>` : "") +
      mouth;
  }

  const css = `
.pc .cl-out { stroke: var(--cl-line); stroke-width: 1.7; stroke-linecap: round; stroke-linejoin: round; }
.pc .cl-o { stroke: var(--cl-line); stroke-width: 1.2; stroke-linecap: round; stroke-linejoin: round; }
.pc .cl-brow { fill: none; stroke: var(--cl-line); stroke-width: 1.15; stroke-linecap: round; stroke-linejoin: round; }
.pc .cl-mouth { fill: none; stroke: var(--cl-line); stroke-width: 1.05; stroke-linecap: round; stroke-linejoin: round; }
.pc .cl-lash { fill: var(--cl-line); }
.pc .cl-hair { fill: var(--cl-hair); } .pc .cl-hair-d { fill: var(--cl-hair-d); } .pc .cl-hair-l { fill: var(--cl-hair-l); }
.pc .cl-skin { fill: var(--cl-skin); } .pc .cl-skin-d { fill: var(--cl-skin-d); }
.pc .cl-cloth { fill: var(--cl-cloth); } .pc .cl-cloth-d { fill: var(--cl-cloth-d); }
.pc .cl-shirt { fill: var(--cl-shirt); } .pc .cl-shirt-d { fill: var(--cl-shirt-d); }
.pc .cl-acc { fill: var(--cl-acc); } .pc .cl-acc-d { fill: var(--cl-acc-d); }
.pc .cl-bot { fill: var(--cl-bot); } .pc .cl-bot-d { fill: var(--cl-bot-d); }
.pc .cl-shoe { fill: var(--cl-shoe); } .pc .cl-shoe-d { fill: var(--cl-shoe-d); }
.pc .cl-wood { fill: var(--cl-wood); } .pc .cl-wood-d { fill: var(--cl-wood-d); }
.pc .cl-eye { fill: var(--cl-eye); } .pc .cl-sclera { fill: #fffaf5; } .pc .cl-hl { fill: #fff; }
.pc .cl-nib { fill: var(--cl-nib); } .pc .cl-ink { fill: var(--cl-line); }
.pc .cl-blush { fill: #ff9a86; opacity: .48; }
.pc .cl-mouth-fill { fill: #e98a7c; }
.pc .cl-shine { fill: none; stroke: #fff6ec; stroke-width: 1.3; stroke-linecap: round; opacity: .5; }
.pc .cl-lt { fill: #f6eedf; } .pc .cl-lt-d { fill: #dccdb5; } .pc .cl-scr { fill: #fffaf1; }
.pc .cl-ln-a, .pc .cl-ln-b { fill: none; stroke-width: 1.8; stroke-linecap: round; }
.pc .cl-ln-a { stroke: var(--cl-acc); } .pc .cl-ln-b { stroke: #9a6845; }
.pc.act-type .cl-ln-1 { animation: cl-code .44s steps(2) infinite; }
.pc.act-type .cl-ln-2 { animation: cl-code .44s steps(2) infinite -.15s; }
.pc.act-type .cl-ln-3 { animation: cl-code .44s steps(2) infinite -.3s; }
.pc .cl-glow { fill: #ffe6c7; opacity: .22; animation: cl-glow .88s steps(4) infinite; }
.pc .cl-tap { fill: none; stroke: var(--cl-acc); stroke-width: 1.4; stroke-linecap: round; opacity: 0; }
.pc:not(.act-type) .cl-tap { display: none; }
.pc.act-type .cl-tap-a { animation: cl-tap .22s ease-out infinite; }
.pc.act-type .cl-tap-b { animation: cl-tap .22s ease-out infinite -.11s; }
.pc .cl-stem { fill: none; stroke: #5f8f52; stroke-width: 1.1; stroke-linecap: round; } .pc .cl-leaf { fill: #8cbf72; }
.pc .cl-petal { fill: #f2a48c; }
.pc .cl-cloud-g { animation: cl-float 2s ease-in-out infinite; }
.pc .cl-cloud { fill: #9aa5ba; }
.pc .cl-drop { fill: none; stroke: #5b8ec9; stroke-width: 1.5; stroke-linecap: round; animation: cl-drop .9s linear infinite; }
.pc .cl-d2 { animation-delay: -.3s; } .pc .cl-d3 { animation-delay: -.6s; }
.pc[data-char="claude"].act-idle .pc-arm-near { animation: cl-idle-arm 2s ease-in-out infinite; }
.pc[data-char="claude"].act-idle .pc-fore-near { animation: cl-idle-fore 2s ease-in-out infinite; }
.pc[data-char="claude"].act-idle .pc-arm-far { transform: rotate(-4deg); }
.pc[data-char="claude"].act-idle .pc-fore-far { transform: rotate(-8deg); }
.pc[data-char="claude"].act-idle .pc-head { animation: cl-idle-head 4s ease-in-out infinite; }
@keyframes cl-idle-arm { 0%, 100% { transform: rotate(-18deg); } 50% { transform: rotate(-16.5deg); } }
@keyframes cl-idle-fore { 0%, 100% { transform: rotate(-76deg); } 50% { transform: rotate(-78deg); } }
@keyframes cl-idle-head { 0%, 26%, 100% { transform: rotate(0deg); } 40%, 54% { transform: translateX(-.4px) rotate(-3.5deg); } 68%, 82% { transform: translateX(.4px) rotate(3deg); } }
@keyframes cl-code { 0%, 100% { opacity: 1; } 50% { opacity: .28; } }
@keyframes cl-tap { 0% { opacity: .95; transform: translateY(0); } 70% { opacity: 0; transform: translateY(-2.2px); } 100% { opacity: 0; } }
@keyframes cl-glow { 0%, 100% { opacity: .16; } 50% { opacity: .32; } }
@keyframes cl-float { 0%, 100% { transform: translateY(0); } 50% { transform: translateY(1.2px); } }
@keyframes cl-drop { 0% { transform: translateY(0); opacity: 0; } 15% { opacity: 1; } 100% { transform: translateY(9px); opacity: 0; } }
`;

  aiRig.register({
    id: "claude",
    colors: {
      "cl-hair": "#7a4f3a", "cl-hair-d": "#573727", "cl-hair-l": "#a16e54",
      "cl-skin": "#ffe3d2", "cl-skin-d": "#f0c3aa",
      "cl-cloth": "#f7f0e4", "cl-cloth-d": "#e2d4bf",
      "cl-shirt": "#fffdf9", "cl-shirt-d": "#e8dfd2",
      "cl-acc": "#d9775a", "cl-acc-d": "#b65b40",
      "cl-bot": "#3d4560", "cl-bot-d": "#2b3147",
      "cl-shoe": "#fffaf2", "cl-shoe-d": "#e3d9cb",
      "cl-wood": "#b8845a", "cl-wood-d": "#8e5f3d",
      "cl-eye": "#5c3326", "cl-eye-l": "#cc8258",
      "cl-line": "#3a2823", "cl-nib": "#efbf4a"
    },
    altColors: {
      "cl-hair": "#2f3b5c", "cl-hair-d": "#212a43", "cl-hair-l": "#4c5d88",
      "cl-cloth": "#eef4f6", "cl-cloth-d": "#cfdde3",
      "cl-shirt": "#ffffff", "cl-shirt-d": "#dde6ea",
      "cl-acc": "#3f9c8c", "cl-acc-d": "#2d786b",
      "cl-eye": "#27486b", "cl-eye-l": "#6cb0e0",
      "cl-bot": "#5b4a3c", "cl-bot-d": "#43362a",
      "cl-nib": "#c9d3dd"
    },
    cup: { line: "var(--cl-line)", body: "#fffdf9", shade: "#e8dfd2", band: "var(--cl-acc)", saucer: "#f7f0e4", steam: "#9b8f84" },
    css,
    parts: {
      hairBack: `<defs>
          <linearGradient id="cl-hair-g-$U" x1="0" y1="0" x2=".25" y2="1">
            <stop offset="0%" style="stop-color:var(--cl-hair-l)"/>
            <stop offset="45%" style="stop-color:var(--cl-hair)"/>
            <stop offset="100%" style="stop-color:var(--cl-hair-d)"/>
          </linearGradient>
          <linearGradient id="cl-eye-g-$U" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" style="stop-color:var(--cl-line)"/>
            <stop offset="32%" style="stop-color:var(--cl-eye)"/>
            <stop offset="100%" style="stop-color:var(--cl-eye-l)"/>
          </linearGradient>
        </defs>
        <path class="cl-hair-d cl-out" d="M45.6 32.8c-1.8-12.4 6.6-20.2 18.4-20.4c12.6-.2 19.8 7.0 18.8 19.6c-.2 2.8 1.6 4.8 3.2 7.2c-1.4.8-2.6 1.0-3.4.8c2.2 2.2 3.8 4.4 2.8 7.2c-1.8.8-3.8.2-5.2-.8c-.4 1.8-1.6 3.0-3.6 2.8c-2.6-.4-4.8-1.6-7.0-1.6c-4.2 0-9.6.6-13.2 1.4c-2.6.6-4.6-.4-5.2-2.2c-2.0 1.4-5.2 2.0-7.2.4c-.6-2.4.8-4.4 2.6-6.2c-1.8-.4-3.4-1.4-4.0-3.0c1.6-1.4 3.2-3.0 3.0-5.2z"/>
        <path class="cl-hair" d="M46.4 32.6c-.8-9.8 5.4-17.2 14.8-18.8c-6.4 3.6-10.4 10.6-10.8 19.8c-.2 2.6-2.6 4.4-4.4 5.2c1.4.4 2.8.4 3.8 0c-1.6 2.4-3.0 4.6-2.4 7.0c-1.6.4-3.2-.2-3.8-1.4c-.4-1.6.8-3.6 2.6-5.2c-1.6-.4-2.8-1.2-3.2-2.4c1.6-1.2 3.4-2.4 3.4-4.2z"/>`,

      face: `<path class="cl-skin cl-out" d="M60.6 46.2h5.2v3.4h-5.2z"/>
        <path class="cl-skin-d" d="M60.8 46.2h5v2.0q-2.5 1.1-5 0z"/>
        <path class="cl-skin cl-out" d="M48 27.8c1.2-8.8 9.5-12.6 17.5-12.2c9.2.5 14.8 6.2 15.2 14.4c.4 7.6-2 13.6-8.2 16.2c-4.6 2-11.4 2-16-.2c-5-2.4-8.2-6.6-8.5-11.8c-2.2-.2-3.2-1.8-3.1-3.8c.1-1.9 1.4-2.9 3.1-2.6z"/>
        <path class="cl-skin-d" d="M49.4 25.4q5-2.4 10.6-.8q5.8-2.0 11.6-.2q4.6-1.0 8.4 1.6l-.2 2.0q-4.6-2.0-9.2-.6q-5.4-1.8-10.6.4q-5.2-1.8-10.6.6z"/>
        <path class="cl-skin-d" d="M56.4 45.2q7.4 2.2 15.6-.4q5.4-2.2 7.2-8.0c.6 4.4-1.6 8.0-6.8 10.0c-4.6 1.8-11.2 1.8-16-1.6z"/>
        <ellipse class="cl-blush" cx="54.8" cy="40.0" rx="3.1" ry="1.45"/>
        <ellipse class="cl-blush" cx="76.0" cy="39.8" rx="2.6" ry="1.35"/>`,

      expr: {
        open: eyeSet({
          ly: 34.6, ry: 34.6, h: 4.2,
          lid: "M52.8 33.9c.9-3.0 3.3-4.3 6.2-3.9c1.5.2 2.6 1.0 3.2 2.0c-1.0-.4-2.2-.7-3.6-.7c-2.2 0-3.9 1.0-4.9 2.9c-.4.4-.8.3-.9-.3z" +
            "M68.2 32.0c.7-1.0 1.8-1.8 3.3-2.0c2.7-.4 5.0 1.0 5.9 3.9c-.1.6-.6.6-.9.2c-1.0-1.7-2.6-2.8-4.5-2.8c-1.4 0-2.6.2-3.8.7z",
          brow: "M54.2 28.2q3.6-1.3 7.2.4M68.8 28.6q3.4-1.5 6.8-.2",
          mouth: `<path class="cl-mouth" d="M63.8 41.8q1.8 1.5 3.6-.1"/>`
        }),
        blink: `<path class="cl-lash" d="M53.6 35.0q4.2 2.6 8.2.2q-4.0 1.2-8.2-.2zM68.4 35.2q3.8 2.4 7.8-.2q-4.0 1.2-7.8.2z"/>
          <path class="cl-brow" d="M54.2 28.4q3.6-1.2 7.2.4M68.8 28.7q3.4-1.4 6.8-.2"/>
          <path class="cl-mouth" d="M63.8 41.8q1.8 1.5 3.6-.1"/>`,
        focus: eyeSet({
          ly: 35.4, ry: 35.4, h: 3.4, pupilDy: 0.35,
          lid: "M53.0 34.2c1.2-1.6 3.4-2.2 6.0-1.9c1.4.2 2.5.7 3.2 1.5c-1.0-.2-2.3-.4-3.6-.4c-2.0 0-3.7.5-4.9 1.5z" +
            "M68.3 33.8c.7-.8 1.9-1.3 3.3-1.5c2.4-.3 4.5.3 5.6 1.9l-.7.7c-1.1-.9-2.6-1.4-4.5-1.4c-1.3 0-2.5.1-3.7.3z",
          brow: "M54.4 30.4q3.5-.4 7.2.6M68.6 31.0q3.5-1.0 7.0-.6",
          mouth: `<path class="cl-mouth" d="M64.3 42.2q1.4.4 2.8 0"/>`
        }),
        sad: eyeSet({
          ly: 35.5, ry: 35.5, h: 3.6, sad: true,
          lid: "M53.0 35.2c1.1-2.0 3.4-2.8 6.2-2.5c1.3.2 2.3.7 3.0 1.4c-1.0-.2-2.2-.3-3.5-.2c-2.0.1-3.6.9-4.8 2.2z" +
            "M68.3 34.1c.7-.7 1.8-1.2 3.1-1.4c2.6-.3 4.8.6 5.8 2.5l-.8.7c-1.1-1.2-2.7-1.9-4.6-2.0c-1.3-.1-2.4 0-3.5.2z",
          brow: "",
          mouth: `<path class="cl-mouth" d="M63.8 42.9q1.8-1.4 3.6 0"/>`
        }),
        happy: eyeSet({
          ly: 34.4, ry: 34.4, h: 4.15, happy: true, pupilDy: -0.1,
          lid: "M53.0 33.5c1.0-2.9 3.4-4.4 6.2-4.0c1.5.2 2.6 1.0 3.2 2.2c-1.1-.7-2.4-1.1-3.8-1.1c-2.1 0-3.8 1.0-4.9 3.0z" +
            "M68.2 31.7c.7-1.2 1.8-2.0 3.3-2.2c2.6-.4 4.9 1.1 5.7 4.0l-.8.2c-.9-1.9-2.6-3.0-4.6-3.0c-1.4 0-2.6.4-3.6 1.0z",
          brow: "M54.2 27.8q3.6-1.7 7.2.2M68.8 28.0q3.4-1.9 6.8 0",
          mouth: `<path class="cl-mouth cl-mouth-fill" d="M63.0 41.1q2.6 2.8 5.2 0q-2.6.6-5.2 0z"/>`
        })
      },

      hairFront: `
        <!-- 다발 사이 안쪽 그림자 -->
        <path class="cl-hair-d" d="M50.4 23.2q2.6 4.6 4.4 5.8q1.8-2.0 3.2-4.4q1.8 2.8 3.6 4.2q2.0-2.2 3.6-4.4q2.0 3.0 4.0 4.6q1.8-2.0 3.2-4.2q1.8 2.6 3.6 4.2q1.6-2.6 2.4-5.8z"/>
        <!-- 앞머리 본체: 끝이 뾰족한 다발 5개(눈 위는 시원하게 열고, 바깥 윤곽은 층진 다발 형태) -->
        <path fill="url(#cl-hair-g-$U)" class="cl-out" d="M46.4 30.8c-.6-13.2 7.8-18.2 17.8-18.2c10.2 0 17.4 5.2 17.8 17.0c-1.3-1.8-2.5-3.2-3.8-4.2c-.3 2.4-1.0 4.4-2.2 5.8c-.9-1.8-1.7-3.8-2.4-5.4c-1.1 2.0-2.4 3.8-4.0 4.6c-.6-1.8-1.2-4.0-1.5-5.8c-1.4 2.8-3.2 5.2-5.2 6.2c-.8-1.8-1.1-4.0-1.0-5.8c-1.6 2.0-3.4 3.8-5.4 4.6c-.6-1.6-.8-3.6-.3-5.4c-1.7 2.0-3.3 4.0-5.0 5.2c-.8-1.2-1.3-2.2-1.7-3.0c-.9 1.6-1.7 3.0-3.1 4.4z"/>
        <!-- 윤기 곡선 1개 -->
        <path class="cl-shine" d="M53.2 20.2q5.4-3.2 10.6-1.4q5.2-2.0 10.4.6"/>
        <!-- 흔들리는 앞쪽(왼쪽) 웨이브 옆머리 다발: 뺨 옆에서 잘록해졌다가 끝이 바깥으로 톡 말리는 S컬 -->
        ${aiRig.sway(47.4, 27.5, `
          <path fill="url(#cl-hair-g-$U)" class="cl-out" d="M49.0 25.0c-2.6 2.2-4.4 5.4-4.2 8.8c-1.4 1.6-2.0 3.6-1.4 5.6c.4 1.2 1.0 2.0 1.4 2.6c-1.8 1.6-3.4 3.2-3.4 5.6c2.0 1.0 4.6.4 6.2-1.2c.6 1.2 1.6 1.8 2.8 1.4c.6-2.0-.4-4.2-.8-6.6c-.4-2.8.8-5.8 1.6-8.4c.4-2.6.8-5.2-.2-7.8z"/>
        `)}
        <!-- 흔들리는 뒤쪽(오른쪽) 웨이브 옆머리 다발: 바깥으로 톡 말리는 S컬 + 잔머리 -->
        ${aiRig.sway(80.0, 27.0, `
          <path fill="url(#cl-hair-g-$U)" class="cl-out" d="M79.0 24.6c2.8 2.2 4.4 5.4 4.2 8.8c1.4 1.6 2.0 3.6 1.4 5.6c-.4 1.2-1.0 2.0-1.4 2.6c1.8 1.4 3.4 3.0 3.4 5.4c-2.0 1.0-4.4.4-6.0-1.2c-.6 1.2-1.6 1.8-2.6 1.4c-.6-2.0.4-4.2.8-6.6c.4-2.8-.8-5.6-1.6-8.2c-.4-2.6-.6-5.2.8-7.8z"/>
        `)}
        <!-- 정수리 삐침 1가닥 -->
        <path fill="url(#cl-hair-g-$U)" class="cl-o" d="M70.0 14.8c1.4-3.6 4.4-5.4 6.8-5.2c-2.2 1.4-3.4 3.4-4.0 5.8z"/>
        <!-- 유지할 표지: 테라코타 베레모 + 그림자 1단 + 금색 펜촉 핀 -->
        <g transform="rotate(-10 58.5 15.6)">
          <path class="cl-acc cl-out" d="M43.2 16.4c0-4.0 7.0-6.8 15.4-6.8s15.2 2.8 15.2 6.8c0 2.6-4.2 4.6-15.2 4.6s-15.4-2.0-15.4-4.6z"/>
          <path class="cl-acc-d" d="M44.8 17.4c3.8 2.2 11.2 2.8 18.4 2.0c5.2-.6 9.2-2.0 10.2-4.0c.6 1.2.4 2.4-1.2 3.6c-2.8 1.6-8.0 2.2-13.6 2.2c-6.6 0-12.0-1.2-13.8-3.8z"/>
          <path class="cl-o" fill="none" d="M45.6 19.0q13.0 2.4 26.0 0"/>
          <path class="cl-acc-d cl-o" d="M57.4 9.7q.7-2.0 2.2-1.8q-.5 1.1-.4 1.9z"/>
        </g>
        <g transform="translate(68.2 12.2) rotate(12)">
          <path class="cl-nib cl-o" d="M-2.0 -2.8h4.0l-.3 4.1-1.7 3.0-1.7-3.0z"/>
        </g>`,

      exprTop: {
        sad: `<path class="cl-brow" d="M54.0 29.2q3.5-.5 6.6-2.2M69.2 27.0q3.1 1.7 6.6 2.2"/>`
      },

      torso: `
        <!-- 남색 주름 치마: 넓적다리 위쪽(y=64~73.8)을 덮는다 -->
        <path class="cl-bot cl-out" d="M53.6 63.8h17.2l4.4 9.2q-3.2 1.2-6.2.4q-3.4 1.2-6.8.2q-3.4 1-6.8.2q-3 .8-6-.4z"/>
        <path class="cl-bot-d" d="M64.8 64.2h5.8l4.2 8.6q-2.8 1-5.4.3l-2.6-8.9z"/>
        <path class="cl-bot-d" d="M55.6 66l-1.4 7.4l2.2.2l.4-7.6zM62.6 66l.4 7.6l2-.2l-1.2-7.4z"/>
        <!-- 크림색 니트 가디건 본체 -->
        <path class="cl-cloth cl-out" d="M53.2 50.0q9.0-2.2 18.0 0l1.6 15.2q-10.6 2.0-21.2 0z"/>
        <!-- 가디건 오른쪽 아래 그림자 1단 -->
        <path class="cl-cloth-d" d="M66.2 50.6l4.6.4l1.6 13.8q-3.6.8-7.4.9c1.2-4.8 1.6-10 1.2-15.1z"/>
        <!-- 가디건 아래 니트 시보리 띠 -->
        <path class="cl-cloth-d" d="M51.8 63.2q10.4 1.8 20.8 0l.2 2.0q-10.6 2.0-21.2 0z"/>
        <path class="cl-o" fill="none" d="M51.8 63.2q10.4 1.8 20.8 0"/>
        <!-- 셔츠 V넥 안쪽 + 옷깃 + 작은 테라코타 리본 -->
        <path class="cl-shirt cl-o" d="M57.4 49.4h9.6l-4.8 7.8z"/>
        <path class="cl-shirt-d" d="M63.4 49.6h3.4l-4.6 7.4z"/>
        <path class="cl-shirt cl-o" d="M56.2 49.2q3.2-.6 6.0 1.8q-2.2 2.2-5.4 2.0q-1.2-1.8-.6-3.8z"/>
        <path class="cl-shirt cl-o" d="M68.2 49.2q-3.2-.6-6.0 1.8q2.2 2.2 5.4 2.0q1.2-1.8.6-3.8z"/>
        <path class="cl-acc cl-o" d="M60.2 52.0l2.0 1.0l2.0-1.0l.3 2.0l-2.3-.7l-2.3.7z"/>
        <!-- 가디건 V넥 앞여밈 선 + 단추 3개 + 왼쪽 주머니 -->
        <path class="cl-o" fill="none" d="M57.6 50.6l4.6 6.8v7.8M66.8 50.6l-4.6 6.8"/>
        <circle class="cl-hair" cx="63.6" cy="58.4" r=".9"/>
        <circle class="cl-hair" cx="63.6" cy="60.9" r=".9"/>
        <circle class="cl-hair" cx="63.6" cy="63.3" r=".9"/>
        <path class="cl-cloth-d cl-o" d="M54.0 59.0h4.6v3.4q-2.3.8-4.6 0z"/>`,

      armUpperNear: armUpper(54, "cl-cloth", "cl-cloth-d", true),
      armLowerNear: armLower(54, "cl-cloth", "cl-cloth-d", "cl-skin", "cl-skin-d", true),
      armUpperFar: armUpper(70.3, "cl-cloth-d", "cl-cloth-d", false),
      armLowerFar: armLower(70.3, "cl-cloth-d", "cl-cloth-d", "cl-skin-d", "cl-skin-d", false),
      legUpperNear: legUpper(57.7, "cl-skin", "cl-skin-d", true),
      legLowerNear: legLower(57.7, "cl-skin", "cl-shirt", "cl-hair", "cl-hair-d", true),
      legUpperFar: legUpper(66, "cl-skin-d", "cl-skin-d", false),
      legLowerFar: legLower(66, "cl-skin-d", "cl-shirt-d", "cl-hair-d", "cl-line", false),

      idleProp: `<g transform="translate(54 68) rotate(94)">
        <g transform="translate(.4 -1.0) rotate(10)">
          <rect class="cl-acc-d cl-o" x="-5.2" y="-6.2" width="2.2" height="12.4" rx=".8"/>
          <rect class="cl-acc cl-out" x="-3.4" y="-6.2" width="8.8" height="12.4" rx="1.0"/>
          <rect class="cl-shirt cl-o" x="4.2" y="-5.6" width="1.8" height="11.2" rx=".4"/>
          <path class="cl-acc-d" d="M-3.0 3.6h7.4v2.2h-7.4z"/>
          <path class="cl-nib" d="M1.2 5.6l.6 2.8-1.0-.7-1.0.7.6-2.8z"/>
        </g>
      </g>`,

      writePad: `<g transform="translate(70.4 57.5) rotate(10)">
        <rect class="cl-acc-d cl-o" x="2.8" y="-5.8" width="2.4" height="11.6" rx=".8"/>
        <rect class="cl-shirt cl-o" x="-.7" y="-5.8" width="4.1" height="11.6" rx=".5"/>
        <path class="cl-nib" d="M1.2 5.6l.4 2.1-.7-.5-.7.5.4-2.1z"/>
      </g>`,
      writePen: `<path class="cl-acc cl-o" d="M55.2 68q2.4 3.4 5.4 2.6q-1.4-2.5-5.4-2.6z"/>
        <path class="cl-hair cl-o" d="M51.4 67.2h5.2q.8.8 0 1.6h-5.2z"/>
        <path class="cl-nib cl-o" d="M49 68l2.8-1v2z"/>`,

      propBack: `<path class="cl-wood-d cl-o" d="M46.2 80.6h1.7l-1.4 4.7h-1.7z"/><path class="cl-wood-d cl-o" d="M60.8 80.6h1.7l1.4 4.7h-1.7z"/>
        <path class="cl-o" fill="none" d="M46.4 83.3h16"/>
        <path class="cl-wood cl-out" d="M42.2 63q0-3.8 3.3-3.8t3.3 3.8v16.2h-6.6z"/><path class="cl-wood-d" d="M43.9 63.6q0-2 1.6-2t1.6 2v9.6h-3.2z"/>
        <path class="cl-wood cl-out" d="M44.6 78.9h20.2q1 0 1 .9t-1 .9H44.6q-1 0-1-.9t1-.9z"/>`,

      propFront: `<path class="cl-wood-d cl-out" d="M83.4 76.6h3v7h-3z"/><path class="cl-wood cl-out" d="M77 85.3q.2-1.9 2.2-1.9h11.4q2 0 2.2 1.9z"/>
        <path class="cl-wood cl-out" d="M57.6 74.4h43.2q1.2 0 1.2 1.1t-1.2 1.1H57.6q-1.2 0-1.2-1.1t1.2-1.1z"/><path class="cl-wood-d" d="M58 75.9h42.4v.5H58z"/>`,

      laptop: `<path class="cl-lt-d cl-out" d="M59.6 73.4H91.4V74.4H59.6z"/>
        <path class="cl-lt cl-out" d="M59.6 73.4L63.6 71.2H94.6L91.4 73.4z"/>
        <path class="cl-lt-d cl-out" d="M81 71.4h13.6l5.6-16.8h-13.6z"/><path class="cl-scr" d="M82.87 70h10.8l4.67-14h-10.8z"/>
        <path class="cl-ln-a cl-ln-1" d="M87.4 59.2h6.8"/><path class="cl-ln-b cl-ln-2" d="M86.1 63.2h5.2"/>
        <path class="cl-ln-a cl-ln-3" d="M84.8 67.2h7.0"/>`,

      teaProp: `<path class="cl-stem" d="M95 69.8q-.3-2.8.1-5.6"/><path class="cl-leaf cl-o" d="M95 67.8q-2.7-.3-3.1-2.5q2.6-.1 3.1 2.5z"/>
        <circle class="cl-petal cl-o" cx="95.1" cy="63.4" r="1.8"/><circle class="cl-nib" cx="95.1" cy="63.4" r=".7"/>
        <path class="cl-acc cl-out" d="M93.2 74.4q-1.3-2.8.2-4.8h3.2q1.5 2-.2 4.8z"/>`,

      fxType: `<path class="cl-glow" d="M83.17 70L87.83 56L74 58.5L72.6 70z"/>
        <path class="cl-tap cl-tap-a" d="M68.2 69.4l-1.4-2M70.6 68.8v-2.2"/>
        <path class="cl-tap cl-tap-b" d="M74.4 68.8v-2.2M76.8 69.4l1.4-2"/>`,

      fxSad: `<g class="cl-cloud-g">
        <path class="cl-cloud cl-o" d="M90.5 13C88.3 13 87.2 11.4 87.8 9.4C88.4 7.6 90.2 6.8 92 7.1C93 4.2 96.4 3 99.2 4.2C101.2 5 102.2 6.8 102.2 8.4C104.2 8.6 105.6 10 105.2 11.8C104.9 12.7 103.8 13 102.4 13Z"/>
        <path class="cl-drop" d="M92 15v3.4"/>
        <path class="cl-drop cl-d2" d="M96.5 15v3.4"/>
        <path class="cl-drop cl-d3" d="M101 15v3.4"/>
      </g>`
    }
  });
})();
