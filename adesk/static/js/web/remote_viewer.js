(function () {
  "use strict";

  const { common, texts, web, plan } = window.ADesk;
  if (!common.isRemoteScreen()) return;

  const TEXTS = texts.remoteViewer;
  const MIN_SCALE = 0.25, MAX_SCALE = 4, SCALE_STEP = 1.25;
  const LIST_LIMIT = 64, TEXT_MAX_CHARS = 300000;
  const state = { open: false, scope: "", request: 0, listRequest: 0, items: [], sequence: null, current: null, path: "",
    url: "", status: "", kind: "", scale: 1, media: null, baseWidth: 0, pinch: null, returnFocus: null };
  let readMessages = () => [];

  const page = document.createElement("section");
  page.id = "remote-viewer";
  page.className = "remote-viewer";
  page.hidden = true;
  page.setAttribute("tabindex", "-1");
  page.setAttribute("role", "dialog");
  page.setAttribute("aria-label", TEXTS.title);
  const header = common.createNode(page, "header", null, "remote-viewer-header");

  function control(id, text, label, action) {
    const node = common.createNode(header, "button", text, "btn btn-secondary btn-sm");
    node.type = "button";
    node.id = id;
    node.setAttribute("aria-label", label);
    node.addEventListener("click", action);
    return node;
  }

  control("btn-remote-viewer-close", texts.planWorkspace.backToChat, texts.planWorkspace.backToChat, () => close());
  const list = common.createNode(header, "select", null, "remote-viewer-list");
  list.id = "remote-viewer-list";
  list.setAttribute("aria-label", TEXTS.list);
  const previous = control("btn-remote-viewer-prev", "‹", texts.page.artifactPrev, () => step(-1));
  const next = control("btn-remote-viewer-next", "›", texts.page.artifactNext, () => step(1));
  const zoomOut = control("btn-remote-viewer-zoom-out", "−", TEXTS.zoomOut, () => setScale(state.scale / SCALE_STEP));
  const zoomIn = control("btn-remote-viewer-zoom-in", "+", TEXTS.zoomIn, () => setScale(state.scale * SCALE_STEP));
  control("btn-remote-viewer-reload", "⟳", texts.page.reload, () => reload());
  const isHttpUrl = value => /^https?:\/\//i.test(String(value || ""));
  const isDeviceHttpUrl = value => /^https?:\/\/(?!(localhost|127\.0\.0\.1|\[::1\])(?![\w.-]))/i.test(String(value || ""));
  const runExternal = (method, value) => common.invokeBridge(method, value)
    .catch(err => setNotice(String(err.message || err)));
  const openHereBtn = control("btn-remote-viewer-open-here", texts.remote.openHere, texts.remote.openHere,
    () => { if (isDeviceHttpUrl(state.url)) runExternal("open_external", state.url); });

  const notice = common.createNode(page, "p", null, "remote-viewer-notice");
  notice.id = "remote-viewer-notice";
  const statusBox = common.createNode(page, "div", null, "remote-viewer-status");
  statusBox.setAttribute("role", "status");
  const statusText = common.createNode(statusBox, "p");
  statusText.id = "remote-viewer-status-text";
  const retry = common.createNode(statusBox, "button", TEXTS.retry, "btn btn-secondary btn-sm");
  retry.type = "button";
  retry.id = "btn-remote-viewer-retry";
  retry.addEventListener("click", () => reload());
  const stage = common.createNode(page, "div", null, "remote-viewer-stage");
  stage.id = "remote-viewer-stage";
  document.body.appendChild(page);
  let swipe = null;
  const sizing = common.isRemotePhone() && window.ResizeObserver ? new window.ResizeObserver(syncSwipe) : null;

  function watchWidth(content) {
    sizing?.observe(stage);
    sizing?.observe(content);
  }

  function canSwipe(area) {
    return state.open && state.items.length > 1 && (area === list ||
      (["image", "pdf"].includes(state.kind) && state.scale <= 1 && stage.scrollWidth <= stage.clientWidth));
  }

  function syncSwipe() {
    if (!common.isRemotePhone()) return;
    for (const area of [stage, list]) area.classList.toggle("can-swipe", canSwipe(area));
    if (swipe && !canSwipe(swipe.area)) swipe = null;
  }

  function cancelTouch() {
    swipe = null;
    state.pinch = null;
  }

  if (common.isRemotePhone()) {
    page.addEventListener("touchstart", ev => {
      swipe = null;
      if (ev.touches.length !== 1) return;
      const area = list.contains(ev.target) ? list : stage;
      if (!area.contains(ev.target) || !canSwipe(area)) return;
      const point = ev.touches[0];
      swipe = { area, id: point.identifier, x: point.clientX, y: point.clientY };
    }, { passive: true });
    page.addEventListener("touchend", ev => {
      const start = swipe;
      swipe = null;
      if (!start || ev.touches.length || !canSwipe(start.area)) return;
      const end = ev.changedTouches[0];
      if (end.identifier !== start.id) return;
      const dx = end.clientX - start.x, dy = end.clientY - start.y;
      if (Math.abs(dx) < 40 || Math.abs(dx) < Math.abs(dy) * 1.5) return;
      ev.preventDefault();
      step(dx < 0 ? 1 : -1);
    }, { passive: false });
  }
  page.addEventListener("touchcancel", cancelTouch);

  function setStatus(text, canRetry) {
    statusText.textContent = text || "";
    statusBox.hidden = !text;
    retry.hidden = !canRetry;
  }

  function setNotice(text) {
    notice.textContent = text || "";
    notice.hidden = !text;
  }

  function fail(reason) {
    clearStage();
    setStatus(reason, true);
  }

  function zoomable() {
    return ["image", "html", "text", "pdf"].includes(state.kind);
  }

  function syncControls() {
    syncSwipe();
    previous.disabled = next.disabled = state.items.length < 2;
    zoomOut.disabled = !zoomable() || state.scale <= MIN_SCALE;
    zoomIn.disabled = !zoomable() || state.scale >= MAX_SCALE;
    openHereBtn.hidden = !isDeviceHttpUrl(state.url);
  }

  function syncList() {
    const key = state.path && common.imagePathKey(state.path);
    list.replaceChildren();
    state.items.forEach(path => {
      const option = common.createNode(list, "option", path);
      option.value = path;
      option.selected = common.imagePathKey(path) === key;
      if (option.selected) list.value = path;
    });
    list.disabled = !state.items.length;
    syncControls();
  }

  function clearStage() {
    sizing?.disconnect();
    cancelTouch();
    const media = state.media;
    if (media && (state.kind === "video" || state.kind === "audio")) {
      if (media.pause) media.pause();
      media.removeAttribute("src");
      media.src = "";
      if (media.load) media.load();
    }
    if (media && state.kind === "pdf") media.destroy();
    state.media = null;
    state.kind = "";
    state.scale = 1;
    state.baseWidth = 0;
    stage.replaceChildren();
    stage.className = "remote-viewer-stage";
    syncControls();
  }

  function applyScale() {
    const media = state.media;
    if (!media) return;
    if (state.kind === "image") {
      media.style.width = state.baseWidth ? Math.round(state.baseWidth * state.scale) + "px" : state.scale * 100 + "%";
    } else if (state.kind === "html") {
      media.style.width = media.style.height = 100 / state.scale + "%";
      media.style.transform = "scale(" + state.scale + ")";
    } else if (state.kind === "text") {
      media.style.zoom = String(state.scale);
    } else if (state.kind === "pdf") {
      media.setScale(state.scale);
    }
  }

  function setScale(value, point) {
    if (!zoomable()) return;
    const scale = Math.max(MIN_SCALE, Math.min(MAX_SCALE, value));
    const ratio = scale / state.scale;
    const x = point ? point.x : (stage.clientWidth || 0) / 2, y = point ? point.y : (stage.clientHeight || 0) / 2;
    const left = (stage.scrollLeft || 0) + x, top = (stage.scrollTop || 0) + y;
    state.scale = scale;
    applyScale();
    if (state.kind !== "html") {
      stage.scrollLeft = left * ratio - x;
      stage.scrollTop = top * ratio - y;
    }
    syncControls();
  }

  function spread(touches) {
    const [a, b] = [touches[0], touches[1]];
    const box = stage.getBoundingClientRect();
    return { distance: Math.hypot(a.clientX - b.clientX, a.clientY - b.clientY),
      x: (a.clientX + b.clientX) / 2 - box.left, y: (a.clientY + b.clientY) / 2 - box.top };
  }

  stage.addEventListener("touchstart", ev => {
    if (!["image", "pdf"].includes(state.kind) || ev.touches.length !== 2) return;
    const start = spread(ev.touches);
    state.pinch = start.distance ? { distance: start.distance, scale: state.scale } : null;
  }, { passive: true });
  stage.addEventListener("touchmove", ev => {
    if (!state.pinch || ev.touches.length !== 2) return;
    ev.preventDefault();
    const now = spread(ev.touches);
    setScale(state.pinch.scale * now.distance / state.pinch.distance, now);
  }, { passive: false });
  stage.addEventListener("touchend", ev => { if (ev.touches.length < 2) state.pinch = null; });

  function mount(kind, tag, url) {
    clearStage();
    state.kind = kind;
    stage.className = "remote-viewer-stage is-" + kind;
    const node = document.createElement(tag);
    state.media = node;
    const current = () => state.media === node;
    const ready = () => { if (current()) setStatus(""); };
    node.addEventListener("error", () => { if (current()) fail(texts.artifacts.statuses.error); });
    if (kind === "image") {
      node.alt = state.path;
      node.addEventListener("load", () => {
        if (!current()) return;
        const width = stage.clientWidth || 0, natural = node.naturalWidth || 0;
        state.baseWidth = natural && width ? Math.min(natural, width) : width;
        applyScale();
        ready();
      });
    } else if (kind === "html") {
      node.setAttribute("sandbox", "allow-scripts");
      node.setAttribute("title", state.path);
      node.addEventListener("load", ready);
    } else {
      node.controls = true;
      node.preload = "metadata";
      if (kind === "video") node.setAttribute("playsinline", "");
      node.addEventListener("loadedmetadata", ready);
    }
    node.src = url;
    stage.appendChild(node);
    if (kind === "image") watchWidth(node);
    syncControls();
  }

  function mountPdf(url) {
    clearStage();
    state.kind = "pdf";
    stage.className = "remote-viewer-stage is-pdf";
    stage.scrollLeft = stage.scrollTop = 0;
    let handle = null;
    const current = () => state.media === handle;
    handle = state.media = web.remoteViewerPdf.open(stage, url, state.scale, {
      ready: () => { if (current()) setStatus(""); },
      error: () => { if (current()) fail(texts.artifacts.statuses.error); }
    });
    watchWidth(stage.firstElementChild);
    syncControls();
  }

  async function showText(target, path, stale) {
    const result = await common.invokeBridge("read_artifact_text",
      { project_root: common.projectRoot(), target: web.artifactPreview.literalPath(path) });
    if (stale()) return;
    const markdown = (result.target || target).text_format === "markdown";
    clearStage();
    state.kind = "text";
    stage.className = "remote-viewer-stage is-text";
    const box = common.createNode(stage, "div", null, markdown ? "remote-viewer-text md-body" : "remote-viewer-text is-plain");
    state.media = box;
    if (markdown) {
      common.renderMarkdownInto(box, result.text, { maxChars: TEXT_MAX_CHARS, baseDir: web.artifactPreview.folderOf(path) });
    } else box.textContent = result.text;
    setStatus("");
    syncControls();
  }

  function draw(target, url) {
    const kind = target.kind === "office" ? (/\.html?$/i.test(url) ? "html" : "pdf") : target.kind;
    if (kind === "image") mount(kind, "img", url);
    else if (kind === "html") mount(kind, "iframe", url);
    else if (kind === "video" || kind === "audio") mount(kind, kind, url);
    else mountPdf(url);
    setStatus(texts.artifacts.loading);
  }

  async function show(raw, pathOnly, listPath, sequence) {
    const request = ++state.request, scope = common.roomScopeKey();
    let shown = state.open;
    const stale = () => shown && !state.open || request !== state.request || scope !== common.roomScopeKey();
    const begin = () => {
      const opened = reveal();
      shown = true;
      state.current = { raw, pathOnly, listPath };
      state.path = "";
      state.url = "";
      state.status = "";
      clearStage();
      setNotice("");
      setStatus(texts.artifacts.loading);
      if (sequence) {
        state.sequence = sequence;
        state.items = [];
        state.listed = false;
        syncList();
      }
      if (opened || sequence) refreshList();
    };
    if (shown) begin();
    try {
      const result = await common.invokeBridge("issue_artifact",
        { project_root: common.projectRoot(), target: raw, path_only: pathOnly });
      if (stale()) return;
      const target = result.target;
      if (target.kind === "plan") {
        close(false);
        return plan.planWorkspace.openSource(target.source
          || { kind: "file", path: target.path, error: texts.artifacts.statuses[target.status] });
      }
      if (!shown) begin();
      state.status = target.status || "";
      if (target.kind !== "web") state.path = target.path || "";
      if (target.kind === "web" || isHttpUrl(target.url)) state.url = target.url || "";
      addCurrent();
      const statuses = texts.artifacts.statuses;
      if (["missing", "directory", "error"].includes(target.status)) setStatus(target.error || statuses[target.status], true);
      else if (target.kind === "text") await showText(target, target.path, stale);
      else if (result.url) {
        draw(target, result.url);
        if (target.status === "preview_stale") setNotice(statuses.preview_stale);
      } else setStatus(statuses[target.status] || TEXTS.unsupported);
    } catch (err) {
      if (stale()) return;
      if (!shown) begin();
      fail(String(err.message || err));
    }
  }

  function addCurrent() {
    if (state.path && state.listed) {
      const key = common.imagePathKey(state.path);
      if (!state.items.some(path => common.imagePathKey(path) === key)) state.items.unshift(state.path);
    }
    syncList();
  }

  function candidates() {
    if (state.sequence) return web.artifactPreview.sequenceCandidates(state.sequence);
    const seen = new Set(), paths = [];
    const messages = readMessages();
    for (let i = messages.length - 1; i >= 0 && paths.length < LIST_LIMIT; i--) {
      const message = messages[i];
      const found = common.renderMarkdownInto(document.createElement("div"), message.text || "");
      for (const value of found.concat((message.evidence || {}).changed_files || [])) {
        if (typeof value !== "string" || !value.trim() || paths.length >= LIST_LIMIT) continue;
        const key = common.imagePathKey(value);
        if (seen.has(key)) continue;
        seen.add(key);
        paths.push(value);
      }
    }
    return paths;
  }

  async function collect() {
    const paths = candidates();
    if (!paths.length) return [];
    const result = await common.invokeBridge("check_artifacts",
      { project_root: common.projectRoot(), targets: paths.map(web.artifactPreview.literalPath) });
    const seen = new Set(), kept = [];
    for (const item of result.targets || []) {
      if (!item || !item.path || item.error || ["missing", "directory", "error"].includes(item.status)
          || !web.artifactPreview.sequenceKinds.has(item.kind)) continue;
      const key = common.imagePathKey(item.path);
      if (seen.has(key)) continue;
      seen.add(key);
      kept.push(item.path);
    }
    return kept;
  }

  async function refreshList() {
    const request = ++state.listRequest, scope = common.roomScopeKey();
    const stale = () => !state.open || request !== state.listRequest || scope !== common.roomScopeKey();
    try {
      const items = await collect();
      if (stale()) return null;
      state.items = items;
      state.listed = true;
      addCurrent();
      return items;
    } catch (err) {
      if (!stale() && !state.current) fail(String(err.message || err));
      return null;
    }
  }

  function showPath(path) {
    return show(web.artifactPreview.literalPath(path), true, path);
  }

  async function openNewest() {
    state.sequence = null;
    state.current = null;
    state.path = "";
    state.url = "";
    state.status = "";
    clearStage();
    setNotice("");
    setStatus(texts.artifacts.loading);
    const items = await refreshList();
    if (!items || state.current) return;
    if (items.length) await showPath(items[0]);
    else setStatus(TEXTS.empty);
  }

  function reveal() {
    if (state.open) return false;
    state.open = true;
    state.scope = common.roomScopeKey();
    state.items = [];
    state.listed = false;
    state.returnFocus = document.activeElement;
    page.hidden = false;
    document.body.classList.add("view-open");
    syncList();
    page.focus?.();
    return true;
  }

  function open(raw, pathOnly, sequence) {
    if (raw !== undefined) return show(raw, Boolean(pathOnly), undefined, Array.isArray(sequence) ? sequence : []);
    reveal();
    return openNewest();
  }

  function close(restoreFocus) {
    if (!state.open) return;
    state.open = false;
    state.request++;
    state.listRequest++;
    state.current = null;
    state.path = "";
    state.url = "";
    state.status = "";
    state.items = [];
    state.sequence = null;
    clearStage();
    page.hidden = true;
    document.body.classList.remove("view-open");
    if (restoreFocus !== false) state.returnFocus?.focus?.();
    state.returnFocus = null;
  }

  function reload() {
    if (!state.current) return openNewest();
    const { raw, pathOnly, listPath } = state.current;
    refreshList();
    return show(raw, pathOnly, listPath);
  }

  function step(direction) {
    if (state.items.length < 2) return;
    const current = state.path || state.current && state.current.listPath;
    const key = current && common.imagePathKey(current);
    const index = state.items.findIndex(path => common.imagePathKey(path) === key);
    const from = index < 0 && direction < 0 ? 0 : index;
    showPath(state.items[(from + direction + state.items.length) % state.items.length]);
  }

  list.addEventListener("change", () => { if (list.value) showPath(list.value); });
  page.addEventListener("keydown", ev => { if (ev.key === "Escape") close(); });
  document.getElementById("btn-trigger-view")?.addEventListener("click", () => open());

  web.remoteViewer = {
    open: open,
    close: close,
    configure: function (messages) { readMessages = messages; },
    observe: function () { if (state.open && state.scope !== common.roomScopeKey()) close(false); }
  };
})();
