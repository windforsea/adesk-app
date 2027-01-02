(function () {
  "use strict";

  const { common, texts, chat } = window.ADesk;

  const pendingToggles = new Set();
  const planReferenceDrafts = Object.create(null);
  const textarea = document.getElementById("chat-textarea");
  const sendButton = document.getElementById("btn-send-message");
  const sendModeLabel = document.querySelector(".send-mode-label");
  const discussionButton = document.getElementById("btn-open-discussion");
  const attachButton = document.getElementById("btn-attach");
  const hubNotice = document.getElementById("composer-hub-notice");
  let sendPending = false;
  let hubBlocked = false;
  let measureCanvas = null;
  let sendMenuButton = null;
  const TEXTS = texts.composer;
  const AUTO_TIPS = TEXTS.autoTips;
  const DELAYED_SEND_MODES = ["nextTurn", "afterRun"];

  function shortcutKeys() {
    if (isPhone()) return null;
    return common.shortcuts && common.shortcuts.keyLabels ? common.shortcuts.keyLabels() : null;
  }

  function fitsInComposerLine(line) {
    if (!textarea || !line) return false;
    const width = textarea.clientWidth || 0;
    if (width <= 0 || typeof window.getComputedStyle !== "function") {
      return !common.isNarrowScreen();
    }
    const style = window.getComputedStyle(textarea);
    const padLeft = parseFloat(style.paddingLeft) || 0;
    const padRight = parseFloat(style.paddingRight) || 0;
    const available = width - padLeft - padRight;
    if (available <= 0) return false;
    if (!measureCanvas) measureCanvas = document.createElement("canvas");
    const ctx = measureCanvas && typeof measureCanvas.getContext === "function"
      ? measureCanvas.getContext("2d") : null;
    if (!ctx) return !common.isNarrowScreen();
    ctx.font = style.font || [style.fontStyle, style.fontWeight, style.fontSize, style.fontFamily].filter(Boolean).join(" ");
    return ctx.measureText(line).width <= available;
  }

  function updateComposerPlaceholder() {
    if (!textarea) return;
    const first = texts.page.composerPlaceholder;
    const keys = shortcutKeys();
    const second = keys ? TEXTS.shortcutPlaceholder(keys) : "";
    textarea.setAttribute("placeholder", second && fitsInComposerLine(second) ? first + "\n" + second : first);
  }

  function renderComposerToggles() {
    const state = common.getCurrentState() || {};
    const room = common.activeRoom(state);
    ["toggle-room-auto", "toggle-room-reset"].forEach(function (id) {
      const button = document.getElementById(id);
      if (!button) return;
      const key = button.getAttribute("data-key");
      const on = common.roomToggle(key);
      button.setAttribute("aria-checked", String(on));
      if (on) button.classList.add("is-on");
      else button.classList.remove("is-on");
      if (id === "toggle-room-auto") {
        button.setAttribute("data-tooltip", on ? AUTO_TIPS.on : AUTO_TIPS.off);
      }
      button.disabled = !room || common.isBackendWaiting() ||
        Boolean(state.runtime_error) || pendingToggles.has(room.id + ":" + key);
    });
    if (!room || common.isBackendWaiting() ||
        Boolean(discussionButton && discussionButton.disabled)) closeSendMenu();
    syncSendMenuButton();
  }

  async function handleRoomToggle(button) {
    if (button.disabled) return;
    const roomId = common.getCurrentState() && common.getCurrentState().active_room_id;
    if (!roomId) return;
    const key = button.getAttribute("data-key");
    const pendingKey = roomId + ":" + key;
    if (pendingToggles.has(pendingKey)) return;
    const next = !common.roomToggle(key);
    const root = common.projectRoot();
    pendingToggles.add(pendingKey);
    button.disabled = true;
    try {
      await common.invokeBridge("set_room_toggle", roomId, key, next);
      const current = common.getCurrentState() || {};
      const room = common.projectRoot(current) === root && common.findRoom(current, roomId);
      if (room) room[key] = next;
    } catch (err) {
      common.showInputError(err);
    } finally {
      pendingToggles.delete(pendingKey);
      renderComposerToggles();
    }
  }

  function isPhone() {
    return Boolean(common.isRemotePhone && common.isRemotePhone());
  }

  function sendMenuBlocked(state) {
    const st = state || common.getCurrentState() || {};
    const room = common.activeRoom(st);
    return isPhone() || !room || common.isBackendWaiting() || Boolean(st.runtime_error)
      || sendPending || chat._isAttachmentBusy() > 0
      || Boolean(sendButton && sendButton.disabled)
      || Boolean(discussionButton && discussionButton.disabled);
  }

  function syncSendMenuButton() {
    if (sendMenuButton) sendMenuButton.disabled = sendMenuBlocked();
  }

  function needsSendMenuButton() {
    return !isPhone() && Boolean(common.isRemoteScreen && common.isRemoteScreen()
      && window.matchMedia?.("(pointer: coarse)")?.matches);
  }

  function closeSendMenu() {
    const menu = document.getElementById("send-menu");
    if (menu) menu.hidden = true;
    if (sendButton) sendButton.setAttribute("aria-expanded", "false");
    if (sendMenuButton) sendMenuButton.setAttribute("aria-expanded", "false");
  }

  function recipientMentions(text) {
    const aliases = new Map(Object.entries((common.getCurrentState() || {}).ai_mention_names || {})
      .flatMap(([ai, names]) => names.map(name => [name, ai])));
    const token = /@([^\s@(),.:;!?]+)(?:\(([^()\r\n]+)\))?/gu;
    const runs = /(?<![\p{L}\p{N}_@])(?:@[^\s@(),.:;!?]+(?:\([^()\r\n]+\))?)+/gu;
    const names = [];
    for (const run of (text || "").matchAll(runs)) {
      for (const match of run[0].matchAll(token)) {
        const ai = aliases.get(match[1].toLowerCase());
        if (ai && !names.includes(ai)) names.push(ai);
      }
    }
    return names;
  }
  chat.recipientMentions = recipientMentions;
  chat.renderRecipient = renderRecipient;

  function renderRecipient() {
    const state = common.getCurrentState() || {};
    const mentions = recipientMentions(textarea.value);
    renderSendMode(state, mentions);
    const button = document.getElementById("btn-recipient");
    const labelEl = document.getElementById("recipient-label");
    if (!button || !labelEl) return;
    const room = common.activeRoom(state);
    const blocked = !room || common.isBackendWaiting() || Boolean(state.runtime_error);
    button.disabled = blocked;

    const agent = chat._effectiveRecipientProfile ? chat._effectiveRecipientProfile(state) : null;
    button.hidden = Boolean(room && room.hub) && !mentions.length;
    button.classList.toggle("has-mention", mentions.length > 0);
    if (mentions.length) {
      const label = TEXTS.mentionPrefix + mentions.map(name => "@" + name).join(", ");
      labelEl.className = "";
      labelEl.textContent = label;
      button.setAttribute("data-tooltip", TEXTS.recipientTooltip(shortcutKeys()));
    } else if (agent) {
      const modelId = agent.model || "";
      const effort = agent.effort || "";
      const shortModel = common.shortModelName(modelId);
      const shortEffort = common.shortEffortLabel(effort);
      const tier = common.modelTier(state, modelId, effort);
      labelEl.className = tier ? "is-tier-" + tier : "";
      labelEl.textContent = "";
      const model = document.createElement("span");
      model.className = "recipient-model";
      model.textContent = shortModel || (shortEffort ? "" : agent.name);
      labelEl.appendChild(model);
      if (shortEffort) {
        labelEl.appendChild(document.createTextNode(shortModel ? " " : ""));
        const effortLabel = document.createElement("span");
        effortLabel.className = "recipient-effort";
        effortLabel.textContent = shortEffort;
        labelEl.appendChild(effortLabel);
      }
      button.setAttribute("data-tooltip", TEXTS.recipientTooltip(shortcutKeys()));
    } else {
      labelEl.className = "";
      labelEl.textContent = TEXTS.noAgent;
      button.setAttribute("data-tooltip", TEXTS.noAgentTooltip);
    }
  }

  function setupComposerHandlers(toggleUsage) {
    updateComposerPlaceholder();
    if (document.fonts && document.fonts.ready && typeof document.fonts.ready.then === "function") {
      document.fonts.ready.then(updateComposerPlaceholder);
    }
    const recipient = document.getElementById("btn-recipient");
    if (recipient) {
      recipient.addEventListener("click", function (e) {
        e.stopPropagation();
        if (recipient.disabled) return;
        closeSendMenu();
        toggleUsage();
      });
    }
    textarea.addEventListener("input", renderRecipient);
    const bottomRow = document.querySelector(".input-bottom-row");
    if (bottomRow) bottomRow.addEventListener("click", function (e) {
      if (e.target.closest("button") || e.target.closest("input") || e.target.closest('[role="menu"]')) return;
      if (textarea) textarea.focus();
    });
    const clearReference = document.getElementById("btn-clear-plan-reference");
    if (clearReference) clearReference.addEventListener("click", function () {
      clearPlanReference(common.roomKey());
      renderPlanReference();
    });
    const clearQuotes = document.getElementById("btn-clear-quote-selection");
    if (clearQuotes) clearQuotes.addEventListener("click", function () { chat.clearMessageSelection(); });
    ["toggle-room-auto", "toggle-room-reset"].forEach(function (id) {
      const button = document.getElementById(id);
      if (button) button.addEventListener("click", function () { handleRoomToggle(button); });
    });
    const button = sendButton;
    const menu = document.getElementById("send-menu");
    if (!button || !menu) return;
    const control = button.closest(".send-split");
    closeSendMenu();
    function openSendMenu() {
      if (sendMenuBlocked()) return;
      menu.hidden = false;
      button.setAttribute("aria-expanded", "true");
      if (sendMenuButton) sendMenuButton.setAttribute("aria-expanded", "true");
    }
    if (needsSendMenuButton() && !sendMenuButton) {
      sendMenuButton = document.createElement("button");
      sendMenuButton.type = "button";
      sendMenuButton.id = "btn-send-menu";
      sendMenuButton.className = "btn btn-secondary btn-send-menu";
      sendMenuButton.setAttribute("aria-controls", "send-menu");
      sendMenuButton.setAttribute("aria-expanded", "false");
      sendMenuButton.setAttribute("aria-haspopup", "menu");
      sendMenuButton.setAttribute("aria-label", texts.remote.sendMenu);
      sendMenuButton.appendChild(common.icon("chevron-down"));
      sendMenuButton.addEventListener("mousedown", function (e) {
        if (document.activeElement === textarea) e.preventDefault();
      });
      sendMenuButton.addEventListener("click", function (e) {
        e.stopPropagation();
        if (menu.hidden) openSendMenu();
        else closeSendMenu();
      });
      control.insertBefore(sendMenuButton, button);
      syncSendMenuButton();
    }
    control.addEventListener("pointerenter", function (e) {
      if (e.pointerType !== "touch") openSendMenu();
    });
    control.addEventListener("pointerleave", function (e) {
      if (e.pointerType !== "touch") closeSendMenu();
    });
    control.addEventListener("focusout", function (e) {
      if (e.relatedTarget && !control.contains(e.relatedTarget)) closeSendMenu();
    });
    button.addEventListener("click", closeSendMenu);
    button.addEventListener("keydown", function (e) {
      if (e.key !== "ArrowDown") return;
      e.preventDefault();
      openSendMenu();
      if (!menu.hidden) discussionButton.focus();
    });
    document.addEventListener("click", function (e) {
      if (!control.contains(e.target)) closeSendMenu();
    });
    document.addEventListener("keydown", function (e) {
      if (e.key === "Escape" && !menu.hidden) {
        closeSendMenu();
        if (menu.contains(document.activeElement)) button.focus();
        e.stopPropagation();
      }
    });
  }

  function readPlanReference(key) {
    return planReferenceDrafts[key];
  }

  function clearPlanReference(key) {
    delete planReferenceDrafts[key];
  }

  function getPendingPlanReference() {
    const state = common.getCurrentState();
    if (!state || !state.active_room_id) return null;
    const key = common.roomKey(state);
    const source = planReferenceDrafts[key];
    return source ? { ...source } : null;
  }

  function renderPlanReference() {
    const chip = document.getElementById("plan-reference-chip");
    const title = document.getElementById("plan-reference-chip-title");
    const source = getPendingPlanReference();
    if (chip) chip.hidden = !source;
    if (title) title.textContent = source ? source.title || source.path || TEXTS.planFallback : "";
  }

  function linkPlanReference(source) {
    const state = common.getCurrentState();
    if (!source || !state || !state.active_room_id) return;
    const key = common.roomKey(state);
    planReferenceDrafts[key] = { ...source, project_root: (state.settings || {}).project_root, room_id: state.active_room_id };
    renderPlanReference();
    if (textarea) textarea.focus();
  }

  function renderQuoteChip() {
    const chip = document.getElementById("quote-selection-chip");
    const label = document.getElementById("quote-selection-chip-label");
    if (!chip || !label) return;
    const state = common.getCurrentState() || {};
    const currentRoot = common.normalizePath(common.projectRoot(state));
    const entries = Object.values(chat.quoteSelectionCounts(state));
    const isCurrentRoom = function (item) {
      return common.normalizePath(item.projectRoot) === currentRoot && item.roomId === state.active_room_id;
    };
    entries.sort(function (a, b) {
      return (isCurrentRoom(a) ? -1 : 0) - (isCurrentRoom(b) ? -1 : 0);
    });
    const total = entries.reduce(function (sum, item) { return sum + item.count; }, 0);
    const other = entries.filter(function (item) { return !isCurrentRoom(item); })
      .reduce(function (sum, item) { return sum + item.count; }, 0);
    chip.hidden = total === 0;
    label.textContent = total === 0 ? "" : TEXTS.quoteChip(total, other);
    chip.setAttribute("data-tooltip", entries.map(function (item) {
      if (isCurrentRoom(item)) return TEXTS.roomCount(TEXTS.currentRoom, item.count);
      const sameProj = common.normalizePath(item.projectRoot) === currentRoot;
      const room = sameProj ? common.findRoom(state, item.roomId) : null;
      const title = (room && room.title) || item.roomTitle || texts.quote.deletedRoom;
      const fullTitle = sameProj || !item.projectName ? title : item.projectName + " · " + title;
      return TEXTS.roomCount(fullTitle, item.count);
    }).join(", "));
  }

  chat._renderQuoteChip = renderQuoteChip;
  chat.getPendingPlanReference = getPendingPlanReference;
  chat.linkPlanReference = linkPlanReference;
  chat.renderPlanReference = renderPlanReference;

  function runSendMode(state, run, request) {
    if (!run) return "send";
    if (run.queue_check_proposal_id) return "afterRun";
    const inputClosed = (state.requests || []).some(q => q.run_id === run.id
      && ((state.request_views || {})[q.id] || {}).process_phase === "cleanup");
    const mode = run.status === common.requestStatus.RUNNING && run.kind !== "task" && !inputClosed
      && (!request || request.input_started !== false) ? run.live_input_mode : "";
    return mode === "same_turn" ? "sameTurn" : mode === "next_turn" ? "nextTurn" : "afterRun";
  }

  function targetSendMode(state, target, mentioned, agents, runs, conversations) {
    const agent = chat._findAgent(agents, target);
    const profile = !mentioned && chat._effectiveRecipientProfile ? chat._effectiveRecipientProfile(state) : agent;
    const chosen = (profile || agent).model;
    const sameCall = (run, model) => (model || (run.agent_profiles || {})[agent.identity]?.model || agent.model) === chosen;
    const request = (state.requests || []).find(q => q.agent_id === target && runs.some(r => r.id === q.run_id)
      && (common.isActiveRequestStatus(q.status) || q.status === common.requestStatus.COMPLETED && !q.process_request_id
        && runs.find(r => r.id === q.run_id).live_input_active) && (q.kind !== "task" || q.continue_session_id)
      && sameCall(runs.find(r => r.id === q.run_id), q.model));
    const run = request ? runs.find(r => r.id === request.run_id)
      : conversations.find(r => (!r.participants || r.participants.includes(agent.identity))
        && sameCall(r) && !(state.requests || []).some(q => q.run_id === r.id));
    return runSendMode(state, run, request);
  }

  function renderSendMode(state, mentions) {
    const relayRuns = (state.requests || []).filter(q => q.kind === "task_relay" && q.status === common.requestStatus.RUNNING).map(q => q.run_id);
    const runs = (state.runs || []).filter(r => r.room_id === state.active_room_id
      && r.kind !== "discussion"
      && (common.isActiveRequestStatus(r.status) || relayRuns.includes(r.id)));
    const agents = (state.settings || {}).agents || [];
    const effective = chat.effectiveRecipientTarget ? chat.effectiveRecipientTarget(state) : "";
    const targets = mentions.length ? agents.filter(a => mentions.includes(a.name)).map(a => a.identity)
      : effective ? [effective] : [];
    const teamOnly = Boolean((common.activeRoom(state) || {}).hub) && !mentions.length;
    const conversations = teamOnly ? [] : runs.filter(r => r.kind !== "task");
    const modes = targets.length ? targets.map(t => targetSendMode(state, t, mentions.length > 0, agents, runs, conversations))
      : conversations.map(r => runSendMode(state, r, null));
    const label = TEXTS.sendModes[new Set(modes).size > 1 ? "perTarget" : modes[0] || "send"];
    const delayed = modes.some(mode => DELAYED_SEND_MODES.includes(mode));
    if (sendButton) {
      sendButton.classList.toggle("is-delayed", delayed);
      sendButton.setAttribute("aria-label", label);
    }
    if (sendModeLabel) sendModeLabel.textContent = delayed ? label : "";
  }

  function renderHubConnection(state) {
    const room = common.activeRoom(state);
    const blocked = Boolean(room && room.hub
      && common.hubLive(state, room.id).connected !== true);
    if (!blocked && !hubBlocked) return;
    hubBlocked = blocked;
    textarea.disabled = blocked;
    discussionButton.disabled = blocked;
    const locked = blocked || sendPending || chat._isAttachmentBusy() > 0;
    sendButton.disabled = locked;
    attachButton.disabled = locked;
    hubNotice.hidden = !blocked;
    syncSendMenuButton();
  }

  function renderInputToolbar(state) {
    renderPlanReference();
    renderQuoteChip();
    chat._restoreRecipient(state);
    renderHubConnection(state);
    renderComposerToggles();
  }

  chat.renderInputToolbar = renderInputToolbar;
  chat.updateComposerPlaceholder = updateComposerPlaceholder;
  chat.setupComposerHandlers = setupComposerHandlers;
  chat.closeSendMenu = closeSendMenu;
  chat._readPlanReference = readPlanReference;
  chat._clearPlanReference = clearPlanReference;
  chat._isSendPending = function () { return sendPending; };
  chat._setSendPending = function (value) { sendPending = value; syncSendMenuButton(); };
})();
