(function () {
  "use strict";

  const { common, texts, web, plan } = window.ADesk;
  const TEXTS = texts.artifacts;
  const SEQUENCE_KINDS = new Set(["image", "html", "pdf", "video", "audio", "office", "text"]);
  const TEXT_MAX_CHARS = 300000;
  const el = id => document.getElementById(id);
  const state = { target: null, compare: false, items: [], sequence: [], selected: null, epoch: 0, request: 0,
    firstLink: false, firstPending: false, firstUrl: null, firstStarted: false, timer: null, candidate: null, editing: false, navigation: {}, resolvingUrl: null, error: "", textError: "", textPath: null };
  const remembered = new Map();
  const payload = extra => Object.assign({ project_root: common.projectRoot() }, extra);
  const literalPath = path => path.replaceAll("%", "%25").replaceAll("#", "%23");
  const fingerprint = target => JSON.stringify([target.status, target.original_marker, target.display_marker]);
  function webHistoryMode() {
    if (state.compare || state.sequence.length >= 2) return false;
    return !state.target || state.target.kind === "web" || (state.target.kind !== "image" && state.target.kind !== "text" && !!state.target.url);
  }
  function message(target) {
    if (!target) return "";
    return target.error || TEXTS.statuses[target.status] || "";
  }
  function button(host, text, label, action) {
    const b = common.createNode(host, "button", text, "btn btn-xs"); b.type = "button"; b.setAttribute("aria-label", label);
    b.addEventListener("click", action); return b;
  }
  function error(err) {
    state.error = String(err.message || err); renderBar(); common.showInputError(state.error);
  }
  function renderBar() {
    const input = el("artifact-address"), toggle = el("artifact-compare"), target = state.target;
    const url = state.compare ? target && target.url || "" : target ? target.url || "" : state.navigation.url || "";
    if (input && !state.editing) input.value = url || target && target.path || "";
    const status = state.error || state.navigation.error || message(target) || (state.navigation.loading ? TEXTS.loading : "");
    if (input) {
      const detail = [target && target.kind === "office" ? TEXTS.original + target.path : "", status].filter(Boolean).join("\n");
      if (detail) input.setAttribute("data-tooltip", detail);
      else input.removeAttribute("data-tooltip");
    }
    const marker = el("artifact-navigation-status");
    if (marker) {
      marker.textContent = status ? (state.navigation.loading && !state.error ? "…" : "!") : "";
      if (status) marker.setAttribute("data-tooltip", status);
      else marker.removeAttribute("data-tooltip");
      marker.setAttribute("aria-label", status);
    }
    if (toggle) {
      toggle.textContent = TEXTS.compare; toggle.setAttribute("aria-pressed", String(state.compare));
      toggle.classList.toggle("active", state.compare);
      toggle.setAttribute("data-tooltip", state.compare ? TEXTS.compareOnTooltip : TEXTS.compareOffTooltip);
    }
    const seqDisabled = (state.compare ? state.items : state.sequence).length < 2;
    const history = webHistoryMode();
    const prev = el("artifact-prev"), next = el("artifact-next");
    if (prev) {
      prev.disabled = history ? !state.navigation.can_go_back : seqDisabled;
      prev.setAttribute("aria-label", history ? texts.page.back : texts.page.artifactPrev);
    }
    if (next) {
      next.disabled = history ? !state.navigation.can_go_forward : seqDisabled;
      next.setAttribute("aria-label", history ? texts.page.forward : texts.page.artifactNext);
    }
    for (const id of ["artifact-dock-prev", "artifact-dock-next"]) if (el(id)) el(id).disabled = seqDisabled;
  }
  function nativeHidden() { return state.compare || !!(state.target && (state.target.kind === "image" || !state.target.url))
    || !!(state.navigation.error && !state.navigation.ready && !state.navigation.policy_rejected); }
  function renderSurface() {
    renderBar();
    const surface = el("artifact-surface"), grid = el("artifact-grid"), note = el("artifact-message");
    if (!surface || !grid) return;
    surface.hidden = !nativeHidden();
    grid.hidden = !state.compare && !(state.target && state.target.kind === "image");
    if (note) {
      note.textContent = state.compare ? (state.items.length ? "" : TEXTS.compareEmpty) : state.navigation.error || message(state.target);
      note.hidden = !note.textContent;
    }
    const textBox = el("artifact-text"), showText = !state.compare && !!state.target && state.target.kind === "text";
    if (textBox) textBox.hidden = !showText || state.target.status !== "ready" || !!state.textError;
    if (note && !state.compare && !note.textContent && showText && state.textError) { note.textContent = state.textError; note.hidden = false; }
    const reveal = el("artifact-reveal");
    if (reveal) reveal.hidden = state.compare || !state.target || !state.target.path;
    const external = el("artifact-external"), url = state.target && state.target.url || state.navigation.url || "";
    if (external) external.hidden = state.compare || !state.navigation.error || !/^https?:/.test(url);
    grid.classList.toggle("is-pair", state.items.length === 2);
    grid.classList.toggle("is-quad", state.items.length >= 3);
    const selected = state.selected;
    state.items.forEach(item => item.card && item.card.classList.toggle("selected", item.path === selected));
    if (typeof web.updateWebWorkspaceLayout === "function") web.updateWebWorkspaceLayout();
  }
  function select(item) {
    state.selected = item.path; state.target = item.target; state.error = ""; renderSurface();
  }
  function addCard(item) {
    const card = document.createElement("article"); card.className = "artifact-image-card"; item.card = card;
    const header = document.createElement("header"); card.appendChild(header);
    const title = document.createElement("span"); title.textContent = item.path.split("/").pop(); title.setAttribute("data-overflow-tooltip", item.path); header.appendChild(title);
    const zoom = factor => {
      item.zoom = Math.max(0.25, Math.min(8, item.zoom * factor));
      item.image.style.width = item.zoom === 1 ? "" : item.zoom * 100 + "%";
      item.image.classList.toggle("is-zoomed", item.zoom !== 1); select(item);
    };
    button(header, "+", TEXTS.zoomIn, () => zoom(1.25));
    button(header, "−", TEXTS.zoomOut, () => zoom(0.8));
    if (state.compare) button(header, "×", TEXTS.removeCompare, (event) => {
      event.stopPropagation();
      remove(item.path);
    });
    const body = document.createElement("div"); body.className = "artifact-image-scroll"; card.appendChild(body);
    const img = document.createElement("img"); img.alt = item.path; body.appendChild(img); item.image = img;
    const status = document.createElement("p"); status.className = "artifact-image-status"; card.appendChild(status); item.status = status;
    card.addEventListener("click", () => select(item)); el("artifact-grid").appendChild(card);
  }
  async function loadImage(item) {
    const epoch = state.epoch, version = (item.version || 0) + 1; item.version = version;
    try {
      const result = await common.invokeBridge("read_artifact_image", payload({ target: literalPath(item.path) }));
      if (epoch !== state.epoch || !state.items.includes(item) || version !== item.version) return;
      item.image.src = result.data_url; item.status.textContent = ""; item.target = result.target;
    } catch (err) {
      if (epoch === state.epoch && state.items.includes(item) && version === item.version) item.status.textContent = String(err.message || err);
    }
  }
  function clearItems() {
    state.items = []; state.selected = null;
    const grid = el("artifact-grid"); if (grid) grid.replaceChildren();
    clearText();
  }
  function clearText() {
    state.textError = ""; state.textPath = null;
    const box = el("artifact-text"); if (box) box.textContent = "";
  }
  function folderOf(path) {
    const text = String(path || ""), index = text.lastIndexOf("/");
    const root = (text.match(/^(?:[A-Za-z]:)?\//) || [""])[0];
    if (index < 0) return "";
    return index < root.length ? root : text.slice(0, index);
  }
  async function loadText(target) {
    const epoch = state.epoch, request = state.request, session = common.roomScopeKey(), box = el("artifact-text");
    if (!box) return;
    if (target.status !== "ready") { clearText(); renderSurface(); return; }
    const stale = () => epoch !== state.epoch || request !== state.request || session !== common.roomScopeKey()
      || !state.target || state.target.path !== target.path;
    try {
      const result = await common.invokeBridge("read_artifact_text", payload({ target: literalPath(target.path) }));
      if (stale()) return;
      const surface = el("artifact-surface"), top = surface && state.textPath === target.path ? surface.scrollTop : null;
      const markdown = (result.target || target).text_format === "markdown";
      box.classList.toggle("md-body", markdown); box.classList.toggle("is-plain", !markdown);
      if (markdown) common.renderMarkdownInto(box, result.text, { maxChars: TEXT_MAX_CHARS, baseDir: folderOf(target.path) });
      else box.textContent = result.text;
      state.textError = ""; state.textPath = target.path;
      renderSurface();
      if (top !== null) surface.scrollTop = top;
    } catch (err) {
      if (stale()) return;
      box.textContent = ""; state.textPath = null; state.textError = String(err.message || err); renderSurface();
    }
  }
  async function sequenceFor(target, sequence) {
    const key = common.imagePathKey, current = target.path ? key(target.path) : null;
    if (!current || !Array.isArray(sequence)) return [];
    if (sequence === state.sequence) return sequence.some(path => key(path) === current) ? sequence : [];
    const seen = new Set(), paths = [];
    for (const value of sequence) {
      if (typeof value !== "string" || !value.trim() || /^[a-z][a-z0-9+.-]*:\/\//i.test(value.trim())) continue;
      const mark = key(value); if (seen.has(mark)) continue;
      seen.add(mark); paths.push(value);
      if (paths.length >= 64) break;
    }
    if (paths.length < 2) return [];
    let checked;
    try { checked = (await common.invokeBridge("check_artifacts", payload({ targets: paths.map(literalPath) }))).targets || []; } catch (_) { return []; }
    const kept = [], keys = new Set();
    for (const item of checked) {
      if (!item || item.error || item.status === "error" || !SEQUENCE_KINDS.has(item.kind) || !item.path || keys.has(key(item.path))) continue;
      keys.add(key(item.path)); kept.push(item.path);
    }
    return keys.has(current) ? kept : [];
  }
  function stopWatching() {
    state.epoch++; state.candidate = null;
    if (state.timer !== null) clearTimeout(state.timer); state.timer = null;
  }
  function watch() {
    if (state.timer !== null) return;
    if (!web.hasActiveWebService("chatgpt")) return;
    if (!(state.compare ? state.items.length : state.target && state.target.path)) return;
    const epoch = state.epoch;
    state.timer = setTimeout(async () => {
      state.timer = null;
      await poll(epoch);
      if (epoch === state.epoch) watch();
    }, 700);
  }
  async function poll(epoch = state.epoch) {
    const entries = state.compare ? state.items.slice() : state.target && state.target.path ? [{ path: state.target.path, target: state.target }] : [];
    if (!entries.length) return;
    const paths = entries.map(item => literalPath(item.path)), project = common.projectRoot();
    try {
      const result = await common.invokeBridge("check_artifacts", payload({ targets: paths }));
      if (epoch !== state.epoch || project !== common.projectRoot()) return;
      let changed = false;
      for (let i = 0; i < entries.length; i++) {
        const item = entries[i], next = result.targets[i];
        if (!next || state.compare && !state.items.includes(item)) continue;
        const mark = fingerprint(next);
        if (mark === fingerprint(item.target)) { item.pending = null; if (!state.compare) state.candidate = null; continue; }
        const prior = state.compare ? item.pending : state.candidate;
        if (prior !== mark) { if (state.compare) item.pending = mark; else state.candidate = mark; continue; }
        if (state.compare) {
          item.pending = null; item.target = next;
          if (next.status === "ready") await loadImage(item);
          else { item.status.textContent = message(next); item.image.removeAttribute("src"); }
          if (epoch !== state.epoch) return;
          if (state.selected === item.path) state.target = item.target;
        } else {
          state.candidate = null;
          const previous = state.target;
          if (next.kind === "image") {
            const single = state.items[0];
            if (single) {
              single.target = next;
              if (next.status === "ready") await loadImage(single);
              else { single.status.textContent = message(next); single.image.removeAttribute("src"); }
              if (epoch !== state.epoch) return;
            }
          } else if (next.kind === "text") {
            state.target = next; await loadText(next);
            if (epoch !== state.epoch) return;
          } else if (next.url) {
            if (previous.url && previous.url.split("#")[0] === next.url) next.url = previous.url;
            if (next.url === previous.url) {
              if (JSON.stringify(next.display_marker) !== JSON.stringify(previous.display_marker)) await common.invokeBridge("navigate_artifact", payload({ action: "reload" }));
            }
            else await common.invokeBridge("navigate_artifact", payload({ target: literalPath(next.path) }));
            if (epoch !== state.epoch) return;
          }
          state.target = next;
        }
        changed = true;
      }
      if (changed) renderSurface();
    } catch (err) { if (epoch === state.epoch) { state.error = String(err.message || err); renderBar(); } }
  }
  function openPanel(validLink) {
    const closed = !web.hasActiveWebServices();
    const interruptedClose = web.cancelOpenAnimation();
    web.getActiveWebServices().add("chatgpt");
    if (validLink && !state.firstLink) {
      if (!interruptedClose) web.setWebHeightPercent(100);
      state.firstPending = true; state.firstUrl = state.target && state.target.url; state.firstStarted = false;
    } else if (closed) web.setWebHeightPercent(web.getRememberedClickCloseHeightPercent());
    web.updateWebWorkspaceLayout();
  }
  async function open(raw, fromAddress, sequence) {
    return openTarget(fromAddress === false && typeof raw === "string" ? literalPath(raw) : raw, fromAddress, sequence, false);
  }
  async function openAttachment(path) {
    return openTarget(literalPath(path), false, undefined, true);
  }
  async function openTarget(raw, fromAddress, sequence, attachment, restoring) {
    const request = ++state.request, session = common.roomScopeKey();
    try {
      const result = await common.invokeBridge("resolve_artifact", payload({ target: raw, path_only: fromAddress === false }));
      if (request !== state.request || session !== common.roomScopeKey()) return;
      const target = result.target;
      if (attachment && (target.status === "missing" || target.status === "directory")) {
        common.showInputError(message(target)); return;
      }
      if (target.kind === "plan") {
        if (!target.source) throw new Error(message(target));
        await plan.planWorkspace.openSource(target.source); return;
      }
      if (target.kind === "file" || (attachment && target.status === "preview_missing")) {
        if (fromAddress) throw new Error(TEXTS.addressUnsupported);
        await common.invokeBridge("reveal_path", target.path); return;
      }
      if (state.compare && target.kind === "image" && !fromAddress) {
        let item = state.items.find(value => value.path.toLowerCase() === target.path.toLowerCase());
        if (!item) {
          if (state.items.length >= 64) throw new Error(TEXTS.compareLimit);
          item = { path: target.path, target: target, zoom: 1 }; state.items.push(item); addCard(item); await loadImage(item);
        }
        if (request !== state.request || session !== common.roomScopeKey() || !state.items.includes(item)) return;
        select(item); openPanel(!!target.url);
        if (target.url && item.image.src && !item.status.textContent) { state.firstLink = true; state.firstPending = false; }
        watch(); return;
      }
      const order = await sequenceFor(target, sequence);
      if (request !== state.request || session !== common.roomScopeKey()) return;
      if (target.url && target.kind !== "image") await common.invokeBridge("navigate_artifact", payload({ target: raw }));
      if (request !== state.request || session !== common.roomScopeKey()) return;
      stopWatching(); clearItems(); state.compare = false; state.target = target;
      state.sequence = order;
      state.navigation = {}; state.error = "";
      if (fromAddress) state.editing = false;
      if (!restoring || !web.hasActiveWebService("chatgpt")) openPanel(!restoring && !!target.url && !fromAddress);
      renderSurface(); watch();
      if (target.kind === "image") {
        const item = { path: target.path, target: target, zoom: 1 }; state.items.push(item); addCard(item); select(item);
        if (target.status === "ready") await loadImage(item);
        else item.status.textContent = message(target);
        if (request !== state.request || session !== common.roomScopeKey() || !state.items.includes(item)) return;
        if (item.image.src && !item.status.textContent) { state.firstLink = true; state.firstPending = false; }
        renderSurface();
      }
      if (target.kind === "text") await loadText(target);
    } catch (err) { if (request === state.request && session === common.roomScopeKey()) error(err); }
  }
  async function toggleCompare() {
    state.request++;
    if (state.compare) {
      const target = state.target; stopWatching(); state.compare = false; clearItems();
      if (target && target.kind === "image") await open(literalPath(target.path), true, state.sequence);
      else { state.target = null; renderSurface(); }
    } else {
      const target = state.target; stopWatching(); state.compare = true; clearItems();
      const epoch = state.epoch;
      if (target && target.kind === "image") {
        const item = { path: target.path, target: target, zoom: 1 };
        state.items.push(item); addCard(item); select(item); await loadImage(item);
      } else state.target = null;
      if (epoch !== state.epoch) return;
      renderSurface(); watch();
    }
  }
  function remove(path) {
    const item = state.items.find(value => value.path === path); if (!item) return;
    item.card.remove(); state.items = state.items.filter(value => value !== item);
    if (state.selected === path) {
      const last = state.items[state.items.length - 1]; state.selected = last ? last.path : null; state.target = last ? last.target : null;
    }
    renderSurface();
  }
  function restore() {
    const entry = remembered.get(common.roomScopeKey());
    if (!entry || !entry.path) return null;
    return openTarget(literalPath(entry.path), false, entry.sequence, false, true);
  }
  function goHome() {
    remembered.delete(common.roomScopeKey());
    const urls = typeof web.getConfirmedWebUrls === "function" ? web.getConfirmedWebUrls() : null;
    const url = (urls && urls.left) || (web.DEFAULT_WEB_URLS && web.DEFAULT_WEB_URLS.left) || "";
    if (url) return open(url, true);
  }
  function reset(release) {
    const roomKey = common.roomScopeKey();
    if (state.target && state.target.path) {
      remembered.set(roomKey, { path: state.target.path, sequence: state.compare ? [] : state.sequence.slice() });
    } else if (release || web.hasActiveWebService("chatgpt") || state.target || state.navigation.url) {
      remembered.delete(roomKey);
    }
    state.request++; stopWatching(); clearItems(); state.sequence = []; state.compare = false; state.target = null; state.error = ""; state.navigation = {}; state.resolvingUrl = null; state.editing = false; state.firstPending = false;
    if (release && common.isBackendReady()) common.invokeBridge("navigate_artifact", payload({ action: "release" })).catch(error);
    renderBar(); const surface = el("artifact-surface"); if (surface) surface.hidden = true;
  }
  async function command(action) {
    if (action === "reload" && !state.compare && state.target && state.target.kind === "text") { await loadText(state.target); return; }
    if (action === "reload" && (state.compare || state.target && state.target.kind === "image")) { await Promise.all(state.items.map(loadImage)); return; }
    if (action !== "reload") { state.request++; stopWatching(); clearItems(); state.compare = false; state.target = null; state.resolvingUrl = null; renderSurface(); }
    try { await common.invokeBridge("navigate_artifact", payload({ action: action })); } catch (err) { error(err); }
  }
  function onNavigation(panel) {
    if (!panel || panel.service !== "chatgpt") return;
    if (!state.compare && state.target && (state.target.kind === "image" || state.target.kind === "text")) return;
    const hiddenBefore = nativeHidden();
    const previous = state.navigation;
    state.navigation = panel;
    if (state.firstPending) {
      if (panel.loading && panel.url === state.firstUrl) state.firstStarted = true;
      if (panel.ready && !panel.error && panel.url && (panel.url === state.firstUrl || state.firstStarted)) { state.firstLink = true; state.firstPending = false; }
      else if (panel.error) state.firstPending = false;
    }
    if (!state.compare && !(state.target && state.target.kind === "image") && panel.url && (state.target ? state.target.url && panel.url !== state.target.url : state.resolvingUrl !== panel.url)) {
      const url = panel.url, session = common.roomScopeKey(); stopWatching(); const epoch = state.epoch; state.target = null; state.resolvingUrl = url;
      if (url.startsWith("file:")) {
        let path = new URL(url).pathname; if (/^\/[a-z]:/i.test(path)) path = path.slice(1);
        common.invokeBridge("resolve_artifact", payload({ target: path })).then(result => {
          if (epoch === state.epoch && session === common.roomScopeKey() && state.navigation.url === url) {
            state.target = result.target; state.resolvingUrl = null;
            if (state.target.kind === "text") {
              clearItems(); state.sequence = []; state.error = "";
              loadText(state.target);
            } else state.target.url = url;
            if (state.target.kind === "image") {
              clearItems(); state.sequence = [state.target.path];
              const item = { path: state.target.path, target: state.target, zoom: 1 };
              state.items.push(item); addCard(item); select(item); loadImage(item);
            }
            renderSurface(); watch();
          }
        }).catch(err => {
          if (epoch !== state.epoch || session !== common.roomScopeKey() || state.navigation.url !== url) return;
          state.resolvingUrl = null;
          error(err);
        });
      }
    }
    const mediaChanged = panel.media_error && (!previous.media_error || previous.url !== panel.url ||
      previous.error !== panel.error || previous.ready !== panel.ready || previous.loading !== panel.loading ||
      previous.policy_rejected !== panel.policy_rejected);
    if (mediaChanged || hiddenBefore !== nativeHidden()) renderSurface();
    else renderBar();
  }
  const input = el("artifact-address");
  if (input) {
    input.addEventListener("focus", () => { state.editing = true; });
    input.addEventListener("input", () => { state.editing = true; });
    input.addEventListener("blur", () => { state.editing = false; renderBar(); });
    input.addEventListener("keydown", ev => {
      if (ev.key === "Enter") {
        if (ev.isComposing || ev.keyCode === 229) return;
        ev.preventDefault();
        open(input.value, true);
      }
    });
  }
  function move(direction) {
    if (state.compare) {
      if (state.items.length < 2) return;
      const index = state.items.findIndex(item => item.path === state.selected);
      select(state.items[(index + direction + state.items.length) % state.items.length]);
    } else {
      if (state.sequence.length < 2 || !state.target) return;
      const index = state.sequence.findIndex(path => common.imagePathKey(path) === common.imagePathKey(state.target.path));
      open(state.sequence[(index + direction + state.sequence.length) % state.sequence.length], false, state.sequence);
    }
  }
  function navigateStep(direction) {
    if (webHistoryMode()) {
      if (direction < 0 && state.navigation.can_go_back) command("back");
      else if (direction > 0 && state.navigation.can_go_forward) command("forward");
      return;
    }
    move(direction);
  }
  for (const [id, direction] of [["artifact-prev", -1], ["artifact-next", 1]]) {
    if (el(id)) el(id).addEventListener("click", () => navigateStep(direction));
  }
  for (const [id, direction] of [["artifact-dock-prev", -1], ["artifact-dock-next", 1]]) {
    if (el(id)) el(id).addEventListener("click", () => move(direction));
  }
  const slot = el("web-slot-chatgpt");
  if (slot) slot.addEventListener("keydown", ev => {
    const target = ev.target;
    if (target && (/^(INPUT|TEXTAREA|SELECT)$/.test(target.tagName) || target.isContentEditable)) return;
    if ((ev.key === "ArrowLeft" || ev.key === "ArrowRight") && !ev.altKey && !ev.ctrlKey && !ev.metaKey) {
      ev.preventDefault(); move(ev.key === "ArrowLeft" ? -1 : 1);
    }
  });
  [ ["artifact-reload", "reload"] ].forEach(pair => {
    if (el(pair[0])) el(pair[0]).addEventListener("click", () => command(pair[1]));
  });
  if (el("artifact-home")) el("artifact-home").addEventListener("click", goHome);
  if (el("artifact-compare")) el("artifact-compare").addEventListener("click", toggleCompare);
  if (el("artifact-reveal")) el("artifact-reveal").addEventListener("click", () => {
    if (state.target) common.invokeBridge("reveal_path", state.target.path).catch(error);
  });
  if (el("artifact-external")) el("artifact-external").addEventListener("click", () => {
    const url = state.target && state.target.url || state.navigation.url;
    if (url) common.invokeBridge("open_external", url).catch(error);
  });
  web.artifactPreview = { open: open, openAttachment: openAttachment, toggleCompare: toggleCompare, remove: remove, reset: reset, restore: restore,
    onNavigation: onNavigation, nativeHidden: nativeHidden, poll: poll, state: state, command: command };
  renderBar();
})();
