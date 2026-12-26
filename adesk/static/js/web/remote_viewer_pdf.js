(function () {
  "use strict";

  const { common, web } = window.ADesk;
  if (!common.isRemoteScreen()) return;

  const BASE = "/viewer/";
  const PAGE_GAP = 8, NEIGHBORS = 1, REDRAW_DELAY = 200, MAX_PIXELS = 8 * 1024 * 1024;
  let library = null, attempts = 0;

  async function loadLibrary() {
    const retry = attempts++ ? "?retry=" + attempts : "";
    const lib = await import(BASE + "pdf.min.mjs" + retry);
    const response = await window.fetch(BASE + "pdf.worker.min.mjs");
    if (!response.ok) throw new Error(String(response.status));
    const source = new Blob([await response.text()], { type: "text/javascript" });
    lib.GlobalWorkerOptions.workerSrc = URL.createObjectURL(source);
    return lib;
  }

  function sharedLibrary() {
    if (!library) library = web.remoteViewerPdf.loadLibrary().catch(err => { library = null; throw err; });
    return library;
  }

  function release(canvas) {
    if (!canvas) return;
    canvas.width = canvas.height = 0;
    canvas.remove();
  }

  function open(stage, url, scale, on) {
    const box = common.createNode(stage, "div", null, "remote-viewer-pages");
    const pages = [];
    let task = null, pdf = null, zoom = scale, timer = 0, busy = false, dead = false;

    const fit = () => (stage.clientWidth || pages[0].width) / pages[0].width;
    const wantedScale = () => fit() * zoom;

    function layout() {
      const factor = wantedScale();
      for (const page of pages) {
        page.node.style.width = Math.floor(page.width * factor) + "px";
        page.node.style.height = Math.floor(page.height * factor) + "px";
      }
    }

    function shown() {
      const factor = wantedScale();
      const top = stage.scrollTop || 0, bottom = top + (stage.clientHeight || 0);
      let first = -1, last = -1, offset = 0;
      for (let i = 0; i < pages.length; i++) {
        const end = offset + pages[i].height * factor;
        if (first < 0 && end > top) first = i;
        if (first >= 0 && offset < bottom) last = i;
        offset = end + PAGE_GAP;
      }
      if (first < 0) first = pages.length - 1;
      return [first, Math.max(first, last)];
    }

    function kept(index) {
      const [first, last] = shown();
      return index >= first - NEIGHBORS && index <= last + NEIGHBORS;
    }

    function discard(page) {
      page.task?.cancel();
      release(page.canvas);
      page.canvas = null;
      page.drawn = 0;
      page.source?.cleanup();
      page.source = null;
    }

    function nextPage() {
      if (timer || !pages.length) return -1;
      const [first, last] = shown(), factor = wantedScale();
      pages.forEach((page, index) => { if (page.canvas && !kept(index)) discard(page); });
      const order = [];
      for (let i = first; i <= last; i++) order.push(i);
      for (let i = 1; i <= NEIGHBORS; i++) order.push(last + i, first - i);
      const found = order.find(index => pages[index] && pages[index].drawn !== factor);
      return found === undefined ? -1 : found;
    }

    async function render(index) {
      const page = pages[index];
      const source = await pdf.getPage(index + 1);
      if (dead) return;
      page.source = source;
      const natural = source.getViewport({ scale: 1 });
      if (natural.width !== page.width || natural.height !== page.height) {
        page.width = natural.width;
        page.height = natural.height;
        layout();
      }
      const factor = wantedScale();
      if (timer || !kept(index)) return;
      const limit = Math.sqrt(MAX_PIXELS / (natural.width * natural.height)) / factor;
      const viewport = source.getViewport({ scale: factor * Math.min(window.devicePixelRatio || 1, limit) });
      const canvas = document.createElement("canvas");
      canvas.width = Math.floor(viewport.width);
      canvas.height = Math.floor(viewport.height);
      page.task = source.render({ canvas: canvas, viewport: viewport });
      try {
        await page.task.promise;
      } catch (err) {
        release(canvas);
        if (err?.name === "RenderingCancelledException") return;
        throw err;
      } finally {
        page.task = null;
      }
      if (dead || factor !== wantedScale() || !kept(index)) return release(canvas);
      release(page.canvas);
      page.node.appendChild(canvas);
      page.canvas = canvas;
      page.drawn = factor;
    }

    async function draw() {
      if (busy || dead) return;
      busy = true;
      try {
        for (let index = nextPage(); index >= 0 && !dead; index = nextPage()) await render(index);
      } catch (err) {
        if (!dead) on.error(err);
      } finally {
        busy = false;
      }
    }

    function redrawLater() {
      if (!pages.length) return;
      layout();
      pages.forEach(page => page.task?.cancel());
      clearTimeout(timer);
      timer = setTimeout(() => { timer = 0; draw(); }, REDRAW_DELAY);
    }

    async function load() {
      const lib = await sharedLibrary();
      if (dead) return;
      task = lib.getDocument({ url: url, cMapUrl: BASE + "cmaps/", standardFontDataUrl: BASE + "standard_fonts/",
        disableAutoFetch: true, disableStream: true, disableWorkerRendering: true, enableXfa: false });
      pdf = await task.promise;
      const first = await pdf.getPage(1);
      if (dead) return;
      const size = first.getViewport({ scale: 1 });
      for (let i = 0; i < pdf.numPages; i++) {
        const node = common.createNode(box, "div", null, "remote-viewer-page");
        pages.push({ node: node, width: size.width, height: size.height, canvas: null, drawn: 0, task: null, source: null });
      }
      layout();
      on.ready();
      draw();
    }

    stage.addEventListener("scroll", draw, { passive: true });
    window.addEventListener("resize", redrawLater);
    load().catch(err => { if (!dead) on.error(err); });

    return {
      setScale: function (value) {
        zoom = value;
        redrawLater();
      },
      destroy: function () {
        dead = true;
        clearTimeout(timer);
        stage.removeEventListener("scroll", draw);
        window.removeEventListener("resize", redrawLater);
        pages.forEach(discard);
        task?.destroy().catch(() => {});
      }
    };
  }

  web.remoteViewerPdf = { open: open, loadLibrary: loadLibrary };
})();
