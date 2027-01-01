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
  const DRAFT_STORAGE_KEY = "adesk_remote_drafts";
  const DISPLAY_KEY = "adesk_remote_display";
  const prefs = {};
  const sections = {};
  let anchor = null;
  try {
    const saved = JSON.parse(window.localStorage?.getItem(DISPLAY_KEY) || "{}");
    Object.assign(prefs, saved.prefs);
    Object.assign(sections, saved.sections);
  } catch (_) {
  }

  function saveDisplay() {
    try {
      window.localStorage?.setItem(DISPLAY_KEY, JSON.stringify({ prefs, sections }));
    } catch (_) {
    }
    return { ok: true };
  }

  let source = null;
  let heardAt = 0;
  let retry = null;
  let revoked = false;
  let asleep = false;
  let initialFailed = false;
  let drafts = null;
  let pendingDrafts = !common.isRemotePhone();
  let waiting = 0;
  let waitRound = 0;
  let deferred = [];

  function draftStorage() {
    try {
      return window.sessionStorage || null;
    } catch (_) {
      return null;
    }
  }

  function saveDrafts() {
    const storage = draftStorage();
    if (!storage) return;
    try {
      const value = remote.readDrafts();
      if (value) storage.setItem(DRAFT_STORAGE_KEY, value);
      else if (!pendingDrafts) storage.removeItem(DRAFT_STORAGE_KEY);
    } catch (_) {
    }
  }

  function restoreSavedDrafts() {
    if (!pendingDrafts) return;
    const storage = draftStorage();
    if (!storage) {
      pendingDrafts = false;
      return;
    }
    let raw = "";
    try {
      raw = storage.getItem(DRAFT_STORAGE_KEY) || "";
    } catch (_) {
      pendingDrafts = false;
      return;
    }
    if (!raw) {
      pendingDrafts = false;
      return;
    }
    let items;
    try {
      items = JSON.parse(raw);
    } catch (_) {
      try { storage.removeItem(DRAFT_STORAGE_KEY); } catch (_) {}
      pendingDrafts = false;
      return;
    }
    if (!Array.isArray(items)) {
      try { storage.removeItem(DRAFT_STORAGE_KEY); } catch (_) {}
      pendingDrafts = false;
      return;
    }
    if (remote.restoreDrafts(items)) {
      try { storage.removeItem(DRAFT_STORAGE_KEY); } catch (_) {}
      pendingDrafts = false;
    }
  }

  function keepLocalPrefs(state) {
    if (state?.ui_prefs) Object.assign(state.ui_prefs, prefs);
    if (state?.settings && Object.keys(sections).length) {
      state.settings.report_sections_open = { ...state.settings.report_sections_open, ...sections };
    }
  }

  function markRevoked() {
    revoked = true;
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
    if (method === "load_older_messages" && anchor && !args[0]?.cursor &&
        anchor.room_id === args[0]?.room_id && anchor.project_root === args[0]?.project_root) {
      args = [{ ...args[0], cursor: { before_id: anchor.start_id } }];
    }
    const value = { method: method, args: args };
    const have = method === "get_state" ? heldVersions() : null;
    const body = await post("/call", have ? Object.assign({ have: have }, value) : value, TIMEOUT_MS[method]);
    if (body.partial) {
      keepLocalPrefs(body.partial.parts);
      const merged = common.stateCache.merge(body.partial);
      if (merged && !merged.stale) return merged.state;
      return (await post("/call", value, TIMEOUT_MS[method])).result;
    }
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
      if (events.length && window.localApp?.onEvents) {
        window.localApp.onEvents(events);
        if (pendingDrafts && events.some(event => event.state || event.parts)) restoreSavedDrafts();
      }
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
      if (method === "get_state" && !common.isBackendReady()) initialFailed = true;
      throw error;
    } finally {
      if (holds) finishWaiting(round);
    }
    if (method === "get_state") initialFailed = false;
    keepLocalPrefs(result);
    keepLocalPrefs(result && result.state);
    if (pendingDrafts && method === "get_state") window.setTimeout(restoreSavedDrafts, 0);
    return result;
  }

  const api = {
    save_ui_prefs: async function (changes) {
      Object.assign(prefs, changes);
      return saveDisplay();
    },
    save_report_section: async function (key, opened) {
      sections[key] = opened;
      return saveDisplay();
    },
    set_feed_anchor: async function (value) {
      anchor = value.start_id ? value : null;
      return { ok: true };
    },
    select_folder: function () { return remote.pickFolder(); },
    open_external: async function (url) {
      window.open(url, "_blank", "noopener,noreferrer");
      return { ok: true };
    },
    window_get_state: async function () { return { ok: true, maximized: false, foreground: document.hasFocus() }; },
    set_page_zoom: async function () { return { ok: false, unsupported: true }; },
    issue_artifact: function (value) { return post("/artifact", value); }
  };
  document.documentElement.getAttribute("data-remote").split(",").filter(Boolean).forEach(function (method) {
    api[method] = function (...args) { return call(method, args); };
  });
  if (api.save_settings) {
    api.save_settings = async function (payload) {
      const result = await call("save_settings", [payload]);
      if (result?.screen_reload) window.location.reload();
      return result;
    };
  }
  if (!common.isRemotePhone()) window.addEventListener("pagehide", saveDrafts);
  window.pywebview = { api: api };

  function deliver(events) {
    events.forEach(function (event) {
      keepLocalPrefs(event.state);
      keepLocalPrefs(event.parts);
    });
    if (waiting) {
      const immediate = [];
      events.forEach(function (event) {
        if (event.type === "ERROR") immediate.push(event);
        else if (deferred.length || event.parts) deferred.push(event);
        else immediate.push(event);
      });
      if (!immediate.length) return;
      events = immediate;
    }
    if (!window.localApp?.onEvents) return;
    window.localApp.onEvents(events);
    const hasState = events.some(event => event && (event.state || event.parts));
    if (pendingDrafts && hasState) restoreSavedDrafts();
    if (initialFailed && hasState && !common.isBackendReady() && !revoked && !asleep) {
      initialFailed = false;
      common.connectBackend();
    }
  }

  function scheduleConnect() {
    if (retry || revoked || asleep) return;
    retry = window.setTimeout(function () {
      retry = null;
      connect();
    }, RETRY_MS);
  }

  function eventsUrl() {
    const have = heldVersions();
    return have ? "/events?have=" + encodeURIComponent(JSON.stringify(have)) : "/events";
  }

  function connect() {
    if (revoked || asleep) return;
    dropDeferred();
    if (source) source.close();
    const current = new window.EventSource(eventsUrl());
    source = current;
    heardAt = Date.now();
    current.onopen = function () {
      if (source !== current) return;
      heardAt = Date.now();
      remote.showConnection("connected");
    };
    current.addEventListener("ping", function () { heardAt = Date.now(); });
    current.onmessage = function (message) {
      if (source !== current) return;
      heardAt = Date.now();
      deliver(JSON.parse(message.data));
    };
    current.onerror = function () {
      if (source !== current) return;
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
