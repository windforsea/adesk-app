(function () {
  "use strict";

  const { common, texts, chat, rooms } = window.ADesk;

  const chatDrafts = {};
  const draftScrolls = {};
  const selectedMessageIds = new Set();
  const selectedMessages = new Map();
  const textarea = document.getElementById("chat-textarea");

  let lastRenderedRoomId = null;
  let lastRenderedProjectRoot = null;

  function selectedQuoteMessages(state) {
    const current = new Map(((state && state.messages) || []).map(function (m) { return [m.id, m]; }));
    return Array.from(selectedMessageIds).map(function (id) {
      return current.get(id) || selectedMessages.get(id);
    }).filter(function (m) { return m && !m.deleted_at; });
  }

  function roomTitle(state, roomId) {
    const room = common.findRoom(state, roomId);
    return (room && room.title) || texts.quote.deletedRoom;
  }

  function quoteSelectionCounts(state) {
    const counts = {};
    const groups = new Set();
    const worker = common.workerName(state, null);
    selectedQuoteMessages(state).forEach(function (m) {
      const key = chat._progressGroupKey(m, worker, state);
      if (key) {
        if (groups.has(m.room_id + key)) return;
        groups.add(m.room_id + key);
      }
      counts[m.room_id] = (counts[m.room_id] || 0) + 1;
    });
    return counts;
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
    if (quoted.length === 0) return { text: text, count: 0, ids: [] };
    const lines = quoted.map(function (m, i) {
      const room = m.room_id === state.active_room_id ? "" : texts.quote.roomPrefix + roomTitle(state, m.room_id);
      const head = (i + 1) + ". [" + common.agentDisplayName(m.sender).replace(/@/g, "@​") + quoteTime(m.created_at) + room + "]";
      return head + "\n   " + sanitizeQuotedBody(m.text);
    });
    return { text: texts.quote.header + "\n" + lines.join("\n\n---\n\n") + "\n\n---\n" + text, count: quoted.length, ids: quoted.map(m => m.id) };
  }

  function refreshMessageSelection() {
    chat._renderQuoteChip();
    if (common.getCurrentState()) rooms.renderRoomList(common.getCurrentState());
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
    draftScrolls[key] = textarea.scrollTop;
  }

  function saveCurrentDraft() {
    const state = common.getCurrentState();
    if (state) saveDraftFor(common.projectRoot(), state.active_room_id);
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
    if (lastRenderedRoomId && (lastRenderedRoomId !== state.active_room_id ||
        lastRenderedProjectRoot !== nextRoot) && textarea) {
      saveDraftFor(lastRenderedProjectRoot, lastRenderedRoomId);
      restoreDraft(nextRoot, state.active_room_id);
    }
    lastRenderedRoomId = state.active_room_id;
    lastRenderedProjectRoot = nextRoot;
  }

  function setMessageSelected(id, checked, message) {
    if (!checked) {
      selectedMessageIds.delete(id);
      selectedMessages.delete(id);
      return;
    }
    selectedMessageIds.add(id);
    if (message) selectedMessages.set(id, Object.assign({}, message));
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

  chat.readDraftText = readDraftText;
  chat.replaceDraftText = replaceDraftText;
  chat.focusComposer = focusComposer;
  chat.switchRenderedDraft = switchRenderedDraft;
  chat.withQuotedMessages = withQuotedMessages;
  chat.clearMessageSelection = clearMessageSelection;
  chat.refreshMessageSelection = refreshMessageSelection;
  chat.quoteSelectionCounts = quoteSelectionCounts;
  chat.saveCurrentDraft = saveCurrentDraft;
  chat.restoreDraft = restoreDraft;
  chat.chatDrafts = chatDrafts;
  chat._readDraft = function (key) { return chatDrafts[key]; };
  chat._clearDraft = function (key) { chatDrafts[key] = ""; };
  chat.setMessageSelected = setMessageSelected;
  chat.isMessageSelected = function (id) { return selectedMessageIds.has(id); };
})();
