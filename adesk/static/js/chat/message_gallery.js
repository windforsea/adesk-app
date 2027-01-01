(function () {
  "use strict";
  const { common, texts, web, chat } = window.ADesk;
  const TEXTS = texts.gallery;
  const LIMIT = 12, CHECK_LIMIT = 64, CACHE_LIMIT = 200, SIDE = 192, READERS = 2;
  const VIEWER_PATH = /\.(png|jpe?g|webp|gif|svg|bmp|ico|html?|pdf|mp4|webm)$/i;
  const VIEWER_KINDS = new Set(["image", "html", "pdf", "video"]);
  const cache = new Map(), queue = [];
  let reading = 0;

  function createCell(gallery, path, sequence) {
    const name = path.split(/[\\/]/).pop();
    const button = document.createElement("button");
    button.type = "button"; button.className = "message-image-thumb is-loading";
    button.setAttribute("data-overflow-tooltip", path); button.setAttribute("aria-label", TEXTS.open(name));
    button.addEventListener("click", ev => {
      if (ev && typeof ev.stopPropagation === "function") ev.stopPropagation();
      web.artifactPreview.open(path, false, sequence);
    });
    const status = document.createElement("span"); status.className = "message-image-status";
    button.appendChild(status); gallery.appendChild(button);
    return { path, name, button, status };
  }

  function mark(cell, text, why) {
    cell.button.classList.remove("is-loading"); cell.button.classList.add("is-unavailable");
    cell.status.textContent = text; cell.button.removeAttribute("data-overflow-tooltip");
    cell.button.setAttribute("data-tooltip", why);
  }

  function show(cell, url) {
    cell.button.classList.remove("is-loading");
    cell.status.remove();
    const img = document.createElement("img"); img.alt = cell.name; img.src = url;
    cell.button.appendChild(img);
  }

  function remember(key, url) {
    cache.delete(key); cache.set(key, url);
    while (cache.size > CACHE_LIMIT) cache.delete(cache.keys().next().value);
  }

  function shrink(url) {
    return common.loadImage(url).then(image => {
      const size = common.imageSize(image);
      if (!size.width || !size.height) return null;
      const out = common.imageCanvas(image, SIDE).toDataURL("image/webp", 0.8);
      return /^data:image\/webp[;,]/.test(out) ? out : null;
    }).catch(() => null);
  }

  function pump() {
    while (reading < READERS && queue.length) {
      const job = queue.shift(); reading++;
      job().finally(() => { reading--; pump(); });
    }
  }

  async function read(cell, key, project, session, onAbort) {
    if (session !== common.roomScopeKey()) { if (onAbort) onAbort(); return; }
    try {
      const result = await common.invokeBridge("read_artifact_image", { project_root: project, target: cell.path });
      if (session !== common.roomScopeKey()) { if (onAbort) onAbort(); return; }
      const small = await shrink(result.data_url);
      if (session !== common.roomScopeKey()) { if (onAbort) onAbort(); return; }
      if (small) remember(key, small);
      show(cell, small || result.data_url);
    } catch (err) {
      if (session === common.roomScopeKey()) mark(cell, TEXTS.readFailed, String(err.message || err));
      else if (onAbort) onAbort();
    }
  }

  function fill(gallery, list) {
    gallery.textContent = "";
    const cells = list.slice(0, LIMIT).map(path => createCell(gallery, path, list));
    if (list.length > LIMIT) {
      const more = document.createElement("span"); more.className = "message-image-more";
      more.textContent = TEXTS.more(list.length - LIMIT); more.setAttribute("data-tooltip", list.slice(LIMIT).join("\n"));
      gallery.appendChild(more);
    }
    return cells;
  }

  function scheduleReload(gallery, list) {
    gallery._resumeGallery = () => {
      const fresh = fill(gallery, list);
      whenVisible(gallery, () => load(gallery, list, fresh));
    };
  }

  async function load(gallery, list, cells) {
    const session = common.roomScopeKey(), project = common.projectRoot();
    const checked = list.slice(0, CHECK_LIMIT);
    let result;
    try {
      result = await common.invokeBridge("check_artifacts", { project_root: project, targets: checked });
    } catch (err) {
      if (session === common.roomScopeKey()) cells.forEach(cell => mark(cell, TEXTS.readFailed, String(err.message || err)));
      else scheduleReload(gallery, list);
      return;
    }
    if (session !== common.roomScopeKey()) { scheduleReload(gallery, list); return; }
    const found = new Map();
    checked.forEach((path, i) => {
      const target = (result.targets || [])[i];
      if (target && target.kind === "image" && target.status === "ready") found.set(path, target);
    });
    if (!found.size) { gallery.remove(); return; }
    if (found.size < list.length) cells = fill(gallery, Array.from(found.keys()));
    const onAbort = () => scheduleReload(gallery, list);
    cells.forEach(cell => {
      const target = found.get(cell.path);
      const key = JSON.stringify([project, cell.path.toLowerCase(), target.display_marker === undefined ? null : target.display_marker]);
      if (cache.has(key)) { show(cell, cache.get(key)); return; }
      queue.push(() => read(cell, key, project, session, onAbort)); pump();
    });
  }

  function whenVisible(gallery, action) {
    if (typeof window.IntersectionObserver !== "function") { action(); return; }
    let observer = null;
    const observe = () => {
      if (observer) return;
      observer = new window.IntersectionObserver(entries => {
        if (!entries.some(entry => entry.isIntersecting)) return;
        observer.disconnect();
        observer = null;
        gallery._resumeGallery = null;
        action();
      });
      observer.observe(gallery);
    };
    gallery._resumeGallery = () => {
      if (observer) { observer.disconnect(); observer = null; }
      observe();
    };
    observe();
  }

  async function loadViewerButton(box, list) {
    const session = common.roomScopeKey(), checked = list.slice(0, CHECK_LIMIT);
    let targets;
    try {
      targets = (await common.invokeBridge("check_artifacts", { project_root: common.projectRoot(), targets: checked })).targets || [];
    } catch (_) {
      targets = checked.map(() => ({ status: "ready", kind: "image" }));
    }
    if (session !== common.roomScopeKey()) {
      box._resumeGallery = () => whenVisible(box, () => loadViewerButton(box, list));
      return;
    }
    const ready = checked.filter((path, i) => targets[i] && targets[i].status === "ready" && VIEWER_KINDS.has(targets[i].kind));
    if (!ready.length) { box.remove(); return; }
    const button = common.createNode(box, "button", TEXTS.view(ready.length), "btn btn-secondary message-view-button");
    button.type = "button";
    button.addEventListener("click", ev => {
      ev.stopPropagation();
      web.artifactPreview.open(ready[0], false, ready);
    });
  }

  function createViewerButton(list) {
    if (!list.length) return null;
    const box = document.createElement("div"); box.className = "message-image-gallery";
    whenVisible(box, () => loadViewerButton(box, list));
    return box;
  }

  chat.createImageGallery = function (paths, withPages) {
    if (common.isRemotePhone()) return createViewerButton(common.imagePathList(paths, withPages && VIEWER_PATH));
    const list = common.imagePathList(paths);
    if (!list.length) return null;
    const gallery = document.createElement("div"); gallery.className = "message-image-gallery";
    const cells = fill(gallery, list);
    whenVisible(gallery, () => load(gallery, list, cells));
    return gallery;
  };
})();
