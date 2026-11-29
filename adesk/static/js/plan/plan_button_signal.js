(function () {
  "use strict";

  const { common, plan } = window.ADesk;
  let active = null;

  function owners(state) {
    const map = new Map();
    for (const p of (state.proposals || [])) {
      if (typeof p.plan_path !== "string") continue;
      map.set(p.plan_path, (map.get(p.plan_path) || "") + "|" + p.id + "@" + (p.updated_at || ""));
    }
    return map;
  }

  function paint() {
    const button = document.getElementById("btn-trigger-plan");
    if (!button) return;
    const lit = !!(active && active.pending);
    if (lit && !button.classList.contains("has-update")) common.markSignalPhase(button);
    button.classList.toggle("has-update", lit);
  }

  function acknowledge() {
    if (active) { active.pending = false; active.acknowledged++; }
    paint();
  }

  function refresh(scope) {
    const acknowledged = scope.acknowledged;
    scope.queue = scope.queue.then(async () => {
      if (active !== scope) return;
      const result = await common.invokeBridge("list_plan_files");
      if (active !== scope || !result || !Array.isArray(result.files)) return;
      const files = new Map();
      const current = owners(scope.state);
      for (const file of result.files) {
        if (typeof file.path !== "string" || !/^adk\/plans\/[^/]+\.md$/i.test(file.path)
            || file.path.toLowerCase().endsWith(".board.md")) continue;
        if (file.error || !Number.isFinite(file.mtime_ns) || !Number.isFinite(file.size)) {
          if (scope.files && scope.files.has(file.path)) files.set(file.path, scope.files.get(file.path));
          continue;
        }
        const version = file.mtime_ns + ":" + file.size;
        files.set(file.path, version);
        const excluded = scope.owners && scope.owners.get(file.path) !== current.get(file.path);
        if (scope.files && scope.files.get(file.path) !== version && !excluded
            && acknowledged === scope.acknowledged && !plan.planWorkspace.isOpen()) scope.pending = true;
      }
      scope.files = files;
      scope.owners = current;
      paint();
    }).catch(() => {});
    return scope.queue;
  }

  function observe(state) {
    if (state.runtime_error) return active && active.queue;
    const key = common.roomScopeKey(state);
    const requests = (state.requests || []).filter(q => q.room_id === state.active_room_id);
    const statuses = new Map(requests.map(q => [q.id, q.status]));
    if (!active || active.key !== key) {
      active = { key, files: null, owners: null, statuses, pending: false, acknowledged: 0,
        state, revision: state.revision || 0, queue: Promise.resolve(), initialized: false };
      paint();
    } else {
      if (state.revision !== undefined && state.revision < active.revision) return active.queue;
      active.revision = state.revision || active.revision;
      active.state = state;
    }
    const api = window.pywebview && window.pywebview.api;
    if (!api || typeof api.list_plan_files !== "function"
        || common.isBackendWaiting()) {
      active.statuses = statuses;
      return active.queue;
    }
    if (!active.initialized) {
      active.initialized = true;
      refresh(active);
    }
    for (const request of requests) {
      if (common.isTerminalStatus(request.status) && !common.isTerminalStatus(active.statuses.get(request.id))) refresh(active);
    }
    active.statuses = statuses;
    return active.queue;
  }

  plan.planButtonSignal = { observe, acknowledge };
})();
