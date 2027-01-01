(function () {
  "use strict";

  const { common, texts, git } = window.ADesk;

  let onSignalChanged;
  git.configurePush = function (callback) { onSignalChanged = callback; };
  const TEXTS = texts.gitPush;
  const LIST_SHOWN = 10;
  const FETCH_INTERVAL_MS = 120 * 1000;
  const LOCAL_INTERVAL_MS = 60 * 1000;
  const STALE_INFLIGHT_MS = 150 * 1000;
  const PUSH_BLINK_MS = 6400;

  let lastKey = null;
  let current = null;
  let pushing = false;
  const lastFetchAt = new Map();
  const inFlight = new Map();
  let initialized = false;
  const pendingByRoot = new Map();
  let currentStatusRoot = "";
  let requestId = 0;
  const HUB = texts.hub;
  let merging = false;
  let mergeResult = null;
  let mergeResultId = 0;
  let mergeKey = null;

  function blinking() {
    const previous = pendingByRoot.get(common.projectRoot());
    const sig = signal();
    return !!sig && !!previous && previous.signal === sig && previous.blinkUntil > Date.now();
  }

  function rememberPending() {
    const root = common.projectRoot();
    const previous = pendingByRoot.get(root);
    const sig = signal();
    const status = current && current.status;
    const count = !status ? 0 : sig === "push" ? status.ahead : sig === "behind" ? status.behind : 0;
    const start = !!sig && (!previous || previous.signal !== sig || count > previous.count);
    if (previous && (start || sig !== previous.signal)) window.clearTimeout(previous.timer);
    const next = { signal: sig, count: count,
      blinkUntil: start ? Date.now() + PUSH_BLINK_MS : sig && previous && previous.signal === sig ? previous.blinkUntil : 0,
      timer: previous ? previous.timer : null };
    if (start) {
      next.timer = window.setTimeout(function () {
        const latest = pendingByRoot.get(root);
        latest.blinkUntil = 0;
        if (root === common.projectRoot()) render();
      }, PUSH_BLINK_MS);
    }
    pendingByRoot.set(root, next);
  }

  function button() {
    return document.getElementById("btn-git-push");
  }

  function signal() {
    const status = current && current.status;
    if (!status || currentStatusRoot !== common.projectRoot()) return null;
    if (status.behind > 0) return "behind";
    if (status.ahead > 0) return "push";
    return null;
  }

  function describe() {
    const status = current && current.status;
    if (!status) return "";
    const target = status.branch + " → " + status.upstream;
    let text;
    if (status.behind > 0 && status.ahead > 0) text = TEXTS.diverged(status.ahead, status.behind, TEXTS.divergence);
    else if (status.behind > 0) text = TEXTS.behind(status.behind);
    else if (status.ahead > 0) text = TEXTS.ahead(status.new_branch, target, status.ahead);
    else text = TEXTS.upToDate(target);
    if (current.locked) text += TEXTS.locked;
    if (current.fetch_failed) text += TEXTS.fetchFailed;
    if (status.uncommitted_count > 0) text += TEXTS.uncommitted(status.uncommitted_count);
    return text;
  }

  function compactCounts(status) {
    const count = value => value > 99 ? "99+" : String(value);
    return [status.ahead > 0 && "↑" + count(status.ahead), status.behind > 0 && "↓" + count(status.behind)]
      .filter(Boolean).join("\n");
  }

  function render() {
    const btn = button();
    if (btn) {
      const status = currentStatusRoot === common.projectRoot() && current && current.status;
      btn.classList.remove("has-pending");
      btn.classList.remove("is-behind");
      btn.classList.remove("is-blinking");
      if (!status) {
        btn.hidden = true;
      } else {
        const sig = signal();
        const compact = common.isNarrowRemote();
        btn.hidden = compact && !sig;
        btn.textContent = compact ? compactCounts(status) :
          status.behind > 0 && status.ahead > 0 ? "Git ↑" + status.ahead + " ↓" + status.behind + " !" :
          status.behind > 0 ? "Git ↓" + status.behind : status.ahead > 0 ? "Git ↑" + status.ahead : "Git";
        if (!compact && status.uncommitted_count > 0) {
          const label = btn.textContent;
          const count = document.createElement("span");
          count.className = "git-uncommitted-count";
          count.textContent = String(status.uncommitted_count);
          const suffix = document.createElement("span");
          suffix.textContent = "." + label;
          btn.textContent = "";
          btn.appendChild(count);
          btn.appendChild(suffix);
        }
        if (sig === "push") btn.classList.add("has-pending");
        if (sig === "push" && blinking()) btn.classList.add("is-blinking");
        if (sig === "behind") btn.classList.add("is-behind");
        btn.disabled = pushing || (status.ahead <= 0 && status.behind <= 0);
        const description = describe();
        btn.setAttribute("data-tooltip", description);
        if (compact) btn.setAttribute("aria-label", description);
        else btn.removeAttribute("aria-label");
      }
    }
    renderMerge();
    onSignalChanged?.();
  }

  function shouldFetch(root) {
    return !!root && (!lastFetchAt.has(root) || Date.now() - lastFetchAt.get(root) >= FETCH_INTERVAL_MS);
  }

  async function refresh(fetch, force) {
    const root = common.projectRoot();
    if (!root) return;
    const id = ++requestId;
    const existing = inFlight.get(root);
    const stale = existing && Date.now() - existing.startedAt >= STALE_INFLIGHT_MS;
    let entry = force || stale ? null : existing;
    if (!entry) {
      if (fetch === true) lastFetchAt.set(root, Date.now());
      const promise = (async function () {
        try {
          return await common.invokeBridge("get_push_status", fetch === true);
        } catch (err) {
          return null;
        }
      })();
      entry = { promise: promise, startedAt: Date.now() };
      inFlight.set(root, entry);
    }
    const response = await entry.promise;
    if (inFlight.get(root) === entry) inFlight.delete(root);
    if (id !== requestId || root !== common.projectRoot()) return;
    current = response;
    currentStatusRoot = root;
    rememberPending();
    render();
  }

  function refreshFor(state, options) {
    const root = common.projectRoot(state);
    if (options && options.temporary) {
      if (root !== currentStatusRoot) {
        ++requestId;
        current = null;
        currentStatusRoot = "";
        render();
      }
      return;
    }
    const key = common.projectRefreshKey(state);
    if (key === lastKey) return;
    lastKey = key;
    if (root !== currentStatusRoot || !root) {
      if (root !== currentStatusRoot) ++requestId;
      current = null;
      currentStatusRoot = "";
      render();
    }
    if (!root) return;
    refresh(shouldFetch(root));
  }

  async function push() {
    if (pushing || !current || !current.status) return;
    if (current.status.ahead <= 0 && current.status.behind <= 0) return;
    if (current.status.behind > 0 && current.status.ahead > 0) {
      common.showInputError(common.isNarrowRemote() ? describe() : TEXTS.divergence);
      return;
    }
    pushing = true;
    render();
    const root = common.projectRoot();
    try {
      const existing = inFlight.get(root);
      if (existing && Date.now() - existing.startedAt < STALE_INFLIGHT_MS) await existing.promise;
      if (root !== common.projectRoot()) return;
      await refresh(true);
      const status = current && current.status;
      if (root !== common.projectRoot() || !status) return;
      if (status.behind > 0 && status.ahead > 0) {
        common.showInputError(TEXTS.divergence);
        return;
      }
      const pulling = status.behind > 0;
      if (!pulling && status.ahead <= 0) return;
      if (pulling && status.new_branch) {
        common.showInputError(TEXTS.nothingToPull);
        return;
      }
      const count = pulling ? status.behind : status.ahead;
      const commits = pulling ? status.pull_commits || [] : status.commits;
      const lines = commits.slice(0, LIST_SHOWN).map(function (c) { return "  " + c.hash + " " + c.subject; });
      if (count > LIST_SHOWN) lines.push(TEXTS.moreCommits(count - LIST_SHOWN));
      const intro = status.new_branch
        ? TEXTS.newBranchIntro(status.branch, status.remote)
        : status.branch + " → " + status.upstream + "\n";
      const message = intro + TEXTS.commitCount(pulling, count) + lines.join("\n") +
        (pulling ? TEXTS.confirmPull : TEXTS.confirmPush);
      if (!(await common.confirmDialog(message)) || root !== common.projectRoot()) return;
      const response = await common.invokeBridge(pulling ? "pull_project" : "push_project", root);
      if (root === common.projectRoot()) {
        current = response;
        currentStatusRoot = root;
        rememberPending();
      }
    } catch (err) {
      common.showInputError(err);
      await refresh(false);
    } finally {
      pushing = false;
      render();
    }
  }

  function hubRoom(state) {
    return ((state && state.rooms) || []).find(room => room.hub && !room.deleted_at) || null;
  }

  function mergeBlockReason(status, base) {
    if (status.branch === base) return HUB.mergeOnBase;
    if (status.uncommitted_count > 0) return HUB.mergeDirty;
    if (current.locked) return HUB.mergeTaskRunning;
    return "";
  }

  git._actionButton = function (parent, label, action, tooltip, disabled, handler) {
    const wrap = common.createNode(parent, "span", null, "git-hub-action");
    if (tooltip) wrap.setAttribute("data-tooltip", tooltip);
    const node = common.createNode(wrap, "button", label, "btn btn-secondary btn-sm");
    node.type = "button";
    node.setAttribute("data-action", action);
    node.disabled = disabled;
    node.addEventListener("click", handler);
    return wrap;
  };

  function mergeButton(parent, label, action, reason) {
    git._actionButton(parent, label, action, reason, Boolean(reason) || merging, () => runMerge(action));
  }

  async function copyRequest(text, note) {
    const ok = await common.copyText(text);
    note.textContent = ok ? HUB.requestCopied : HUB.requestCopyFailed;
    note.classList.toggle("is-error", !ok);
  }

  function renderConflict(section, files, base) {
    const box = common.createNode(section, "div", null, "git-hub-conflict");
    common.createNode(box, "strong", HUB.conflictTitle(base));
    const list = common.createNode(box, "ul", null, "git-hub-files");
    files.forEach(file => common.createNode(list, "li", file));
    common.createNode(box, "p", HUB.conflictHint);
    const request = HUB.conflictRequest(base);
    const row = common.createNode(box, "div", null, "git-hub-request");
    common.createNode(row, "code", request, "git-hub-request-text");
    const note = common.createNode(box, "p", "", "git-hub-note");
    git._actionButton(row, HUB.copy, "copy-merge-request", "", false, () => copyRequest(request, note));
  }

  function resultLines(action, response, base) {
    const lines = [];
    if (response.status === "pushed") lines.push(HUB.mergeDone(base, String(response.commit || "").slice(0, 7)));
    else if (response.status === "merged") {
      lines.push(action === "merge_to_base" ? HUB.mergeNeedsConfirm(base) : HUB.baseMerged(base));
    } else if (response.status === "current") lines.push(HUB.baseCurrent(base));
    else if (response.status === "rejected") lines.push(HUB.mergeRejected(base));
    const worktree = response.worktree || {};
    [response.personal_push_error, response.notice_error, worktree.warning || worktree.error]
      .forEach(text => { if (text) lines.push(text); });
    return lines;
  }

  function worktreeStatusFor(root) {
    if (!root || currentStatusRoot !== root) return { state: "loading", data: null };
    if (!current) return { state: "error", data: null };
    return { state: "ready", data: current.worktree || null };
  }

  function renderMerge() {
    const root = common.projectRoot();
    if (git.renderWorktreePanel) git.renderWorktreePanel(worktreeStatusFor(root));
    const section = document.getElementById("git-hub-merge");
    if (!section) return;
    const state = common.getCurrentState() || {};
    const status = currentStatusRoot === root && current && current.status;
    const info = status && current.hub;
    const shared = hubRoom(state);
    const visible = Boolean(info && shared && !(common.activeRoom(state) || {}).hub);
    const update = visible ? common.hubLive(state, shared.id).base_update : null;
    const result = visible && mergeResult && mergeResult.root === root ? mergeResult : null;
    const reason = visible ? mergeBlockReason(status, info.base) : "";
    const key = visible ? JSON.stringify([root, info, reason, merging, update && update.name,
      update && update.commit, result && result.id, HUB.panelTitle]) : "";
    if (key === mergeKey) return;
    mergeKey = key;
    const send = visible && info.has_changes === true;
    const receive = visible && info.behind > 0;
    section.hidden = !(send || receive || (visible && merging) || result);
    section.replaceChildren();
    if (section.hidden) return;
    const base = info.base;
    if (receive) {
      const notice = HUB.baseUpdateRequired(base) + (update && update.name ? " · " + HUB.baseUpdated(update.name, base) : "");
      common.createNode(section, "p", notice, "git-hub-notice");
    }
    if (send || receive) {
      const actions = common.createNode(section, "div", null, "git-hub-actions");
      if (send) mergeButton(actions, HUB.mergeToBase(base), "merge_to_base", reason);
      if (receive) mergeButton(actions, HUB.updateFromBase(base), "update_from_base", reason);
    }
    if (merging) common.createNode(section, "p", HUB.mergeRunning, "git-hub-note");
    if (!result) return;
    if (result.response.status === "conflict") {
      renderConflict(section, result.response.files || [], base);
      return;
    }
    resultLines(result.action, result.response, base)
      .forEach(text => common.createNode(section, "p", text, "git-hub-result"));
  }

  async function runMerge(action) {
    if (merging) return;
    const root = common.projectRoot();
    merging = true;
    mergeResult = null;
    renderMerge();
    try {
      const response = await common.invokeBridge(action);
      if (root === common.projectRoot()) mergeResult = { id: ++mergeResultId, root, action, response };
    } catch (err) {
      common.showInputError(err);
    } finally {
      merging = false;
      renderMerge();
      await refresh(false);
    }
  }

  function setup() {
    if (initialized) return;
    initialized = true;
    const btn = button();
    if (btn) btn.addEventListener("click", push);
    function automaticRefresh() {
      const root = common.projectRoot();
      if (root && !document.hidden && !pushing) refresh(shouldFetch(root));
    }
    window.addEventListener("focus", automaticRefresh);
    if (common.isRemotePhone()) window.addEventListener("resize", render);
    document.addEventListener("visibilitychange", automaticRefresh);
    window.setInterval(automaticRefresh, LOCAL_INTERVAL_MS);
  }

  git.refreshGitPushFor = refreshFor;
  git.refreshGitPush = refresh;
  git.gitPushSignal = signal;
  git.gitPushBlinking = blinking;
  git.gitPushCount = function () { return signal() === "push" ? current.status.ahead : 0; };
  git.gitPushDescription = describe;
  git.setupGitPush = setup;
  git.renderHubMerge = renderMerge;
})();
