(function () {
  "use strict";

  const { common, texts, chat } = window.ADesk;
  const TEXTS = texts.progress;
  const NEAR_BOTTOM_DISTANCE = 80;
  const feedEl = document.getElementById("chat-messages");
  let progressIndex;

  function isNearBottom(feed) {
    return common.distanceToEnd(feed) < NEAR_BOTTOM_DISTANCE;
  }

  function createDeskProgress(msg) {
    const records = msg.desk_requests;
    const writes = records.filter(function (record) { return record.tool === "write_memory" && !record.error; }).length;
    const lookups = records.length - writes;
    const denied = records.filter(function (record) { return record.error; }).length;
    const parts = [];
    if (lookups || !writes) parts.push(TEXTS.deskLookups(lookups));
    if (denied) parts.push(TEXTS.denied(denied));
    if (writes) parts.push((parts.length ? "" : TEXTS.deskPrefix) + TEXTS.memoryWrites(writes));

    const line = document.createElement("div");
    line.className = "desk-progress message-progress";
    const summary = document.createElement("div");
    summary.className = "desk-progress-summary";
    summary.textContent = parts.join(" · ");
    const details = document.createElement("div");
    details.id = "desk-progress-" + msg.id;
    details.className = "desk-progress-details";
    details.textContent = msg.text || "";
    details.hidden = false;
    line.appendChild(summary);
    line.appendChild(details);
    return line;
  }

  function resolveMessageModel(msg, state) {
    const req = msg && msg.request_id && state && Array.isArray(state.requests)
      ? state.requests.find(function (q) { return q.id === msg.request_id; }) : null;
    return {
      model: String((msg && (msg.model || (msg.call && msg.call.model))) || (req && req.model) || ""),
      effort: String((msg && (msg.effort || (msg.call && msg.call.effort))) || (req && req.effort) || "")
    };
  }

  function isGroupableProgress(msg, currentWorker, state) {
    if (!msg || typeof msg !== "object" || msg.system_notice === true || Array.isArray(msg.desk_requests)) return false;
    if (msg.status ? msg.status !== "progress" : msg.progress !== true) return false;
    return !chat._messageHumanKind(msg, currentWorker, state);
  }

  function progressGroupKey(msg, currentWorker, state) {
    if (!isGroupableProgress(msg, currentWorker, state)) return null;
    const info = resolveMessageModel(msg, state);
    return JSON.stringify([msg.request_id || "", msg.run_id || "", msg.sender || "", info.model, info.effort,
      msg.delegation_item || ""]);
  }

  function createProgressLine(msg) {
    const line = document.createElement("div");
    line.className = "message-progress-line";
    if (msg && msg.id) line.setAttribute("data-message-id", msg.id);
    common.renderMarkdownInto(line, (msg && msg.text) || "");
    return line;
  }

  function savedProgressRequestIds(msgs) {
    const ids = new Set();
    msgs.forEach(function (m) {
      if (m && (m.progress === true || m.status === "progress") && m.request_id) ids.add(m.request_id);
    });
    return ids;
  }

  function filterLiveProgress(state, roomId, roomMessages) {
    const targetRoomId = roomId || (state && state.active_room_id);
    if (!state || !targetRoomId) return [];
    const msgs = Array.isArray(roomMessages)
      ? roomMessages
      : (state.messages || []).filter(function (m) {
        return m && m.room_id === targetRoomId && !m.deleted_at;
      });
    const savedRequestIds = savedProgressRequestIds(msgs);
    return (state.live_progress || []).filter(function (item) {
      if (!item || item.room_id !== targetRoomId || item.deleted_at) return false;
      if (item.request_id && savedRequestIds.has(item.request_id)) return false;
      return true;
    });
  }

  function createLiveProgressCard(msg, currentWorker, state, progressGroup) {
    const st = state || common.getCurrentState();
    const worker = currentWorker || common.workerName(st, null);
    const group = Array.isArray(progressGroup) && progressGroup.length > 0 ? progressGroup : [msg];
    const normalized = Object.assign({}, msg, { progress: true, status: msg.status || "progress" });
    const card = chat.createMessageCard(normalized, worker, st, group);
    card.setAttribute("data-live-progress", "true");
    const selectEl = card.querySelector(".message-select");
    if (selectEl) {
      selectEl.disabled = true;
      selectEl.setAttribute("aria-label", texts.messageActions.liveProgressNoQuote);
      selectEl.setAttribute("data-tooltip", texts.messageActions.liveProgressNoQuote);
    }
    card._progressGroup = group.slice();
    card._progressGroupIds = group.map(function (m) { return m && m.id; }).filter(Boolean);
    card._progressGroupKey = progressGroupKey(normalized, worker, st);
    return card;
  }

  function extractProgressItem(event) {
    if (!event || typeof event !== "object") return null;
    if (event.item && typeof event.item === "object") return event.item;
    if (event.message && typeof event.message === "object") return event.message;
    return event;
  }

  function isFeedTailBar(el) {
    return el.classList && (el.classList.contains("resume-bar") || el.classList.contains("cleanup-bar"));
  }

  function syncProgressIndex(state, roomId, roomMessages) {
    const messages = state && state.messages;
    const live = state && state.live_progress;
    const liveIds = new Map();
    (live || []).forEach(function (item, index) {
      if (item && item.room_id === roomId && item.id && !liveIds.has(item.id)) liveIds.set(item.id, index);
    });
    const lineIds = new Set();
    const renderKeys = new Set();
    let tailAnchor = null;
    let lastCard = null;
    if (feedEl) {
      feedEl.querySelectorAll(".message-progress-line").forEach(function (el) {
        lineIds.add(el.getAttribute("data-message-id"));
      });
      Array.from(feedEl.children).forEach(function (el) {
        if (el.getAttribute) renderKeys.add(el.getAttribute("data-render-key"));
        if (isFeedTailBar(el)) tailAnchor = tailAnchor || el;
        else lastCard = el;
      });
    }
    const savedIds = savedProgressRequestIds(roomMessages || (messages || []).filter(function (msg) {
      return msg && msg.room_id === roomId && !msg.deleted_at;
    }));
    progressIndex = {
      state, roomId, messages, live, messageCount: messages?.length, liveCount: live?.length,
      liveIds, savedIds, lineIds, renderKeys, tailAnchor, lastCard,
      childCount: feedEl?.children.length,
      empty: feedEl ? Array.from(feedEl.querySelectorAll(".text-empty")) : []
    };
  }

  function openProgressTarget(card) {
    if (!Array.isArray(card._progressGroup)) card._progressGroup = [];
    if (!Array.isArray(card._progressGroupIds)) card._progressGroupIds = [];
    return {
      card: card,
      body: card.querySelector(".message-body"),
      lines: document.createDocumentFragment(),
      ids: card._appendedProgressIds || (card._appendedProgressIds = new Set(card._progressGroupIds)),
      timeEl: card.querySelector(".message-time"),
      createdAt: null
    };
  }

  function closeProgressTarget(target) {
    if (target.body) target.body.appendChild(target.lines);
    if (target.timeEl && target.createdAt) {
      target.timeEl.textContent = new Date(target.createdAt).toLocaleTimeString(common.dateLocale);
    }
  }

  function appendLineToTarget(target, item, lineIds) {
    const card = target.card;
    if (target.body) {
      target.lines.appendChild(createProgressLine(item));
      if (item.id) lineIds.add(item.id);
    } else {
      card._progressLinesMissing = true;
    }
    const text = item.text || "";
    card._messageText = card._progressGroup.length > 0 && typeof card._messageText === "string"
      ? card._messageText + "\n" + text
      : text;
    card._progressGroup.push(item);
    if (item.id && !target.ids.has(item.id)) {
      target.ids.add(item.id);
      card._progressGroupIds.push(item.id);
    }
    card._renderSig = null;
    if (item.created_at) target.createdAt = item.created_at;
  }

  function appendProgressTexts(events) {
    const state = common.getCurrentState();
    if (!state || !Array.isArray(events)) return 0;
    const inRoom = events.map(extractProgressItem).filter(function (raw) {
      return raw && raw.room_id && raw.room_id === state.active_room_id && !raw.deleted_at;
    });
    if (!inRoom.length) return 0;
    if (!progressIndex || progressIndex.state !== state || progressIndex.roomId !== state.active_room_id
      || progressIndex.messages !== state.messages || progressIndex.messageCount !== state.messages?.length
      || progressIndex.live !== state.live_progress || progressIndex.liveCount !== state.live_progress?.length
      || progressIndex.childCount !== feedEl?.children.length) {
      syncProgressIndex(state, state.active_room_id);
    }
    const index = progressIndex;
    const items = inRoom.filter(function (raw) {
      return !(raw.request_id && index.savedIds.has(raw.request_id));
    }).map(function (raw) {
      return Object.assign({}, raw, { progress: true, status: raw.status || "progress" });
    });
    if (!items.length) return 0;

    if (!index.ownsLive) {
      index.live = state.live_progress = Array.isArray(index.live) ? index.live.slice() : [];
      index.ownsLive = true;
    }
    const feed = feedEl;
    const { lineIds, renderKeys, liveIds, tailAnchor } = index;
    const worker = common.workerName(state, null);
    let prepared = false;
    let nearBottom = false;
    let lastCard = index.lastCard;
    let target = null;
    let newCards = null;
    let appended = 0;

    const prepare = function () {
      prepared = true;
      nearBottom = isNearBottom(feed);
      index.empty.forEach(function (el) { el.remove(); });
      index.empty = [];
      newCards = document.createDocumentFragment();
    };

    const place = function (item) {
      if (!prepared) prepare();
      const pKey = progressGroupKey(item, worker, state);
      if (pKey && lastCard && lastCard._progressGroupKey === pKey) {
        if (!target || target.card !== lastCard) target = openProgressTarget(lastCard);
        appendLineToTarget(target, item, lineIds);
      } else {
        const card = createLiveProgressCard(item, worker, state, [item]);
        const key = "m:" + (item.id || Date.now());
        card.setAttribute("data-render-key", key);
        card._renderSig = null;
        Array.from(card.querySelectorAll(".message-progress-line")).forEach(function (el) {
          lineIds.add(el.getAttribute("data-message-id"));
        });
        renderKeys.add(key);
        if (target) closeProgressTarget(target);
        target = null;
        newCards.appendChild(card);
        lastCard = card;
      }
    };

    items.forEach(function (item) {
      try {
        const existingIdx = item.id && liveIds.has(item.id) ? liveIds.get(item.id) : -1;
        if (existingIdx === -1) {
          state.live_progress.push(item);
          if (item.id) liveIds.set(item.id, state.live_progress.length - 1);
        } else {
          state.live_progress[existingIdx] = item;
        }
        if (!feed) return;
        if (item.id && lineIds.has(item.id)) return;
        if (item.id && item.system_notice === true && renderKeys.has("m:" + item.id)) return;
        place(item);
        appended += 1;
      } catch (err) {
        console.error("진행 줄 처리 오류", err);
      }
    });

    index.liveCount = state.live_progress.length;
    if (prepared) {
      if (target) closeProgressTarget(target);
      feed.insertBefore(newCards, tailAnchor);
      index.lastCard = lastCard;
      index.childCount = feed.children.length;
      if (nearBottom) feed.scrollTop = feed.scrollHeight;
      else if (appended > 0 && chat.chatJump) chat.chatJump.notifyAdded();
    }
    return appended;
  }

  function appendProgressText(event) {
    return appendProgressTexts([event]) > 0;
  }

  chat._createDeskProgress = createDeskProgress;
  chat._resolveMessageModel = resolveMessageModel;
  chat._isGroupableProgress = isGroupableProgress;
  chat._progressGroupKey = progressGroupKey;
  chat._createProgressLine = createProgressLine;
  chat._filterLiveProgress = filterLiveProgress;
  chat._syncProgressIndex = syncProgressIndex;
  chat._createLiveProgressCard = createLiveProgressCard;
  chat._isNearBottom = isNearBottom;
  chat.appendProgressText = appendProgressText;
  chat.appendProgressTexts = appendProgressTexts;
})();
