(function () {
  "use strict";
  const { pet } = window.ADesk;

  const W = 2600, H = 44;
  const X = (r) => W - r;
  let seed = 23;
  const rand = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
  const n = (v) => Math.round(v * 100) / 100;
  const quad = (a, c, b, t) => (1 - t) * (1 - t) * a + 2 * (1 - t) * t * c + t * t * b;
  const dot = (x, y, r) => `M${n(x - r)} ${n(y)}a${n(r)} ${n(r)} 0 1 0 ${n(2 * r)} 0a${n(r)} ${n(r)} 0 1 0 ${n(-2 * r)} 0`;

  const bulbs = [[], [], [], []];
  let bulbCount = 0;
  const addBulb = (x, y, r) => bulbs[bulbCount++ % 4].push(dot(x, y, r));
  const icicles = [], icicleLights = [];
  const glints = [[], []];

  const ridge = [[-10, 41], [110, 41], [118, 40.6], [152, 31.4], [244, 31.2], [264, 38.5], [300, 41.2],
    [420, 40.8], [468, 33], [500, 26.8], [566, 26.4], [604, 33.5], [642, 40.6], [800, 40.6], [838, 34],
    [868, 33.2], [960, 33.6], [998, 40], [1100, 38], [1180, 33], [1262, 35.5], [1360, 40.2], [1450, 34.5],
    [1530, 29.5], [1600, 30.5], [1690, 39], [1800, 40.2], [1900, 35.5], [2000, 31], [2100, 36.5], [2200, 40.4],
    [2320, 34.5], [2420, 31.5], [2520, 37.5], [2610, 40]].map(([r, y]) => [X(r), y]).sort((a, b) => a[0] - b[0]);
  function ridgeY(x) {
    for (let i = 1; i < ridge.length; i++) {
      const [x0, y0] = ridge[i - 1], [x1, y1] = ridge[i];
      if (x <= x1) {
        const t = (x - x0) / (x1 - x0 || 1);
        return y0 + (y1 - y0) * (1 - Math.cos(t * Math.PI)) / 2;
      }
    }
    return ridge[ridge.length - 1][1];
  }
  const frontY = (x) => 42.6 + Math.sin(x / 31) * 0.45 + Math.sin(x / 11.3) * 0.2 - 1.3 * Math.exp(-(((x - X(20)) / 14) ** 2));
  function groundPath(fn, cls, fill) {
    let d = "M-10 47";
    for (let x = -10; x <= W + 10; x += 3) d += `L${x} ${n(fn(x))}`;
    return `<path class="${cls}"${fill ? ` fill="${fill}"` : ""} d="${d}L${W + 10} 47Z"/>`;
  }

  function cabin(rLeft, base, s, opt = {}) {
    const { mirror = false, ground = base, flicker = false, hero = false } = opt;
    const left = X(rLeft);
    const ox = mirror ? left + 46 * s - 2 * s : left + 2 * s;
    const sx = mirror ? -s : s;
    const g = (lx, ly) => [ox + lx * sx, base + ly * s];
    const ends = [];
    for (let k = 0; k < 5; k++) {
      const y = n(-1.2 - k * 2.4);
      ends.push(`<circle cx="-0.5" cy="${y}" r="1.1"/><circle cx="22.2" cy="${y}" r="1.1"/><circle cx="42.4" cy="${y}" r="1.1"/>`);
    }
    const depth = (ground - base) / s;
    const posts = depth > 1.5
      ? `<path class="pet-winter-deck-dark" d="M-2.6 1.4h1.7V${n(depth)}h-1.7ZM10.2 1.4h1.5V${n(depth)}h-1.5ZM21 1.4h1.7V${n(depth)}h-1.7ZM32 1.4h1.5V${n(depth)}h-1.5ZM41.4 1.4h1.7V${n(depth)}h-1.7Z"/>
         <path class="pet-winter-deck-line" d="M-1 ${n(Math.min(depth, 3))}L10.2 ${n(depth - 0.5)}M22.6 ${n(Math.min(depth, 3))}L32 ${n(depth - 0.5)}"/>`
      : "";
    const steps = hero
      ? `<path class="pet-winter-deck" d="M-9 1.2h5.4v1.5h-5.4ZM-12.6 3h5.4v1.5h-5.4Z"/><path class="pet-winter-snow-line" d="M-8.8 1.1h4.8M-12.4 2.9h4.8"/>`
      : "";
    const sign = hero
      ? `<path class="pet-winter-deck-dark" d="M38.4 -12.3h.4v1.2h-.4ZM41 -12.3h.4v1.2h-.4Z"/><ellipse class="pet-winter-sign" cx="39.9" cy="-9.7" rx="2.6" ry="1.6"/>`
      : "";
    for (const [a, b, skip] of [[[-1.6, -10.4], [11, -26.4], false], [[11, -26.4], [23.6, -10.4], true]]) {
      const count = 9;
      for (let i = skip ? 1 : 0; i <= count; i++) {
        const t = i / count;
        const [x, y] = g(a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t);
        addBulb(x, y, Math.max(0.5, 0.6 * s));
      }
    }
    for (let lx = 26.5, i = 0; lx < 44; lx += 1.7, i++) {
      const ly = -9.9 - (lx - 25.8) / 18.4;
      const [x, y] = g(lx, ly);
      const len = (i % 3 === 1 ? 2.8 : i % 2 ? 1.3 : 2) * s;
      icicles.push(`M${n(x - 0.35 * s)} ${n(y)}L${n(x)} ${n(y + len)}L${n(x + 0.35 * s)} ${n(y)}Z`);
      if (i % 2 === 0) icicleLights.push(dot(x, y + 0.5 * s, 0.5 * s));
    }
    const glow = `url(#pet-winter-__ID__-glow)`;
    return `
      <g transform="translate(${n(ox)} ${base}) scale(${n(sx)} ${s})">
        <ellipse class="pet-winter-halo${hero ? " pet-winter-breathe" : ""}" fill="${glow}" cx="16" cy="-12" rx="30" ry="21"/>
        ${posts}
        <path class="pet-winter-log-side" d="M22 -12 42 -13V0H22Z"/>
        <path class="pet-winter-log-line" d="M22 -1.2H42M22 -3.6H42M22 -6H42M22 -8.4H42M22 -10.8H42"/>
        <path class="pet-winter-frame-fill" d="M27.4 -10.1h9.2v6h-9.2Z"/>
        <path class="pet-winter-glass" d="M28 -9.6h8v5h-8Z"/>
        <path class="pet-winter-glass-core" d="M28.5 -9.1h3.1v4h-3.1Z"/>
        <path class="pet-winter-frame" d="M32 -9.6v5M28 -7.1h8"/>
        ${sign}
        <path class="pet-winter-log" d="M0 -12 11 -26 22 -12V0H0Z"/>
        <path class="pet-winter-log-line" d="M0 -1.2H22M0 -3.6H22M0 -6H22M0 -8.4H22M0 -10.8H22M3 -15.2 11 -24.6 19 -15.2"/>
        <path class="pet-winter-log-dark" d="M-0.6 -13.1h23.2v1.4h-23.2Z"/>
        <path class="pet-winter-frame-fill" d="M11 -24.4 4.6 -14.2h12.8Z"/>
        <path class="pet-winter-glass" d="M10.6 -22.6V-15H6.1Z"/>
        <path class="pet-winter-glass-core${flicker ? " pet-winter-flicker" : ""}" d="M11.4 -22.6V-15h4.5ZM10.3 -9.8h2.4v4h-2.4ZM15 -9.8h4.8v3h-4.8Z"/>
        <path class="pet-winter-frame-fill" d="M1.2 -11h8.2v8.6H1.2ZM13.8 -11h7.2v8.6h-7.2Z"/>
        <path class="pet-winter-glass" d="M1.8 -10.4h7v7.4h-7ZM14.4 -10.4h6v7.4h-6Z"/>
        <path class="pet-winter-glass-core" d="M5.6 -10h2.8v3h-2.8Z"/>
        <path class="pet-winter-frame" d="M5.3 -10.4v7.4M1.8 -6.7h7M17.4 -10.4v7.4M14.4 -6.7h6"/>
        <path class="pet-winter-log-dark" d="M9.6 -10.6h3.8V0H9.6Z"/>
        <path class="pet-winter-glass-core" d="M10.3 -9.8h2.4v3.8h-2.4Z"/>
        <ellipse class="pet-winter-front-glow" fill="${glow}" cx="11" cy="-8" rx="13" ry="9"/>
        <g class="pet-winter-log-end">${ends.join("")}</g>
        <path class="pet-winter-roof" d="M11 -28 31 -29.5 44.6 -13 24.6 -11.4Z"/>
        <path class="pet-winter-roof-dark" d="M24.6 -11.4 44.6 -13 44.8 -12.2 24.8 -10.6Z"/>
        <path class="pet-winter-snow" d="M10.4 -30.4 31 -31.9C38.6 -25 44.6 -17.6 46.4 -12.8Q46.4 -10.9 44.4 -10.9L25.8 -9.8Q24.1 -9.8 24.2 -11.6Z"/>
        <path class="pet-winter-snow-shade" d="M25.8 -9.8 44.4 -10.9Q46.4 -10.9 46.4 -12.8L45.4 -12.1 25.4 -11.2Z"/>
        <path class="pet-winter-snow-hi" d="M12.4 -30.2 30.6 -31.3C35.6 -26.8 39.4 -22.4 41.6 -19.2 34 -20.6 27 -20 22.6 -19.6Z"/>
        <path class="pet-winter-board" d="M-2.6 -11.4 11 -27.9 24.6 -11.4"/>
        <path class="pet-winter-snow-line" d="M-3.4 -12.6 10.6 -29.6"/>
        <path class="pet-winter-deck" d="M-4 0h52v1.6h-52Z"/>
        <path class="pet-winter-snow-line" d="M-4.4 -0.2H48.4"/>
        ${steps}
        <ellipse class="pet-winter-spill" fill="${glow}" cx="11" cy="3" rx="19" ry="3.8"/>
      </g>`;
  }

  function fir(r, h, base = ridgeY(X(r)) + 0.6) {
    const cx = X(r);
    let out = `<path class="pet-winter-deck-dark" d="M${n(cx - 0.6)} ${n(base - 2.2)}h1.2v2.4h-1.2Z"/>`;
    for (let i = 0; i < 3; i++) {
      const top = base - h + i * h * 0.27;
      const bot = top + h * 0.44;
      const hw = (i + 1) * h * 0.11 + 1.2;
      out += `<path class="pet-winter-fir" d="M${n(cx)} ${n(top)}L${n(cx - hw)} ${n(bot)}H${n(cx + hw)}Z"/>`;
      out += `<path class="pet-winter-fir-dark" d="M${n(cx)} ${n(top)}L${n(cx + hw)} ${n(bot)}H${n(cx + hw * 0.2)}Z"/>`;
      out += `<path class="pet-winter-snow" d="M${n(cx)} ${n(top - 0.4)}L${n(cx - hw * 0.85)} ${n(bot - 1.1)}Q${n(cx - hw * 0.45)} ${n(bot - 0.2)} ${n(cx - hw * 0.1)} ${n(bot - 1.5)}Q${n(cx + hw * 0.35)} ${n(bot - 0.5)} ${n(cx + hw * 0.8)} ${n(bot - 1.4)}Z"/>`;
    }
    return out;
  }

  function trunk(r, w, birch) {
    const x = X(r);
    const dx = (rand() - 0.5) * 2.4;
    const at = (y) => x + dx * (45 - y) / 46;
    const kind = birch ? "birch" : "trunk";
    let branch = "", snow = "", marks = "";
    const p = rand();
    const count = p < 0.3 ? 0 : p < 0.8 ? 1 : 2;
    let dir = rand() > 0.5 ? 1 : -1;
    for (let i = 0; i < count; i++, dir = -dir) {
      const y = 6 + rand() * 16;
      const len = 4 + rand() * 6;
      const x0 = at(y), x1 = x0 + dir * len * 0.62, y1 = y - len * (0.85 + rand() * 0.4);
      const cx = x0 + dir * len * 0.5, cy = y - len * 0.3;
      branch += `M${n(x0)} ${n(y)}Q${n(cx)} ${n(cy)} ${n(x1)} ${n(y1)}`;
      if (len > 7) branch += `M${n(quad(x0, cx, x1, 0.5))} ${n(quad(y, cy, y1, 0.5))}l${n(dir * 1.8)} ${n(-1.6)}`;
      snow += `M${n(quad(x0, cx, x1, 0.12))} ${n(quad(y, cy, y1, 0.12) - 0.55)}Q${n(cx)} ${n(cy - 0.55)} ${n(quad(x0, cx, x1, 0.6))} ${n(quad(y, cy, y1, 0.6) - 0.55)}`;
    }
    if (birch) {
      for (let y = 4 + rand() * 4; y < 42; y += 3 + rand() * 5) {
        marks += `M${n(at(y) - w * 0.42)} ${n(y)}h${n(w * (0.35 + rand() * 0.3))}`;
      }
    }
    const side = rand() > 0.5 ? -1 : 1;
    const y0 = 6 + rand() * 10;
    return `
      <path class="pet-winter-${kind}-branch" d="${branch}"/>
      <path class="pet-winter-${kind}" d="M${n(x - w / 2)} 46H${n(x + w / 2)}L${n(x + dx + w * 0.3)} -2H${n(x + dx - w * 0.3)}Z"/>
      <path class="pet-winter-${kind}-shade" d="M${n(x + w * 0.1)} 46H${n(x + w / 2)}L${n(x + dx + w * 0.3)} -2H${n(x + dx + w * 0.05)}Z"/>
      ${marks ? `<path class="pet-winter-birch-mark" d="${marks}"/>` : ""}
      <path class="pet-winter-snow-line pet-winter-thin" d="${snow}M${n(at(y0) + side * w * 0.36)} ${n(y0)}L${n(at(y0 + 14) + side * w * 0.4)} ${n(y0 + 14)}"/>`;
  }

  function rail(points) {
    let posts = "", caps = "", rope = "";
    points.forEach(([r, base], i) => {
      const x = X(r);
      posts += `M${n(x - 0.9)} ${n(base - 5)}h1.8V${n(base + 1)}h-1.8Z`;
      caps += `<ellipse class="pet-winter-snow" cx="${n(x)}" cy="${n(base - 5.1)}" rx="1.3" ry="0.75"/>`;
      if (i === 0) return;
      const [pr, pb] = points[i - 1];
      const x0 = X(pr), y0 = pb - 3.8, x1 = x, y1 = base - 3.8;
      const cx = (x0 + x1) / 2, cy = (y0 + y1) / 2 + 2.2;
      rope += `M${n(x0)} ${n(y0)}Q${n(cx)} ${n(cy)} ${n(x1)} ${n(y1)}`;
      const lights = Math.max(2, Math.round(Math.abs(x1 - x0) / 5));
      for (let k = 1; k < lights; k++) {
        const t = k / lights;
        addBulb(quad(x0, cx, x1, t), quad(y0, cy, y1, t) + 0.5, 0.55);
      }
    });
    return `<path class="pet-winter-rope" d="${rope}"/><path class="pet-winter-post" d="${posts}"/>${caps}`;
  }

  function stairs(r0, y0, count, tread, rise, dir = 1) {
    let wood = "", snow = "", rails = [];
    for (let i = 0; i < count; i++) {
      const low = dir === 1 ? r0 + i * tread : r0 - (i + 1) * tread;
      const xr = X(low), top = y0 - (i + 1) * rise;
      wood += `M${n(xr - tread)} ${n(top)}h${n(tread)}v${n(rise + 0.8)}h${n(-tread)}Z`;
      snow += `M${n(xr - tread + 0.4)} ${n(top - 0.1)}h${n(tread - 1.2)}`;
      if (i % 2 === 0) rails.push([low + tread * 0.5, top + 0.2]);
    }
    rails.push([r0 + dir * count * tread, y0 - count * rise]);
    return { markup: `<path class="pet-winter-deck-dark" d="${wood}"/><path class="pet-winter-snow-line" d="${snow}"/>`, rails };
  }

  function bridge(r0, y0, r1, y1) {
    const x0 = X(r0), x1 = X(r1);
    let posts = "";
    const pts = [];
    for (let k = 0; k <= 6; k++) {
      const t = k / 6, x = x0 + (x1 - x0) * t, y = y0 + (y1 - y0) * t;
      if (k > 0 && k < 6) posts += `M${n(x - 0.7)} ${n(y + 1.4)}h1.4V${n(ridgeY(x) + 1)}h-1.4Z`;
      if (k % 2 === 0) pts.push([W - x, y]);
    }
    return `<path class="pet-winter-deck-dark" d="${posts}"/>
      <path class="pet-winter-deck" d="M${n(x0)} ${n(y0)}L${n(x1)} ${n(y1)}v1.6L${n(x0)} ${n(y0 + 1.6)}Z"/>
      <path class="pet-winter-snow-line" d="M${n(x0)} ${n(y0 - 0.2)}L${n(x1)} ${n(y1 - 0.2)}"/>
      ${rail(pts)}`;
  }

  function farForest() {
    let thin = "", thick = "", pines = "";
    for (let x = 2; x < W; x += 5 + rand() * 9) {
      const lean = (rand() - 0.5) * 2;
      const seg = `M${n(x)} 44L${n(x + lean)} -1`;
      if (rand() > 0.7) {
        thick += seg;
        const by = 4 + rand() * 12, dir = rand() > 0.5 ? 1 : -1;
        thin += `M${n(x + lean * 0.8)} ${n(by)}l${n(dir * (3 + rand() * 4))} ${n(-2 - rand() * 3)}`;
      } else thin += seg;
    }
    for (let x = 10; x < W; x += 18 + rand() * 40) {
      const h = 8 + rand() * 9, base = ridgeY(x) - 1.5 - rand() * 3, hw = h * 0.32;
      pines += `M${n(x)} ${n(base - h)}L${n(x - hw)} ${n(base)}H${n(x + hw)}Z`;
    }
    return `<path class="pet-winter-far pet-winter-far-thin" d="${thin}"/><path class="pet-winter-far" d="${thick}"/><path class="pet-winter-far-pine" d="${pines}"/>`;
  }

  function snowfall(id, layer, tile, count, rMin, rMax) {
    let flakes = "";
    for (let i = 0; i < count; i++) {
      flakes += `<circle cx="${n(rand() * tile)}" cy="${n(rand() * H)}" r="${n(rMin + rand() * (rMax - rMin))}"/>`;
    }
    return {
      def: `<pattern id="${id}-${layer}" width="${tile}" height="${H}" patternUnits="userSpaceOnUse"><g class="pet-winter-flake pet-winter-flake-${layer}">${flakes}</g></pattern>`,
      use: `<g class="pet-winter-sway pet-winter-sway-${layer}"><rect class="pet-winter-fall pet-winter-fall-${layer}" x="-10" y="-${H}" width="${W + 20}" height="${H * 2}" fill="url(#${id}-${layer})"/></g>`,
    };
  }

  function clump(r, y, dir, cls) {
    const x = X(r);
    return `<path class="pet-winter-trunk-branch" d="M${n(x - dir * 7)} ${n(y + 1.8)}Q${n(x - dir * 3)} ${n(y + 1)} ${n(x + dir * 2)} ${n(y)}"/>
      <path class="pet-winter-snow-line pet-winter-thin" d="M${n(x - dir * 6)} ${n(y + 1)}Q${n(x - dir * 3)} ${n(y + 0.3)} ${n(x)} ${n(y - 0.4)}"/>
      <g class="pet-winter-clump ${cls}"><ellipse class="pet-winter-snow" cx="${n(x)}" cy="${n(y - 1)}" rx="1.7" ry="1.1"/></g>`;
  }

  function buildMarkup() {
    const id = "pet-winter-__ID__";
    const far = farForest();
    const fall1 = snowfall(id, 1, 97, 7, 0.45, 0.7);
    const fall2 = snowfall(id, 2, 131, 6, 0.75, 1.05);
    const fall3 = snowfall(id, 3, 173, 4, 1.15, 1.55);

    const backTrees = [];
    for (const [r, w, b] of [[50, 2.6, true], [170, 3.2, false], [212, 2.4, true], [268, 3.4, false], [318, 2.6, true],
      [356, 3, false], [412, 3.6, false], [446, 2.4, true], [520, 3, false], [590, 2.6, true], [622, 3.2, false],
      [690, 2.4, true], [760, 3.4, false], [800, 2.6, true], [930, 3, false], [975, 2.4, true]]) {
      backTrees.push(trunk(r, w, b));
    }
    for (let r = 1010; r < W; r += 20 + rand() * 28) backTrees.push(trunk(r, 2.2 + rand() * 1.6, rand() > 0.55));
    const firs = [fir(30, 14, 42.4), fir(186, 13), fir(226, 10), fir(300, 15), fir(440, 12), fir(486, 11),
      fir(530, 9), fir(612, 14), fir(742, 16), fir(822, 12), fir(950, 13)];
    for (let r = 1030; r < W; r += 36 + rand() * 60) firs.push(fir(r, 9 + rand() * 10));

    const heroStairs = stairs(118, 40.9, 5, 6.8, 1.9);
    const hillStairs = stairs(642, 40.6, 7, 10.8, 2, -1);
    const cabins = [
      cabin(560, 26.6, 0.6, { ground: 27.6 }),
      cabin(906, 33.3, 0.68, { ground: 34.4, mirror: true }),
      cabin(236, 31.3, 0.8, { mirror: true, ground: 32.4 }),
      cabin(392, 35, 0.86, { ground: 41.4, flicker: true }),
      cabin(712, 40.2, 0.86, { mirror: true, ground: 41.6 }),
      cabin(110, 40, 1.18, { ground: 42.2, hero: true }),
    ];

    const railing = rail([[14, 43.6], [33, 43.8], [54, 43.8], [76, 43.6], [98, 43.8], [116, 43.4]])
      + rail(heroStairs.rails.concat([[176, 31.4], [200, 31.4]]))
      + rail(hillStairs.rails)
      + rail([[722, 43.6], [748, 43.8], [774, 43.6], [800, 43.8], [826, 43.6]]);

    const lx = X(120.4);
    const lantern = `<g class="pet-winter-lantern"><ellipse class="pet-winter-halo" fill="url(#${id}-glow)" cx="${lx}" cy="25" rx="7" ry="6"/>
      <path class="pet-winter-glass-core" d="M${lx - 0.75} 23.6h1.5v2.4h-1.5Z"/></g>
      <path class="pet-winter-deck-dark" d="M${X(123)} 21.6H${lx + 0.3}v1.3h-0.6v-0.7H${X(123)}Z"/>
      <path class="pet-winter-frame" d="M${lx - 1.2} 23.1h2.4v3.4h-2.4ZM${lx} 23.1v3.4"/>
      <ellipse class="pet-winter-snow" cx="${lx}" cy="23" rx="1.5" ry="0.55"/>`;
    const clumps = clump(116, 10, 1, "pet-winter-clump-a") + clump(352, 14, -1, "pet-winter-clump-b")
      + clump(616, 8, 1, "pet-winter-clump-c");

    const moon = `<g class="pet-winter-night">
        <circle class="pet-winter-moon-halo" fill="url(#${id}-moon)" cx="${X(268)}" cy="8" r="9"/>
        <path class="pet-winter-moon" d="M${X(266)} 4.4a3.6 3.6 0 1 0 2.8 5.9 3 3 0 0 1-2.8-5.9Z"/>
        <ellipse class="pet-winter-cloud" cx="${X(262)}" cy="10.4" rx="9" ry="1.6"/>
      </g>`;

    for (let x = 8; x < W; x += 9 + rand() * 22) {
      const y = frontY(x) + 0.8 + rand() * 1, s = 0.6 + rand() * 0.5;
      glints[Math.floor(rand() * 2)].push(`M${n(x)} ${n(y - s)}L${n(x + s * 0.3)} ${n(y)}L${n(x)} ${n(y + s)}L${n(x - s * 0.3)} ${n(y)}ZM${n(x - s)} ${n(y)}L${n(x)} ${n(y + s * 0.3)}L${n(x + s)} ${n(y)}L${n(x)} ${n(y - s * 0.3)}Z`);
    }

    const bulbMarkup = bulbs.map((list, i) => `<path class="pet-winter-bulb pet-winter-tw pet-winter-tw-${i}" d="${list.join("")}"/>`).join("");

    return `
      <svg class="pet-winter" width="${W}" height="${H}" viewBox="0 0 ${W} ${H}">
        <defs>
          <linearGradient id="${id}-sky" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0" class="pet-winter-sky-top"/><stop offset=".6" class="pet-winter-sky-mid"/><stop offset="1" class="pet-winter-sky-bottom"/>
          </linearGradient>
          <linearGradient id="${id}-ground" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0" class="pet-winter-ground-top"/><stop offset="1" class="pet-winter-ground-bottom"/>
          </linearGradient>
          <radialGradient id="${id}-glow">
            <stop offset="0" class="pet-winter-glow-in"/><stop offset=".45" class="pet-winter-glow-mid"/><stop offset="1" class="pet-winter-glow-out"/>
          </radialGradient>
          <radialGradient id="${id}-moon">
            <stop offset="0" class="pet-winter-moon-in"/><stop offset="1" class="pet-winter-moon-out"/>
          </radialGradient>
          ${fall1.def}${fall2.def}${fall3.def}
        </defs>
        <rect x="0" y="0" width="${W}" height="${H}" fill="url(#${id}-sky)"/>
        ${moon}
        ${far}
        <g class="pet-winter-mist-drift">
          <ellipse class="pet-winter-mist" cx="${X(320)}" cy="33" rx="160" ry="6"/>
          <ellipse class="pet-winter-mist" cx="${X(900)}" cy="31" rx="220" ry="7"/>
          <ellipse class="pet-winter-mist" cx="${X(1700)}" cy="32" rx="260" ry="6"/>
        </g>
        ${fall1.use}
        ${backTrees.join("")}
        ${groundPath(ridgeY, "pet-winter-ground-back")}
        ${heroStairs.markup}
        ${hillStairs.markup}
        ${firs.join("")}
        ${bridge(246, 31.4, 352, 34.9)}
        ${cabins.join("")}
        ${trunk(124, 3.4, false)}
        ${clumps}
        ${lantern}
        ${fall2.use}
        ${groundPath(frontY, "pet-winter-ground", `url(#${id}-ground)`)}
        <path class="pet-winter-glint pet-winter-glint-0" d="${glints[0].join("")}"/>
        <path class="pet-winter-glint pet-winter-glint-1" d="${glints[1].join("")}"/>
        ${railing}
        <path class="pet-winter-icicle" d="${icicles.join("")}"/>
        <path class="pet-winter-icicle-light" d="${icicleLights.join("")}"/>
        ${bulbMarkup}
        ${fall3.use}
      </svg>`;
  }

  pet.aiScene.add("winter", buildMarkup());
})();
