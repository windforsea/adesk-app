(function () {
  "use strict";

  const { common, texts } = window.ADesk;


  const DATE_LOCALES = { ja: "ja", zh: "zh-CN", es: "es" };
  common.dateLocale = DATE_LOCALES[document.documentElement.lang];
  let currentState = null;
  const inputErrorBar = document.getElementById("input-error-bar");

  common.getCurrentState = function () { return currentState; };
  common.setCurrentState = function (state) { currentState = state; };
  common._writeInputError = function (message, asMarkup = false) {
    if (!inputErrorBar) return;
    if (asMarkup) inputErrorBar.innerHTML = message;
    else inputErrorBar.textContent = message;
    inputErrorBar.style.display = "block";
  };
  common.clearInputError = function () {
    if (!inputErrorBar) return;
    inputErrorBar.style.display = "none";
    inputErrorBar.replaceChildren();
  };

  function showInputError(err) {
    const msg = (err && err.message) ? err.message : String(err);
    inputErrorBar.textContent = "";
    inputErrorBar.appendChild(document.createElement("span")).textContent = msg;
    const close = document.createElement("button");
    close.type = "button";
    close.className = "input-error-close";
    close.title = texts.page.close;
    close.setAttribute("aria-label", texts.page.close);
    close.addEventListener("click", common.clearInputError);
    inputErrorBar.appendChild(close);
    inputErrorBar.style.display = "block";
  }

  common.showInputError = showInputError;

  function generateUUID() {
    if (typeof window.crypto?.randomUUID === "function") return window.crypto.randomUUID();
    return "xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx".replace(/[xy]/g, function (c) {
      const r = (Math.random() * 16) | 0;
      const v = c === "x" ? r : (r & 0x3) | 0x8;
      return v.toString(16);
    });
  }

  function escapeHTML(str) {
    if (!str) return "";
    return String(str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#039;");
  }

  function validateWebUrl(urlStr, defaultUrl) {
    if (!urlStr || typeof urlStr !== "string" || !urlStr.trim()) {
      return { valid: true, url: defaultUrl, error: null };
    }
    const validationTexts = texts.validation;
    const trimmed = urlStr.trim();
    if (/[\x00-\x1F\x7F\s]/.test(trimmed)) {
      return { valid: false, url: null, error: validationTexts.urlWhitespace };
    }
    let parsed;
    try {
      parsed = new URL(trimmed);
    } catch (_) {
      return { valid: false, url: null, error: validationTexts.urlFormat };
    }
    if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
      return { valid: false, url: null, error: validationTexts.urlProtocol };
    }
    if (!parsed.hostname) {
      return { valid: false, url: null, error: validationTexts.urlHost };
    }
    if (parsed.port) {
      const portNum = parseInt(parsed.port, 10);
      if (isNaN(portNum) || portNum <= 0 || portNum > 65535) {
        return { valid: false, url: null, error: validationTexts.urlPort };
      }
    }
    return { valid: true, url: trimmed, error: null };
  }

  function projectRoot(state) {
    const st = state === undefined ? currentState : state;
    return (st && st.settings && st.settings.project_root) || "";
  }

  function getDraftKey(root, roomId) {
    return (root || "") + "::" + (roomId || "");
  }

  function roomKey(state) {
    const st = state === undefined ? currentState : state;
    return getDraftKey(projectRoot(st), st && st.active_room_id);
  }

  function roomScopeKey(state) {
    const st = state === undefined ? currentState : state;
    return JSON.stringify([projectRoot(st), (st && st.active_room_id) || ""]);
  }

  function findRoom(state, roomId) {
    const st = state === undefined ? currentState : state;
    if (!st || !roomId) return undefined;
    return (st.rooms || []).find(function (r) {
      return r && r.id === roomId && !r.deleted_at;
    });
  }

  function activeRoom(state) {
    const st = state === undefined ? currentState : state;
    return st ? findRoom(st, st.active_room_id) : undefined;
  }

  function normalizePath(value) {
    return String(value || "").replace(/\\/g, "/").replace(/\/+$/, "");
  }

  function pathKey(value) {
    const normalized = normalizePath(value);
    return /^[A-Za-z]:/.test(normalized) ? normalized.toLowerCase() : normalized;
  }

  function pathBase(value) {
    const normalized = normalizePath(value);
    if (!normalized) return "";
    const parts = normalized.split("/");
    return parts[parts.length - 1] || normalized;
  }

  function projectRefreshKey(state) {
    const root = projectRoot(state);
    const proposals = (state && state.proposals) || [];
    return root + "|" + proposals.map(function (p) { return p.id + ":" + p.status; }).join(",") +
      "|" + ((state && state.locks) || []).length;
  }

  const requestStatus = Object.freeze({
    QUEUED: "queued",
    RUNNING: "running",
    COMPLETED: "completed",
    FAILED: "failed",
    CANCELLED: "cancelled",
    INTERRUPTED: "interrupted",
    QUESTION: "question",
  });
  const ACTIVE_REQUEST_STATUSES = [requestStatus.QUEUED, requestStatus.RUNNING];
  const STOPPED_STATUSES = [requestStatus.FAILED, requestStatus.CANCELLED, requestStatus.INTERRUPTED];

  function isActiveRequestStatus(status) {
    return ACTIVE_REQUEST_STATUSES.includes(status);
  }

  function isStoppedStatus(status) {
    return STOPPED_STATUSES.includes(status);
  }

  function isTerminalStatus(status) {
    return status === requestStatus.COMPLETED || isStoppedStatus(status);
  }

  function workerName(state, fallback = texts.defaults.worker) {
    const st = state === undefined ? currentState : state;
    const worker = st && st.settings && st.settings.worker;
    return worker || fallback;
  }

  function formatTokensK(count) {
    return count >= 1000 ? Math.round(count / 1000) + "K" : String(count);
  }

  function createNode(parent, tag, text, className) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = text;
    if (parent) parent.appendChild(node);
    return node;
  }

  function cardButton(parent, label, dataName, action, primary, handler) {
    const node = createNode(parent, "button", label, "btn btn-secondary btn-sm");
    node.classList.add(primary ? "card-action-primary" : "card-action-secondary");
    node.type = "button";
    node.setAttribute(dataName, action);
    node.disabled = common.isBackendWaiting();
    node.addEventListener("click", handler);
    return node;
  }

  function bindLinkAction(el, handler, label) {
    el.classList.add("md-action");
    el.setAttribute("role", "link");
    el.setAttribute("tabindex", "0");
    if (label) el.setAttribute("aria-label", label);
    el.addEventListener("click", function (ev) {
      if (ev && typeof ev.stopPropagation === "function") ev.stopPropagation();
      handler();
    });
    el.addEventListener("keydown", function (ev) {
      if (ev && (ev.key === "Enter" || ev.key === " ")) {
        if (typeof ev.preventDefault === "function") ev.preventDefault();
        handler();
      }
    });
  }

  function isElementOrDescendant(parent, target) {
    return Boolean(parent && target && parent.contains(target));
  }

  function distanceToEnd(el) {
    return el.scrollHeight - el.scrollTop - (el.clientHeight || 0);
  }

  async function copyText(text) {
    const value = String(text == null ? "" : text);
    const clipboard = window.navigator && window.navigator.clipboard;
    try {
      if (clipboard && clipboard.writeText) {
        await clipboard.writeText(value);
        return true;
      }
    } catch (err) {
    }
    const area = document.createElement("textarea");
    area.value = value;
    area.style.position = "fixed";
    area.style.opacity = "0";
    (document.querySelector("dialog:modal") || document.body).appendChild(area);
    area.select();
    let ok = false;
    try {
      ok = typeof document.execCommand === "function" && document.execCommand("copy");
    } catch (err) {
      ok = false;
    }
    area.remove();
    return ok;
  }

  common.syncOptionalAttribute = function (element, name, value) {
    const current = element.getAttribute(name);
    if (value) {
      if (current !== value) element.setAttribute(name, value);
    } else if (current !== null) element.removeAttribute(name);
  };

  function syncChildren(parent, wanted, { keepFocus = false } = {}) {
    const keep = new Set(wanted);
    Array.from(parent.children).forEach(function (child) {
      if (!keep.has(child)) child.remove();
    });
    const focused = keepFocus ? document.activeElement : null;
    wanted.forEach(function (child, index) {
      const current = parent.children[index];
      if (current !== child) parent.insertBefore(child, current || null);
    });
    if (focused && document.activeElement !== focused && parent.contains(focused)) {
      focused.focus({ preventScroll: true });
    }
  }

  function showStatus(element, text, error = false) {
    element.textContent = text || "";
    element.classList.toggle("is-error", Boolean(error));
    element.hidden = !text;
  }

  common.syncChildren = syncChildren;
  common.showStatus = showStatus;
  common.generateUUID = generateUUID;
  common.copyText = copyText;
  common.agentDisplayName = function (identity) {
    return String(identity || "AI").replace(/\([0-9a-f]{64}\)$/, "");
  };
  common.roomToggle = function (key, room) {
    if (room === undefined) {
      room = activeRoom(currentState);
    }
    return !!room && typeof room === "object" && room[key] === true;
  };
  function rootCssReader() {
    const root = typeof document !== "undefined" ? document.documentElement : null;
    const style = root && typeof window.getComputedStyle === "function" ? window.getComputedStyle(root) : null;
    return name => style && typeof style.getPropertyValue === "function"
      ? String(style.getPropertyValue(name)).trim() : "";
  }
  let signalPeriodMs = 0;
  function signalBlinkPeriodMs() {
    if (signalPeriodMs) return signalPeriodMs;
    const raw = rootCssReader()("--signal-blink-period");
    const match = /^(\d+(?:\.\d+)?)(ms|s)$/.exec(raw);
    if (match) signalPeriodMs = Number(match[1]) * (match[2] === "s" ? 1000 : 1);
    return signalPeriodMs;
  }
  const TITLEBAR_HEIGHT_FALLBACK_PX = 34;
  let titlebarHeight = null;
  function titlebarHeightPx() {
    if (titlebarHeight !== null) return titlebarHeight;
    const value = parseFloat(rootCssReader()("--titlebar-height"));
    if (Number.isFinite(value)) titlebarHeight = value;
    return titlebarHeight ?? TITLEBAR_HEIGHT_FALLBACK_PX;
  }
  function markSignalPhase(el) {
    if (!el || !el.style) return;
    const period = signalBlinkPeriodMs();
    el.style.setProperty("--signal-phase", period ? -(Date.now() % period) + "ms" : "0ms");
  }

  common.markSignalPhase = markSignalPhase;
  common.titlebarHeightPx = titlebarHeightPx;
  common.rootCssReader = rootCssReader;
  common.escapeHTML = escapeHTML;
  common.validateWebUrl = validateWebUrl;
  common.projectRoot = projectRoot;
  common.getDraftKey = getDraftKey;
  common.roomKey = roomKey;
  common.roomScopeKey = roomScopeKey;
  common.findRoom = findRoom;
  common.activeRoom = activeRoom;
  common.normalizePath = normalizePath;
  common.pathKey = pathKey;
  common.pathBase = pathBase;
  common.projectRefreshKey = projectRefreshKey;
  common.requestStatus = requestStatus;
  common.isActiveRequestStatus = isActiveRequestStatus;
  common.isStoppedStatus = isStoppedStatus;
  common.isTerminalStatus = isTerminalStatus;
  common.workerName = workerName;
  common.formatTokensK = formatTokensK;
  common.errorText = function (err) {
    return err && err.message ? err.message : String(err || "");
  };

  common.field = function (parent, id, label, tag = "input") {
    const row = createNode(parent, "div", null, "hub-field");
    const caption = createNode(row, "label", label);
    caption.setAttribute("for", id);
    const input = createNode(row, tag, null, tag === "select" ? "form-select" : "form-input");
    input.id = id;
    if (tag === "input") {
      input.autocomplete = "off";
      input.spellcheck = false;
    }
    return { row, input };
  };

  function fillRegion(select, currentEl, result) {
    if (!Array.isArray(result && result.regions)) return;
    const region = result.region;
    const isObject = region && typeof region === "object";
    const value = isObject ? String(region.code || "") : String(region || "");
    const matched = value ? result.regions.find(item => item.code === value) : null;
    const name = (isObject && region.name) || (matched && matched.name) || value || texts.hub.unknown;
    if (currentEl) currentEl.textContent = texts.hub.currentRegion(name);
    select.replaceChildren();
    createNode(select, "option", texts.hub.measureRegion).value = "auto";
    for (const item of result.regions) {
      createNode(select, "option", item.name).value = item.code;
    }
    select.value = result.regions.some(item => item.code === value) ? value : "auto";
  }

  common.fillRegion = fillRegion;
  common.createNode = createNode;
  common.cardButton = cardButton;
  common.bindLinkAction = bindLinkAction;
  common.isElementOrDescendant = isElementOrDescendant;
  common.distanceToEnd = distanceToEnd;
})();
