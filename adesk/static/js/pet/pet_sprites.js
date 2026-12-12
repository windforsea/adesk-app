(function () {
  "use strict";

  const { common, pet } = window.ADesk;
  const W = 64, H = 44, SCALE = 2, MOTION = 12, LINK = 110, WALK = 45;
  const WALK_SCALES = {
    white: [0.9907, 0.9863, 0.9991, 1.0001, 0.97, 1.0157, 1.0207, 0.9911, 1.0168, 1.0036, 1.0296, 0.9931],
    cream: [0.9888, 0.99, 1.0188, 0.9976, 0.9973, 1.0294, 1.0095, 0.9941, 0.9989, 1.0015, 0.9857, 0.9902]
  };
  const WALK_SCALES_X = {
    white: [1.0275, 1.0345, 1.0130, 0.9981, 0.9711, 0.9947, 1.0130, 0.9935, 0.9890, 0.9628, 1.0040, 1.0036],
    cream: [1.0031, 1.0097, 1.0043, 1.0043, 0.9864, 1.0081, 0.9989, 1.0012, 1.0020, 0.9812, 0.9974, 1.0043]
  };
  const WALK_OFFSETS_X = {
    white: [0.476, -0.059, 0.670, 0.365, 0.476, -0.323, -0.413, -0.205, -0.330, 0.288, -0.490, -0.455],
    cream: [0.113, -0.033, -0.019, 0.050, 0.168, -0.269, -0.227, -0.061, 0.161, 0.266, -0.019, -0.130]
  };
  const WALK_FRAME_MS = { cream: 50, white: 59 };
  const specs = {cream: [4, 3], white: [4, 3], "cream-motion": [8, 10], "white-motion": [8, 10]};
  const range = (start, count) => Array.from({length: count}, (_, i) => MOTION + start + i);
  const walk = Array.from({length: 12}, (_, i) => i);
  const frames = {walk, carry: walk, sit: range(2, 2), yawn: range(4, 6), groom: range(10, 8),
    sleep: range(24, 1), stretch: range(30, 6), pet: range(36, 6),
    celebrate: range(42, 4), surprise: range(46, 4), tap: range(50, 4), sad: range(54, 4),
    blink: range(64, 2), ear: range(66, 2), tail: range(68, 4), loaf: range(72, 3), look: range(75, 2), boop: range(77, 2)};
  const clips = {enter: [MOTION + 2, MOTION + 1, MOTION], leave: range(0, 3),
    sleepIn: range(18, 6), wake: range(25, 5)};
  frames.affection = frames.pet;
  const reactions = {...frames};
  const fallback = () => 0;
  const sheets = new Map(), listeners = new Set(), cache = new Map();
  let started = false;
  for (const [name, [cols, rows]] of Object.entries(specs))
    sheets.set(name, {name, cols, rows, image: null, ready: false, failed: false, missing: false, boxes: []});
  function load(name, source) {
    const sheet = sheets.get(name);
    sheet.name = name;
    if (!source) { sheet.missing = true; return; }
    if (!window.Image) return;
    common.loadImage(source).then(function (image) {
      const size = common.imageSize(image);
      sheet.image = image;
      sheet.ready = size.width > 0 && size.height > 0;
      if (sheet.ready) prepare(sheet);
    }, function () { sheet.failed = true; }).then(function () { listeners.forEach(fn => fn()); });
  }
  function ensureLoaded() {
    if (started) return;
    if (window.LOCAL_REQUIRE_BACKEND) {
      const api = window.pywebview?.api?.get_pet_art;
      if (!api) return;
      started = true;
      Promise.resolve(api()).then(art => {
        for (const name of Object.keys(specs)) load(name, art[name]);
      }).catch(() => { sheets.forEach(s => { s.failed = true; }); listeners.forEach(fn => fn()); });
    } else {
      started = true;
      for (const name of Object.keys(specs)) load(name, "./images/pets/" + name + ".png");
    }
  }
  function prepare(sheet) {
    const image = sheet.image, canvas = document.createElement('canvas');
    canvas.width = image.naturalWidth; canvas.height = image.naturalHeight;
    const ctx = canvas.getContext('2d'); ctx.drawImage(image, 0, 0);
    const pixels = ctx.getImageData(0, 0, canvas.width, canvas.height).data;
    sheet.tiles = []; sheet.boxes = []; sheet.regions = [];
    const cellW = canvas.width / sheet.cols, cellH = canvas.height / sheet.rows;
    for (let row = 0; row < sheet.rows; row++) for (let col = 0; col < sheet.cols; col++) {
      const left = col * cellW, top = row * cellH;
      const tile = document.createElement('canvas'); tile.width = cellW; tile.height = cellH;
      tile._petArt = sheet.name; tile._petFrame = row * sheet.cols + col;
      tile.getContext('2d').drawImage(image, left, top, cellW, cellH, 0, 0, cellW, cellH);
      sheet.tiles.push(tile); sheet.boxes.push([0, 0, cellW, cellH]);
      let minX = cellW, minY = cellH, maxX = -1, maxY = -1, area = 0;
      for (let y = 0; y < cellH; y++) for (let x = 0; x < cellW; x++) {
        if (pixels[((top + y) * canvas.width + left + x) * 4 + 3] < 32) continue;
        minX = Math.min(minX, x); minY = Math.min(minY, y); maxX = Math.max(maxX, x); maxY = Math.max(maxY, y); area++;
      }
      if (!area && !(sheet.name.endsWith('-motion') && row * sheet.cols + col === 79)) {
        sheet.ready = false; sheet.failed = true;
      }
      sheet.regions.push({left: left + minX, top: top + minY, width: maxX - minX + 1, height: maxY - minY + 1, area});
    }
  }
  function artName(kind) {
    const main = pet.getPetChoice?.() === 'white' ? 'white' : 'cream';
    return kind === 'main' ? main : (main === 'cream' ? 'white' : 'cream');
  }
  function frame(pose, step = 0, look = 0) {
    const list = frames[pose] || frames.sit, count = list.length;
    return { pose, index: list[((step % count) + count) % count], look };
  }
  function resolve(kind, index) {
    const name = artName(kind), motion = sheets.get(name + '-motion');
    if (index >= MOTION && motion && motion.ready) return [motion, index - MOTION];
    return [sheets.get(name), index < MOTION ? index : fallback()];
  }
  function offsetX(sheet, index) {
    if (!sheet) return 0;
    if (sheet.name === 'white-motion' && (index === 7 || index === 8)) return 6;
    return 0;
  }
  function walkScale(sheet, index) {
    const table = sheet && WALK_SCALES[sheet.name];
    return table ? (table[index] ?? 1) : 1;
  }
  function walkScaleX(sheet, index, fallback) {
    const table = sheet && WALK_SCALES_X[sheet.name];
    return table ? (table[index] ?? fallback) : fallback;
  }
  function walkOffsetX(sheet, index) {
    const table = sheet && WALK_OFFSETS_X[sheet.name];
    return table ? (table[index] ?? 0) : 0;
  }
  function walkTiming(kind) {
    const name = artName(kind);
    return {
      frameMs: WALK_FRAME_MS[name] || WALK
    };
  }
  function paint(ctx, sheet, index, scale) {
    const dx = offsetX(sheet, index) * scale;
    const ky = walkScale(sheet, index);
    const kx = walkScaleX(sheet, index, ky);
    const ox = walkOffsetX(sheet, index) * scale;
    const dw = W * scale, dh = H * scale;
    ctx.drawImage(sheet.tiles[index], ...sheet.boxes[index], dx + ox + dw * (1 - kx) / 2, dh * (1 - ky), dw * kx, dh * ky);
  }
  function clip(sheet, index, key) {
    if (cache.has(key)) return cache.get(key);
    const mask = document.createElement('canvas'); mask.width = W; mask.height = H;
    const ctx = mask.getContext('2d');
    paint(ctx, sheet, index, 1);
    const pixels = ctx.getImageData(0, 0, W, H).data;
    let path = '';
    for (let y = 0; y < H; y++) {
      for (let x = 0; x < W; x++) {
        if (pixels[(y * W + x) * 4 + 3] < 32) continue;
        const start = x;
        while (x + 1 < W && pixels[(y * W + x + 1) * 4 + 3] >= 32) x++;
        path += `M${start} ${y}h${x - start + 1}v1h-${x - start + 1}z`;
      }
    }
    const value = path ? `path('${path}')` : 'inset(100%)';
    cache.set(key, value); return value;
  }
  function draw(ctx, body, kind, value) {
    const base = sheets.get(artName(kind)), [sheet, index] = resolve(kind, value.index);
    ctx.clearRect(0, 0, W * SCALE, H * SCALE);
    body.style.clipPath = 'inset(100%)';
    if (!sheet || !sheet.ready) return base.failed || (sheet && sheet.failed) ? 'error' : 'loading';
    ctx.imageSmoothingEnabled = true; ctx.imageSmoothingQuality = 'high';
    paint(ctx, sheet, index, SCALE);
    body.style.clipPath = clip(sheet, index, sheet.name + ':' + index);
    return 'ready';
  }
  function clipIndex(name, elapsed) {
    const list = clips[name] || [], index = Math.floor(Math.max(0, elapsed) / LINK);
    return index < list.length ? list[index] : -1;
  }
  function linkMs(name) { return (clips[name] || []).length * LINK; }
  function reactIndex(name, elapsed, span) {
    const list = reactions[name] || frames.sit;
    const weights = list.map((_, i) => i === Math.floor(list.length / 2) ? 3 : 1);
    const mass = weights.reduce((a, b) => a + b, 0);
    const progress = Math.max(0, Math.min(.999999, elapsed / span));
    let total = 0;
    for (let i = 0; i < list.length; i++) { total += weights[i] / mass; if (progress < total) return list[i]; }
    return list[list.length - 1];
  }
  pet.petSprites = { W, H, SCALE, MOTION, WALK, WALK_SCALES, WALK_SCALES_X, WALK_OFFSETS_X, WALK_FRAME_MS,
    frames, clips, frame, clipIndex, linkMs, reactIndex, walkTiming,
    draw, artName, ensureLoaded, offsetX,
    mouthOpen(kind, index) {
      return index >= frames.yawn[1] && index <= frames.yawn[3] && sheets.get(artName(kind) + "-motion").ready;
    },
    onReady(fn) { listeners.add(fn); },
    audit() { return [...sheets.values()].map(s => ({name: s.name, ready: s.ready, regions: s.regions || []})); },
    state(kind) { const s = sheets.get(artName(kind)); return s.failed ? 'error' : s.ready ? 'ready' : 'loading'; }
  };
  if (!window.LOCAL_REQUIRE_BACKEND) ensureLoaded();
})();
