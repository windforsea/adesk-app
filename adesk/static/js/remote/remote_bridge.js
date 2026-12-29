(function () {
  "use strict";

  const { common, texts, remote } = window.ADesk;
  if (!common.isRemoteScreen()) return;

  const SILENCE_MS = 40000;
  const CHECK_MS = 5000;
  const RETRY_MS = 3000;
  const TIMEOUT_MS = { get_state: 30000, add_attachment: 120000,
    select_room: 60000, select_project_chat: 60000, create_project_chat: 60000 };
  const SELECTIONS = ["select_room", "select_project_chat", "create_project_chat"];
  const prefs = {};
  let source = null;
  let heardAt = 0;
  let retry = null;
  let reread = null;
  let rereadRound = 0;
  let revoked = false;
  let asleep = false;
  let drafts = null;
  let needsFull = false;
  let waiting = 0;
  let waitRound = 0;
  let deferred = [];

  function keepLocalPrefs(state) {
    if (state && state.ui_prefs) Object.assign(state.ui_prefs, prefs);
  }

  function stopReread() {
    rereadRound += 1;
    window.clearTimeout(reread);
    reread = null;
  }

  async function readState() {
    const round = rereadRound;
    const ready = await common.connectBackend();
    if (ready || round !== rereadRound || reread) return;
    reread = window.setTimeout(function () {
      reread = null;
      readState();
    }, RETRY_MS);
  }

  function markRevoked() {
    revoked = true;
    stopReread();
    if (source) source.close();
    source = null;
    remote.showConnection("revoked");
  }

  async function post(url, value, timeout) {
    const options = {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(value)
    };
    if (timeout) options.signal = window.AbortSignal?.timeout?.(timeout);
    const response = await window.fetch(url, options);
    if (response.status === 401) markRevoked();
    const body = await response.json().catch(function (error) {
      if (options.signal?.aborted) throw error;
      return {};
    });
    if (!response.ok) throw new Error(body.error || texts.remote.requestFailed);
    return body;
  }

  function heldVersions() {
    const held = common.stateCache?.held();
    return held?.app_run && held.part_versions ? { run: held.app_run, versions: held.part_versions } : null;
  }

  async function request(method, args) {
    const value = { method: method, args: args };
    const have = method === "get_state" && !needsFull ? heldVersions() : null;
    const body = await post("/call", have ? Object.assign({ have: have }, value) : value, TIMEOUT_MS[method]);
    if (body.partial) {
      keepLocalPrefs(body.partial.parts);
      const merged = common.stateCache.merge(body.partial);
      if (merged && !merged.stale) return merged.state;
      return (await post("/call", value, TIMEOUT_MS[method])).result;
    }
    if (method === "get_state") needsFull = false;
    return body.result;
  }

  function dropDeferred() {
    waitRound += 1;
    waiting = 0;
    deferred = [];
  }

  function finishWaiting(round) {
    window.setTimeout(function () {
      if (round !== waitRound) return;
      waiting -= 1;
      if (waiting) return;
      const events = deferred;
      deferred = [];
      if (events.length) window.localApp.onEvents(events);
    }, 0);
  }

  async function call(method, args) {
    const selecting = SELECTIONS.includes(method);
    const holds = selecting || method === "get_state";
    const round = waitRound;
    if (holds) waiting += 1;
    let result;
    try {
      result = await request(method, args);
    } catch (error) {
      if (selecting && !revoked && !asleep) {
        needsFull = true;
        window.setTimeout(readState, 0);
      }
      throw error;
    } finally {
      if (holds) finishWaiting(round);
    }
    keepLocalPrefs(result);
    keepLocalPrefs(result && result.state);
    return result;
  }

  const api = {
    save_ui_prefs: async function (changes) {
      Object.assign(prefs, changes);
      return { ok: true };
    },
    set_web_workspace: async function () { return { ok: true }; },
    save_report_section: async function () { return { ok: true }; },
    issue_artifact: function (value) { return post("/artifact", value); }
  };
  document.documentElement.getAttribute("data-remote").split(",").filter(Boolean).forEach(function (method) {
    api[method] = function (...args) { return call(method, args); };
  });
  if (!common.isRemotePhone()) {
    Object.assign(api, {
      select_folder: function () { return remote.pickFolder(); },
      open_external: async function (url) {
        window.open(url, "_blank", "noopener,noreferrer");
        return { ok: true };
      },
      window_get_state: async function () { return { ok: true, maximized: false, foreground: document.hasFocus() }; },
      window_toggle_maximize: async function () { return { ok: true }; },
      set_page_zoom: async function () { return { ok: false, unsupported: true }; }
    });
    if (api.save_settings) {
      api.save_settings = async function (payload) {
        const result = await call("save_settings", [payload]);
        if (result?.screen_reload) window.location.reload();
        return result;
      };
    }
  }
  window.pywebview = { api: api };

  function deliver(events) {
    if (events.some(event => event.type === "REMOTE_RESYNC")) {
      readState();
      return;
    }
    events.forEach(function (event) {
      keepLocalPrefs(event.state);
      keepLocalPrefs(event.parts);
    });
    if (waiting) {
      deferred.push(...events.filter(event => event.parts));
      events = events.filter(event => !event.parts);
      if (!events.length) return;
    }
    window.localApp.onEvents(events);
  }

  function scheduleConnect() {
    if (retry || revoked || asleep) return;
    retry = window.setTimeout(function () {
      retry = null;
      connect();
    }, RETRY_MS);
  }

  function connect() {
    if (revoked || asleep) return;
    stopReread();
    dropDeferred();
    if (source) source.close();
    const current = new window.EventSource("/events");
    source = current;
    heardAt = Date.now();
    current.onopen = function () {
      if (source !== current) return;
      heardAt = Date.now();
      remote.showConnection("connected");
      readState();
    };
    current.addEventListener("ping", function () { heardAt = Date.now(); });
    current.onmessage = function (message) {
      if (source !== current) return;
      heardAt = Date.now();
      deliver(JSON.parse(message.data));
    };
    current.onerror = function () {
      if (source !== current) return;
      stopReread();
      remote.showConnection("disconnected");
      if (current.readyState !== window.EventSource.CLOSED) return;
      source = null;
      call("get_state", []).catch(function () {});
      scheduleConnect();
    };
  }

  remote.checkConnection = function () {
    if (!source || Date.now() - heardAt < SILENCE_MS) return;
    remote.showConnection("disconnected");
    connect();
  };
  remote.sleep = function () {
    if (asleep || revoked) return;
    asleep = true;
    window.clearTimeout(retry);
    retry = null;
    stopReread();
    dropDeferred();
    if (source) source.close();
    source = null;
    remote.showConnection("connected");
  };

  remote.wake = function () {
    if (!asleep) return;
    asleep = false;
    connect();
  };

  remote.openRoom = function (projectRoot, roomId) {
    window.localApp.onEvents([{ type: "DECISION_NOTICE_OPEN", project_root: projectRoot, room_id: roomId }]);
  };

  remote.configureDrafts = function (hooks) {
    drafts = hooks;
  };
  remote.readDrafts = function () {
    const items = drafts ? drafts.exportDrafts() : [];
    return items.length ? JSON.stringify(items) : "";
  };
  remote.restoreDrafts = function (items) {
    return drafts ? drafts.importDrafts(items) : false;
  };

  window.setInterval(remote.checkConnection, CHECK_MS);
  document.addEventListener("visibilitychange", function () {
    if (!document.hidden) remote.checkConnection();
  });
  connect();
})();
