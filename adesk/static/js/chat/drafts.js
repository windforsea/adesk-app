(function () {
  "use strict";

  const { common, texts, chat, rooms } = window.ADesk;

  const chatDrafts = {};
  const draftScrolls = {};
  const draftRooms = {};
  const selectedMessageIds = new Set();
  const selectedMessages = new Map();
  const textarea = document.getElementById("chat-textarea");

  let hasRenderedDraft = false;
  let lastRenderedRoomId = null;
  let lastRenderedProjectRoot = null;

  function quoteRoomKey(projectRoot, roomId) {
    return JSON.stringify([common.normalizePath(projectRoot || ""), roomId || ""]);
  }

  function quoteContext(state, message, roomId, storedTitleFirst = false) {
    const root = message.project_root || common.projectRoot(state) || "";
    const room = common.findRoom(state, roomId);
    const liveTitle = room && room.title;
    const title = storedTitleFirst ? message.room_title || liveTitle : liveTitle || message.room_title;
    return { project_root: root, project_name: message.project_name || common.pathBase(root), room_title: title || "" };
  }

  function selectedQuoteMessages(state) {
    const currentRoot = common.normalizePath(common.projectRoot(state));
    const current = new Map(((state && state.messages) || []).map(function (m) { return [m.id, m]; }));
    return Array.from(selectedMessageIds).map(function (id) {
      const saved = selectedMessages.get(id);
      const live = current.get(id);
      if (live && (!saved || !saved.project_root || common.normalizePath(saved.project_root) === currentRoot)) {
        if (!saved) return live;
        return Object.assign({}, saved, live, quoteContext(state, saved, live.room_id));
      }
      return saved || live;
    }).filter(function (m) { return m && !m.deleted_at; });
  }

  function quoteSelectionCounts(state) {
    const byRoom = Object.create(null);
    const groups = new Set();
    const worker = common.workerName(state, null);
    const fallbackRoot = common.projectRoot(state) || "";
    const currentRoot = common.normalizePath(fallbackRoot);
    const sameProject = root => !root || !currentRoot || root === currentRoot;
    selectedQuoteMessages(state).forEach(function (m) {
      const mRoot = m.project_root || fallbackRoot;
      const normRoot = common.normalizePath(mRoot);
      const key = chat._progressGroupKey(m, worker, state);
      if (key) {
        const gKey = normRoot + "::" + m.room_id + key;
        if (groups.has(gKey)) return;
        groups.add(gKey);
      }
      const roomKey = quoteRoomKey(mRoot, m.room_id);
      if (!byRoom[roomKey]) {
        const room = sameProject(normRoot) ? common.findRoom(state, m.room_id) : null;
        byRoom[roomKey] = {
          projectRoot: mRoot,
          projectName: m.project_name || common.pathBase(mRoot),
          roomId: m.room_id,
          roomTitle: (room && room.title) || m.room_title || "",
          count: 0
        };
      }
      byRoom[roomKey].count += 1;
    });
    return byRoom;
  }

  function quoteTime(iso) {
    const d = new Date(iso || "");
    if (isNaN(d.getTime())) return "";
    const p = function (n) { return String(n).padStart(2, "0"); };
    return " · " + p(d.getMonth() + 1) + "-" + p(d.getDate()) + " " + p(d.getHours()) + ":" + p(d.getMinutes());
  }

  function sanitizeQuotedBody(raw) {
    let fence = "";
    return String(raw || "").trim().replace(/@/g, "@​").split(/\r?\n/).map(function (line) {
      const m = line.match(/^[ \t]*(`{3,}|~{3,})/);
      if (m) {
        if (!fence) fence = m[1];
        else if (m[1][0] === fence[0] && m[1].length >= fence.length && /^[ \t]*[`~]+[ \t]*$/.test(line)) fence = "";
      } else if (!fence && /^[ \t]*-{3,}[ \t]*$/.test(line)) {
        return line.replace(/-{3,}/, "···");
      }
      return line;
    }).join("\n   ");
  }

  function withQuotedMessages(text) {
    const state = common.getCurrentState();
    const quoted = selectedQuoteMessages(state).sort(function (a, b) {
      return new Date(a.created_at || 0) - new Date(b.created_at || 0);
    });
    if (quoted.length === 0) return { text: text, count: 0, ids: [], sources: {} };
    const fallbackRoot = common.projectRoot(state) || "";
    const currentRoot = common.normalizePath(fallbackRoot);
    const sources = {};
    const lines = quoted.map(function (m, i) {
      const mRoot = m.project_root || fallbackRoot;
      const normRoot = common.normalizePath(mRoot);
      const sameProj = !normRoot || !currentRoot || normRoot === currentRoot;
      const rTitle = sameProj
        ? ((common.findRoom(state, m.room_id) || {}).title || m.room_title || texts.quote.deletedRoom)
        : (m.room_title || texts.quote.deletedRoom);
      let location = "";
      if (!sameProj) {
        const pName = m.project_name || common.pathBase(mRoot);
        location = texts.quote.projectPrefix + pName + texts.quote.roomPrefix + rTitle;
      } else if (m.room_id !== state.active_room_id) {
        location = texts.quote.roomPrefix + rTitle;
      }
      const source = {};
      if (mRoot) source.project_root = mRoot;
      if (m.room_id) source.room_id = m.room_id;
      if (m.archive_file) source.archive_file = m.archive_file;
      if (Object.keys(source).length) sources[m.id] = source;
      const head = (i + 1) + ". [" + common.agentDisplayName(m.sender).replace(/@/g, "@​") + quoteTime(m.created_at) + location + "]";
      return head + "\n   " + sanitizeQuotedBody(m.text);
    });
    return { text: texts.quote.header + "\n" + lines.join("\n\n---\n\n") + "\n\n---\n" + text, count: quoted.length, ids: quoted.map(m => m.id), sources: sources };
  }

  function refreshMessageSelection() {
    chat._renderQuoteChip();
    if (common.getCurrentState()) rooms.renderRoomList(common.getCurrentState());
  }

  function deselectMessages(ids) {
    if (!ids.length) return;
    ids.forEach(id => setMessageSelected(id, false));
    document.querySelectorAll(".message-select").forEach(function (box) {
      const card = box.closest(".message-card");
      const shown = card && card._progressGroupIds && card._progressGroupIds.length
        ? card._progressGroupIds : [box.getAttribute("data-message-id")];
      if (box.checked) box.checked = shown.some(id => selectedMessageIds.has(id));
    });
    refreshMessageSelection();
  }

  function clearMessageSelection() {
    selectedMessageIds.clear();
    selectedMessages.clear();
    document.querySelectorAll(".message-select").forEach(function (box) { box.checked = false; });
    refreshMessageSelection();
  }

  function saveDraftFor(projectRoot, roomId) {
    if (!roomId || !textarea) return;
    const key = common.getDraftKey(projectRoot, roomId);
    chatDrafts[key] = textarea.value || "";
    draftRooms[key] = { project: projectRoot || "", room: roomId };
    draftScrolls[key] = textarea.scrollTop;
  }

  function saveCurrentDraft() {
    const state = common.getCurrentState();
    if (state) saveDraftFor(common.projectRoot(), state.active_room_id);
  }

  function hasText(value) {
    return typeof value === "string" && value.trim() !== "";
  }

  function exportDrafts() {
    saveCurrentDraft();
    const state = common.getCurrentState();
    const currentKey = state ? common.roomKey(state) : null;
    const currentRoot = state ? common.normalizePath(common.projectRoot(state)) : "";
    const liveRooms = state && Array.isArray(state.rooms)
      ? new Set(state.rooms.filter(room => room && !room.deleted_at).map(room => room.id))
      : null;
    return Object.keys(draftRooms).filter(function (key) {
      if (!hasText(chatDrafts[key])) return false;
      const entry = draftRooms[key];
      if (liveRooms && common.normalizePath(entry.project) === currentRoot) {
        return liveRooms.has(entry.room);
      }
      return true;
    }).map(function (key) {
      return { project: draftRooms[key].project, room: draftRooms[key].room, text: chatDrafts[key], current: key === currentKey };
    });
  }

  function importDrafts(items) {
    const state = common.getCurrentState();
    if (!common.isBackendReady() || !state) return false;
    const currentKey = common.roomKey(state);
    (items || []).forEach(function (item) {
      if (!item || !item.room || !hasText(item.text)) return;
      const project = item.project || "";
      const key = common.getDraftKey(project, item.room);
      if (key !== currentKey) {
        if (hasText(chatDrafts[key])) return;
        chatDrafts[key] = item.text;
        draftRooms[key] = { project: project, room: item.room };
      } else if (textarea && !hasText(textarea.value)) {
        textarea.value = item.text;
        textarea.dispatchEvent(new window.Event("input"));
        saveDraftFor(project, item.room);
      }
    });
    return true;
  }

  function restoreDraft(projectRoot, roomId) {
    if (!textarea) return;
    const key = common.getDraftKey(projectRoot, roomId);
    textarea.value = chatDrafts[key] !== undefined ? chatDrafts[key] : "";
    textarea.scrollTop = draftScrolls[key] || 0;
    chat.renderRecipient();
  }

  function switchRenderedDraft(state) {
    const nextRoot = common.projectRoot(state);
    if (hasRenderedDraft && (lastRenderedRoomId !== state.active_room_id ||
        lastRenderedProjectRoot !== nextRoot) && textarea) {
      saveDraftFor(lastRenderedProjectRoot, lastRenderedRoomId);
      restoreDraft(nextRoot, state.active_room_id);
    }
    lastRenderedRoomId = state.active_room_id;
    lastRenderedProjectRoot = nextRoot;
    hasRenderedDraft = true;
  }

  function setMessageSelected(id, checked, message) {
    if (!checked) {
      selectedMessageIds.delete(id);
      selectedMessages.delete(id);
      return;
    }
    selectedMessageIds.add(id);
    if (message) {
      const state = common.getCurrentState();
      selectedMessages.set(id, Object.assign({}, message, quoteContext(state, message, message.room_id, true)));
    }
  }

  function readDraftText() {
    const el = document.getElementById("chat-textarea");
    return el ? el.value : null;
  }

  function replaceDraftText(text) {
    const el = document.getElementById("chat-textarea");
    if (el) el.value = text;
  }

  function focusComposer() {
    const el = document.getElementById("chat-textarea");
    if (el) el.focus();
  }

  function applyMessageReferences(payload, quotedIds, quotedSources, planReference) {
    if (quotedIds.length) {
      payload.quoted_message_ids = quotedIds;
      if (quotedSources && Object.keys(quotedSources).length) payload.quoted_sources = quotedSources;
    }
    if (planReference) payload.plan_reference = planReference;
    return payload;
  }

  function clearSentComposer(key, text, attachments, quotedIds, referenceDraft, alwaysClearDraft = false) {
    const sameReference = chat._readPlanReference(key) === referenceDraft;
    if (sameReference) chat._clearPlanReference(key);
    chat.renderPlanReference();
    chat.clearSentAttachments(key, attachments);
    chat.deselectMessages(quotedIds);
    const clearDraft = alwaysClearDraft || sameReference;
    if (clearDraft && chat._readDraft(key) === text) chat._clearDraft(key);
    if (clearDraft && textarea.value === text && key === common.roomKey(common.getCurrentState())) {
      textarea.value = "";
      chat.renderRecipient();
    }
  }

  chat.readDraftText = readDraftText;
  chat.replaceDraftText = replaceDraftText;
  chat.focusComposer = focusComposer;
  chat.switchRenderedDraft = switchRenderedDraft;
  chat.withQuotedMessages = withQuotedMessages;
  chat.clearMessageSelection = clearMessageSelection;
  chat.deselectMessages = deselectMessages;
  chat.refreshMessageSelection = refreshMessageSelection;
  chat.quoteSelectionCounts = quoteSelectionCounts;
  chat.saveCurrentDraft = saveCurrentDraft;
  chat.exportDrafts = exportDrafts;
  chat.importDrafts = importDrafts;
  chat.chatDrafts = chatDrafts;
  chat._readDraft = function (key) { return chatDrafts[key]; };
  chat._clearDraft = function (key) { chatDrafts[key] = ""; };
  chat._applyMessageReferences = applyMessageReferences;
  chat._clearSentComposer = clearSentComposer;
  chat.setMessageSelected = setMessageSelected;
  chat.isMessageSelected = function (id) { return selectedMessageIds.has(id); };
})();
