(function () {
  "use strict";

  const { common, texts, chat, rooms, plan } = window.ADesk;
  let renderPet;
  let worktreeRequestCard;
  chat.configureWorktreeRequest = function (create) { worktreeRequestCard = create; };
  chat.configurePetRender = function (render) { renderPet = render; };
  chat._renderPet = function (state) { if (renderPet) renderPet(state); };
  const {
    feedItemKey, alwaysVisible, proposalAfterStart, updateFeedOrder, updateFeedGroups
  } = chat._feedOrder;
  const cards = chat._messageCards;
  const feedEl = document.getElementById("chat-messages");
  const TEXTS = texts.feed;
  const FEED_MESSAGE_WINDOW = 120;
  const FEED_CARD_WINDOW = 60;
  const FEED_PREFETCH_REMAINING = 10;
  function resetFeed() {
    feedExpanded = false;
    feedWindowStart = null;
    archiveChunks = [];
    archiveHasMore = null;
    archiveAutoChecked = false;
    feedDataCache = null;
    olderLoadRoomId = null;
    olderLoadPromise = null;
    olderLoadToken++;
  }

  function showGuide(guide) {
    const shown = feedEl.querySelector(".chat-guide");
    feedEl.replaceChildren(guide);
    if (!shown) feedEl.scrollTop = 0;
  }

  function renderChatArea(state) {
    const activeRoom = common.activeRoom(state);
    chat.renderChatStatusBar(state, activeRoom);
    renderPet(state);
    const nearBottom = chat._isNearBottom(feedEl);
    chat.renderActionZone(state, activeRoom ? activeRoom.id : null);
    if (!activeRoom) {
      if (lastFeedRoomId) stashFeedCards(lastFeedRoomId, lastFeedProjectRoot, state);
      syncCardCacheContext(state);
      lastFeedRoomId = null;
      lastFeedProjectRoot = null;
      resetFeed();
      if (chat.chatFind) chat.chatFind.syncContext(state);
      feedEl.onscroll = null;
      rooms.setActiveRoomTitle(TEXTS.noRoomTitle, true);
      if (chat._showsStartCards()) {
        showGuide(chat._createStartCards(state));
      } else {
        feedEl.innerHTML = '<div class="text-empty" style="text-align:center; padding:40px;">' + TEXTS.selectRoom + '</div>';
      }
      chat._syncProgressIndex(state, null);
      chat.updateContextMeter(state, null);
      if (chat.chatJump) { chat.chatJump.reset(); chat.chatJump.update(); }
      return;
    }
    rooms.setActiveRoomTitle(rooms.isDefaultRoomTitle(activeRoom.title) ? "" : activeRoom.title || TEXTS.roomFallback, false);
    if (chat.chatFind) chat.chatFind.syncContext(state);
    renderMessagesAndProposals(state, activeRoom.id, false, nearBottom);
    chat.updateContextMeter(state, activeRoom);
  }
  function progressLines(group) {
    return JSON.stringify((group || []).map(m => m && [m.id, m.text || "", m.created_at || ""]));
  }
  function firstByKey(list, keyOf) {
    const index = new Map();
    list.forEach(function (item) {
      const key = keyOf(item);
      if (!index.has(key)) index.set(key, item);
    });
    return index;
  }
  function locksByProposal(locks) {
    const index = new Map();
    locks.forEach(function (lock) {
      const list = index.get(lock.proposal_id);
      if (list) list.push(lock);
      else index.set(lock.proposal_id, [lock]);
    });
    return index;
  }
  let lastFeedRoomId = null;
  let lastFeedProjectRoot = null;
  const CARD_CACHE_ROOMS = 8;
  const cardCache = new Map();
  let cardCacheSettings = null;
  let feedWindowStart = null;
  let feedExpanded = false;
  let olderLoadRoomId = null;
  let olderLoadToken = 0;
  let olderLoadPromise = null;
  let archiveChunks = [];
  let archiveHasMore = null;
  let archiveAutoChecked = false;
  let feedDataCache = null;
  let liveWindow = { before: 0 };
  function createArchiveDivider(fileName) {
    const line = common.createNode(null, "div", TEXTS.archiveDivider(fileName), "system-notice archive-file-divider");
    line.setAttribute("data-archive-file", fileName);
    return line;
  }
  function canInvokeLoadOlder() {
    const api = window.pywebview && window.pywebview.api;
    return Boolean(api && typeof api.load_older_messages === "function");
  }
  function isFeedTarget(roomId, projectRoot) {
    return lastFeedRoomId === roomId && lastFeedProjectRoot === projectRoot;
  }
  function cardCacheKey(projectRoot, roomId) {
    return JSON.stringify([projectRoot || "", roomId || ""]);
  }
  function cardCacheSettingsKey(state) {
    const settings = (state && state.settings) || {};
    const lang = settings.ui_language || (document.documentElement && document.documentElement.getAttribute
      ? document.documentElement.getAttribute("lang") : "") || "";
    return JSON.stringify([
      lang,
      settings.ui_theme || "",
      settings.text_scale || 1,
      settings.operator_name || "",
      settings.worker || "",
      (settings.agents || []).map(function (a) { return [a.name, a.identity]; })
    ]);
  }
  function syncCardCacheContext(state) {
    const nextSettings = cardCacheSettingsKey(state);
    if (cardCacheSettings !== null && cardCacheSettings !== nextSettings) cardCache.clear();
    cardCacheSettings = nextSettings;
    const projectRoot = common.projectRoot(state);
    const available = new Set((state.rooms || []).filter(function (r) { return !r.deleted_at; }).map(function (r) { return r.id; }));
    for (const [key, entry] of cardCache) {
      if (entry.projectRoot === projectRoot && !available.has(entry.roomId)) cardCache.delete(key);
    }
  }
  function hasBusyControl(node) {
    if (!node || typeof node.querySelectorAll !== "function") return false;
    if (Array.from(node.querySelectorAll("button")).some(function (btn) { return btn.disabled; })) return true;
    return Array.from(node.querySelectorAll("details")).some(function (details) {
      return details.getAttribute("data-raw-state") === "loading";
    });
  }
  function isCacheableCard(key, node) {
    if (!key || key.startsWith("a:")) return false;
    if (node.getAttribute && (node.getAttribute("data-live-progress") === "true" || node.getAttribute("data-archive-file"))) return false;
    if (node.classList && (node.classList.contains("is-archive") || node.classList.contains("message-progress") || node.classList.contains("desk-progress"))) return false;
    if (node._progressGroupKey || (node._proposalRecord && node._proposalRecord.archive_file)) return false;
    if (node.querySelector && (node.querySelector(".message-progress") || node.querySelector('[data-live-progress="true"]'))) return false;
    if (hasBusyControl(node)) return false;
    return true;
  }
  function stashFeedCards(roomId, projectRoot, nextState) {
    if (!roomId) return;
    const cacheKey = cardCacheKey(projectRoot, roomId);
    if (common.projectRoot(nextState) === projectRoot) {
      const alive = (nextState.rooms || []).some(function (r) { return !r.deleted_at && r.id === roomId; });
      if (!alive) {
        cardCache.delete(cacheKey);
        return;
      }
    }
    const entries = [];
    Array.from(feedEl.children).forEach(function (child) {
      const key = child.getAttribute ? child.getAttribute("data-render-key") : null;
      if (isCacheableCard(key, child)) entries.push([key, child]);
    });
    const kept = entries.slice(-FEED_CARD_WINDOW);
    if (!kept.length) {
      cardCache.delete(cacheKey);
      return;
    }
    const cardsByKey = {};
    kept.forEach(function (pair) { cardsByKey[pair[0]] = pair[1]; });
    cardCache.delete(cacheKey);
    cardCache.set(cacheKey, { projectRoot, roomId, cards: cardsByKey });
    while (cardCache.size > CARD_CACHE_ROOMS) {
      cardCache.delete(cardCache.keys().next().value);
    }
  }
  function takeFeedCards(projectRoot, roomId) {
    const cacheKey = cardCacheKey(projectRoot, roomId);
    const entry = cardCache.get(cacheKey);
    if (!entry) return null;
    cardCache.delete(cacheKey);
    return entry.cards;
  }
  function resumeCardGalleries(node) {
    if (!node || typeof node.querySelectorAll !== "function") return;
    Array.from(node.querySelectorAll(".message-image-gallery")).forEach(function (gallery) {
      if (typeof gallery._resumeGallery === "function") gallery._resumeGallery();
    });
  }
  function visibleInFeed(item) {
    return !item.deleted_at && !item.feed_hidden && item.purpose !== "context_clear";
  }
  function buildFeedData(state, roomId) {
    const room = common.findRoom(state, roomId);
    const projectRoot = common.projectRoot(state);
    if (!feedDataCache || feedDataCache.roomId !== roomId || feedDataCache.projectRoot !== projectRoot
      || feedDataCache.hub !== Boolean(room?.hub)) {
      feedDataCache = {
        roomId, projectRoot, hub: Boolean(room?.hub), entries: new Map(),
        input: [], ordered: []
      };
    }
    const cache = feedDataCache;
    const allMessages = (state.messages || []).filter(function (m) {
      return !m.deleted_at;
    });
    const allRoomMessages = allMessages.filter(function (m) {
      return m.room_id === roomId;
    });
    const roomMessages = allRoomMessages.filter(visibleInFeed);
    const allRoomProposals = (state.proposals || []).filter(function (p) {
      return p.room_id === roomId;
    });
    const roomProposals = allRoomProposals.filter(function (p) {
      return proposalAfterStart(p, state.feed_window);
    });
    const liveProgress = chat._filterLiveProgress(state, roomId, allRoomMessages);
    const settings = state.settings || {};
    const worker = common.workerName(state, null);
    const requests = firstByKey(state.requests || [], q => q.id);
    const archiveContext = archiveChunks.length && JSON.stringify([worker, settings.operator_name, settings.worker,
      Array.from(requests.values(), q => [q.id, q.model, q.effort])]);
    if (cache.archiveCount !== archiveChunks.length || cache.archiveContext !== archiveContext) {
      cache.archiveCount = archiveChunks.length;
      cache.archiveContext = archiveContext;
      cache.archiveMessages = [];
      cache.archiveProposals = [];
      cache.archiveGroups = [];
      archiveChunks.forEach(function (chunk) {
        const chunkMessages = (chunk.messages || []).filter(visibleInFeed);
        const chunkProposals = (chunk.proposals || []).filter(function (p) {
          return !p.deleted_at;
        });
        chunkMessages.forEach(function (m) { cache.archiveMessages.push(m); });
        chunkProposals.forEach(function (p) { cache.archiveProposals.push(p); });
        if (!chunk.live) {
          cache.archiveGroups.push({ type: "archive_divider", data: { id: chunk.file, file: chunk.file }, group: null, progressKey: null });
        }
        const chunkCache = { entries: new Map(), input: [], ordered: [] };
        const chunkItems = updateFeedOrder(chunkCache, chunkMessages, chunkProposals, [], room);
        updateFeedGroups(chunkItems, worker, state, requests)
          .forEach(function (entry) { cache.archiveGroups.push(entry); });
      });
    }
    const olderIds = new Set(archiveChunks.length ? cache.archiveMessages.concat(cache.archiveProposals).map(m => m.id) : []);
    const ordered = updateFeedOrder(cache, roomMessages.filter(m => !olderIds.has(m.id)),
      roomProposals.filter(p => !olderIds.has(p.id)), liveProgress, room);
    const grouped = cache.archiveGroups.concat(updateFeedGroups(ordered, worker, state, requests));
    const history = grouped.filter(item => !alwaysVisible(item));
    return {
      allMessages: cache.archiveMessages.concat(allMessages),
      allRoomMessages: cache.archiveMessages.concat(allRoomMessages),
      savedRoomMessages: allRoomMessages,
      liveRoomMessageCount: allRoomMessages.length,
      allRoomProposals: cache.archiveProposals.concat(allRoomProposals),
      requests,
      grouped,
      history,
      settings,
      worker
    };
  }
  const { capture: captureScrollAnchor, restore: restoreScrollAnchor, setAnchor } = chat._feedScroll;
  function pinHistory(state) {
    if (feedExpanded) return;
    feedExpanded = true;
    setAnchor(state, true);
  }
  function requestOlderFromServer(state, roomId, projectRoot, options) {
    const auto = Boolean(options && options.auto);
    const skipAnchorRestore = Boolean(options && options.skipAnchorRestore);
    const feed = feedEl;
    if (olderLoadRoomId === roomId) return olderLoadPromise || Promise.resolve({ loaded: false, pending: true });
    olderLoadRoomId = roomId;
    const token = ++olderLoadToken;
    const prevFirstKey = feedWindowStart;
    function showOlder(nextState) {
      const { anchor, before } = captureScrollAnchor(feed);
      const data = buildFeedData(nextState, roomId);
      const nextHistory = data.history;
      const prevIndex = prevFirstKey ? nextHistory.findIndex(item => feedItemKey(item) === prevFirstKey) : -1;
      const nextStart = prevIndex >= 0
        ? Math.max(0, prevIndex - FEED_CARD_WINDOW)
        : Math.max(0, nextHistory.length - FEED_CARD_WINDOW);
      feedExpanded = true;
      feedWindowStart = nextHistory[nextStart] ? feedItemKey(nextHistory[nextStart]) : null;
      renderMessagesAndProposals(nextState, roomId, true, undefined, data);
      if (!skipAnchorRestore) restoreScrollAnchor(feed, roomId, anchor, before);
    }
    const button = !auto && feed.querySelector(".feed-load-older");
    if (button) {
      button.disabled = true;
      button.textContent = TEXTS.loadingOlder;
    }
    const promise = chat._feedScroll.ready().then(function () {
      if (token !== olderLoadToken) return null;
      const scope = { project_root: projectRoot, room_id: roomId };
      if (archiveChunks[0]?.cursor) scope.cursor = archiveChunks[0].cursor;
      return common.invokeBridge("load_older_messages", scope);
    }).then(function (res) {
      if (token !== olderLoadToken) return { loaded: false, cancelled: true };
      if (!isFeedTarget(roomId, projectRoot)) return { loaded: false, cancelled: true };
      if (res && res.room_id && res.room_id !== roomId) return { loaded: false, cancelled: true };
      if (res) archiveHasMore = res.has_more_archive === true;
      if (res && res.archive_file) {
        if (!archiveChunks.some(function (chunk) { return chunk.file === res.archive_file; })) {
          feedDataCache = null;
          archiveChunks.unshift({
            file: res.archive_file,
            cursor: res.cursor,
            live: Boolean(res.cursor?.before_id),
            messages: Array.isArray(res.archive_messages) ? res.archive_messages : [],
            proposals: Array.isArray(res.archive_proposals) ? res.archive_proposals : []
          });
        }
        const latestState = common.getCurrentState() || state;
        if (olderLoadToken === token) {
          olderLoadRoomId = null;
          olderLoadPromise = null;
        }
        if (auto) {
          renderMessagesAndProposals(latestState, roomId, false, chat._isNearBottom(feed));
          return { loaded: true, hasMore: archiveHasMore === true };
        }
        showOlder(latestState);
        return { loaded: true, hasMore: archiveHasMore === true };
      }
      const nextState = res && res.state ? res.state : (res && Array.isArray(res.messages) ? res : null);
      if (!nextState || !Array.isArray(nextState.messages)) {
        if (olderLoadToken === token) {
          olderLoadRoomId = null;
          olderLoadPromise = null;
        }
        if (!auto) renderMessagesAndProposals(common.getCurrentState() || state, roomId, true);
        return { loaded: false, hasMore: archiveHasMore === true };
      }
      if (nextState.active_room_id !== roomId || common.projectRoot(nextState) !== projectRoot) {
        return { loaded: false, cancelled: true };
      }
      if (rooms.roomViewCache && rooms.roomViewCache.isStale(nextState)) return { loaded: false, cancelled: true };
      if (rooms.roomViewCache) rooms.roomViewCache.remember(nextState);
      common.setCurrentState(nextState);
      feedDataCache = null;
      if (olderLoadToken === token) {
        olderLoadRoomId = null;
        olderLoadPromise = null;
      }
      showOlder(nextState);
      return { loaded: true, hasMore: archiveHasMore === true };
    }, function (err) {
      if (!auto && common.showInputError) common.showInputError(err);
      return { loaded: false, error: err };
    }).finally(function () {
      if (olderLoadToken === token) {
        olderLoadRoomId = null;
        olderLoadPromise = null;
        const btn = feed.querySelector(".feed-load-older");
        if (btn) {
          btn.disabled = false;
          btn.textContent = TEXTS.loadOlder;
        }
      }
    });
    olderLoadPromise = promise;
    return promise;
  }
  function isConfirmedFeed(roomId, projectRoot) {
    const confirmed = rooms.roomViewCache?.confirmed();
    return !confirmed || (confirmed.active_room_id === roomId && common.projectRoot(confirmed) === projectRoot);
  }
  function skippedMessages(state, roomId) {
    const messages = (state.messages || []).filter(m => m.room_id === roomId);
    const before = state.feed_window?.before || 0;
    const loadingArchive = olderLoadRoomId === roomId && liveWindow.before === 0;
    const skipped = (archiveChunks.length > 0 || loadingArchive) && before > liveWindow.before
      && !messages.some(m => m.id === liveWindow.firstId);
    const first = messages.find(m => !m.feed_hidden && !m.feed_progress);
    liveWindow = { before, firstId: first?.id };
    return skipped;
  }
  function renderMessagesAndProposals(state, roomId, loadingOlder, wasNearBottom, preparedData) {
    const feed = feedEl;
    const projectRoot = common.projectRoot(state);
    const prevRoomId = lastFeedRoomId;
    const prevProjectRoot = lastFeedProjectRoot;
    let roomChanged = !isFeedTarget(roomId, projectRoot);
    if (roomChanged && prevRoomId) stashFeedCards(prevRoomId, prevProjectRoot, state);
    syncCardCacheContext(state);
    lastFeedRoomId = roomId;
    lastFeedProjectRoot = projectRoot;
    if (roomChanged) resetFeed();
    const windowSkipped = skippedMessages(state, roomId);
    if (windowSkipped) {
      resetFeed();
      cardCache.delete(cardCacheKey(projectRoot, roomId));
      roomChanged = true;
      preparedData = null;
    }
    const data = preparedData || buildFeedData(state, roomId);
    const { allMessages, allRoomMessages, savedRoomMessages, liveRoomMessageCount,
      allRoomProposals, grouped, history, requests: requestsById, settings, worker } = data;
    const serverBefore = (state.feed_window && typeof state.feed_window.before === "number")
      ? state.feed_window.before : 0;
    feed.onscroll = null;
    if (grouped.length === 0) {
      cardCache.delete(cardCacheKey(projectRoot, roomId));
      const room = common.findRoom(state, roomId);
      showGuide(chat._createEmptyGuide(state, room, projectRoot));
      chat._createCleanupBars(state, roomId).forEach(bar => feed.appendChild(bar));
      chat._syncProgressIndex(state, roomId, savedRoomMessages);
      if (chat.chatJump) { chat.chatJump.reset(); chat.chatJump.update(); }
      if (!archiveAutoChecked && serverBefore === 0 && canInvokeLoadOlder() && isConfirmedFeed(roomId, projectRoot)) {
        archiveAutoChecked = true;
        requestOlderFromServer(state, roomId, projectRoot, { auto: true });
      }
      return;
    }
    const cached = roomChanged && !windowSkipped ? takeFeedCards(projectRoot, roomId) : null;
    const existing = cached ? Object.assign({}, cached) : {};
    let previousCount = 0;
    Array.from(feed.children).forEach(function (child) {
      const key = child.getAttribute ? child.getAttribute("data-render-key") : null;
      if (key) {
        if (!roomChanged) existing[key] = child;
        previousCount++;
      }
    });
    const nearBottom = typeof wasNearBottom === "boolean" ? wasNearBottom : chat._isNearBottom(feed);
    const position = !loadingOlder && !roomChanged && !nearBottom ? captureScrollAnchor(feed) : null;
    if (position && position.anchor && previousCount) pinHistory(state);
    const context = JSON.stringify([settings.operator_name, settings.worker,
      (settings.agents || []).map(function (a) { return [a.name, a.identity]; })]);
    const messagesById = firstByKey(allMessages, m => m.id);
    const controlsByProposal = new WeakMap();
    function resultControlsState(proposal) {
      if (!proposal) return "";
      if (controlsByProposal.has(proposal)) return controlsByProposal.get(proposal);
      const value = JSON.stringify([proposal.approval_id, proposal.run_id,
        proposal.status, proposal.room_id, proposal.plan_lifecycle, proposal.plan_progress,
        proposal.step_boundary, proposal.plan_view]);
      controlsByProposal.set(proposal, value);
      return value;
    }
    const proposalsById = firstByKey(allRoomProposals, p => p.id);
    const relaysByReport = firstByKey(allRoomMessages.filter(m => m.purpose === "task_relay"), m => m.task_report_id);
    const proposalLocks = locksByProposal(state.locks || []);
    let runsById;
    const deliveryLookup = {
      request: id => requestsById.get(id),
      run: id => (runsById || (runsById = firstByKey(state.runs || [], run => run.id))).get(id)
    };
    let start = feedExpanded ? history.findIndex(item => feedItemKey(item) === feedWindowStart) : -1;
    if (feedExpanded && start < 0 && !roomChanged) {
      const keys = new Set(Object.keys(existing));
      start = history.findIndex(item => keys.has(feedItemKey(item)));
    }
    if (start < 0 || history.length <= FEED_CARD_WINDOW) start = Math.max(0, history.length - FEED_CARD_WINDOW);
    feedWindowStart = history[start] ? feedItemKey(history[start]) : null;
    const visibleHistory = new Set(history.slice(start));
    let prefetch = null;
    const desired = [];
    const peekedAll = Boolean(archiveChunks[0]?.cursor) && archiveHasMore === false;
    const hasServerOlder = start === 0 && !peekedAll && (serverBefore > 0 || archiveHasMore === true);
    if (start > 0 || hasServerOlder) {
      const more = document.createElement("button");
      more.type = "button";
      more.className = "feed-load-older";
      const busy = hasServerOlder && olderLoadRoomId === roomId;
      more.disabled = busy;
      more.textContent = busy ? TEXTS.loadingOlder : TEXTS.loadOlder;
      const loadOlder = function () {
        pinHistory(state);
        if (start > 0) {
          const { anchor, before } = captureScrollAnchor(feed);
          feedExpanded = true;
          feedWindowStart = feedItemKey(history[Math.max(0, start - FEED_CARD_WINDOW)]);
          renderMessagesAndProposals(state, roomId, true);
          restoreScrollAnchor(feed, roomId, anchor, before);
          return;
        }
        if (!hasServerOlder || olderLoadRoomId === roomId) return;
        requestOlderFromServer(state, roomId, projectRoot, { auto: false });
      };
      more.addEventListener("click", loadOlder);
      desired.push(more);
      prefetch = function () {
        const threshold = history[Math.min(start + FEED_PREFETCH_REMAINING, history.length - 1)];
        const node = threshold && feed.querySelector('[data-render-key="' + feedItemKey(threshold) + '"]');
        if (node && node.getBoundingClientRect().top >= feed.getBoundingClientRect().top) loadOlder();
      };
    }
    let addedHuman = false;
    let addedCard = false;
    const reusedNodes = [];
    grouped.filter(item => alwaysVisible(item) || visibleHistory.has(item)).forEach(function (item) {
      if (item.type === "archive_divider") {
        const key = feedItemKey(item);
        let node = existing[key];
        if (!node) {
          node = createArchiveDivider(item.data.file);
          node.setAttribute("data-render-key", key);
        }
        desired.push(node);
        return;
      }
      const isMessage = item.type === "message";
      const isLive = item.type === "live_progress";
      const isCardMsg = isMessage || isLive;
      const key = (isCardMsg ? "m:" : "p:") + item.data.id;
      const resultProposal = isCardMsg && item.data.plan_result
        ? proposalsById.get(item.data.plan_result.proposal_id) : null;
      const relay = isCardMsg ? relaysByReport.get(item.data.id) : null;
      const relayReport = isCardMsg && item.data.purpose === "task_relay"
        ? messagesById.get(item.data.task_report_id) : null;
      const linkedReq = isCardMsg && item.data.request_id
        ? requestsById.get(item.data.request_id) : null;
      const boundaryProposal = isCardMsg && item.data.step_boundary && !item.data.plan_result
        && plan.stepBoundaryProposal ? plan.stepBoundaryProposal(item.data, state) : null;
      const recordLabel = isCardMsg ? null : plan.proposalRecordText(item.data);
      const deliveries = isCardMsg ? cards.deliveryEntries(item.data, state, deliveryLookup) : null;
      const restParts = isCardMsg ? [context,
          relay, relayReport, relayReport && plan.taskResultRelay(relayReport, state)?.id,
          proposalLocks.get((item.data.plan_result || relayReport?.plan_result)?.proposal_id) || [],
          deliveries,
          item.data.markers,
          linkedReq && [linkedReq.model, linkedReq.effort],
          isCardMsg && plan.relayRunning(item.data, state),
          isCardMsg && [chat._sessionRecommendationBusy(item.data, state), chat._sessionRecommendationBusy(relayReport, state)],
          item.data.task_question && plan.questionCurrent(state, item.data, item.data.task_question),
          plan.stepUsagePending(item.data),
          Boolean(item.data.step_boundary) && common.roomToggle("executor_auto", common.findRoom(state, roomId)),
          item.data.remote && common.hubDisplayName(state, item.data.room_id, item.data.remote),
          item.data.remote && chat.attachmentTransferStatuses(state, item.data)] : null;
      const restJson = isCardMsg ? JSON.stringify(restParts)
        + "\n" + resultControlsState(resultProposal)
        + "\n" + resultControlsState(relayReport && proposalsById.get(relayReport.plan_result?.proposal_id))
        + "\n" + resultControlsState(boundaryProposal) : null;
      const signature = isCardMsg
        ? JSON.stringify(item.group ?? null) + "\n" + restJson
        : JSON.stringify([recordLabel, Boolean(item.data.archive_file), common.isBackendWaiting()]);
      const restSig = isCardMsg && item.progressKey ? JSON.stringify((item.group || [])[0] || null) + "\n" + restJson : null;
      let node = existing[key];
      if (node && node._renderSig !== signature && restSig !== null && node._restSig === restSig && !node._progressLinesMissing
        && Array.isArray(node._progressGroup) && progressLines(node._progressGroup) === progressLines(item.group)) {
        node._renderSig = signature;
      }
      if (!node || node._renderSig !== signature) {
        if (isLive) {
          node = chat._createLiveProgressCard(item.data, worker, state, item.group);
        } else if (isMessage) {
          node = createMessageCard(item.data, worker, state, item.group, deliveries, deliveryLookup);
        } else {
          node = plan.createProposalRecord(item.data, recordLabel);
          if (item.data.archive_file) {
            node.classList.add("is-archive");
            node.querySelectorAll("button").forEach(function (btn) { btn.remove(); });
          }
        }
        node.setAttribute("data-render-key", key);
        node._renderSig = signature;
        node._restSig = restSig;
        if (!existing[key]) addedCard = true;
        if (isMessage && !existing[key] && !item.data.remote && node.classList.contains("sender-human")) addedHuman = true;
      }
      if (!isCardMsg) node._proposalRecord = item.data;
      if (cached && cached[key] === node) reusedNodes.push(node);
      desired.push(node);
    });
    common.syncChildren(feed, desired);
    reusedNodes.forEach(resumeCardGalleries);
    const working = (state.runs || []).some(run => run.room_id === roomId && chat._runIsActive(run));
    const resumeBar = working ? null : chat._createResumeBar(state, roomId);
    if (resumeBar) feed.appendChild(resumeBar);
    chat._createCleanupBars(state, roomId).forEach(bar => feed.appendChild(bar));
    chat._syncProgressIndex(state, roomId, savedRoomMessages);
    const follow = !loadingOlder && (roomChanged || previousCount === 0 || (!feedExpanded && (nearBottom || addedHuman)));
    if (follow) {
      feed.scrollTop = feed.scrollHeight;
    } else if (position) {
      restoreScrollAnchor(feed, roomId, position.anchor, position.before);
    }
    let previousTop = feed.scrollTop;
    feed.onscroll = function () {
      const upward = feed.scrollTop < previousTop;
      previousTop = feed.scrollTop;
      if (!chat.chatJump.update()) {
        pinHistory(state);
        if (upward && prefetch) prefetch();
      } else if (feedExpanded && chat._isNearBottom(feed)) {
        feedExpanded = false;
        olderLoadRoomId = null;
        olderLoadToken++;
        if (archiveHasMore === null) archiveAutoChecked = false;
        setAnchor(state, false);
        renderMessagesAndProposals(state, roomId, false, true);
      }
    };
    if (chat.chatJump) {
      if (roomChanged) chat.chatJump.reset();
      else if (!loadingOlder && !follow && addedCard) chat.chatJump.notifyAdded();
      chat.chatJump.update();
    }
    if (!archiveAutoChecked && archiveHasMore === null && serverBefore === 0 && canInvokeLoadOlder()
      && (liveRoomMessageCount < FEED_MESSAGE_WINDOW || start === 0) && isConfirmedFeed(roomId, projectRoot)) {
      archiveAutoChecked = true;
      requestOlderFromServer(state, roomId, projectRoot, { auto: !loadingOlder });
    }
  }

  function createMessageCard(msg, currentWorker, state, progressGroup, deliveries, deliveryLookup) {
    const notice = cards.createSystemNotice(msg, state);
    if (notice) return notice;
    if (msg.progress === true && Array.isArray(msg.desk_requests)) return chat._createDeskProgress(msg);
    const card = document.createElement("div");
    const st = state || common.getCurrentState();
    const humanKind = chat._messageHumanKind(msg, currentWorker, st);
    const isHuman = Boolean(humanKind);
    const isAiMsg = cards.isAiMessage(msg);
    const isOutAiMsg = isAiMsg && msg.ai_message.direction === "out";
    const isInAiMsg = isAiMsg && msg.ai_message.direction === "in";
    const isProgress = msg.progress === true || msg.status === "progress";
    const group = Array.isArray(progressGroup) && progressGroup.length > 0 ? progressGroup : [msg];
    const groupIds = group.map(function (m) { return m.id; }).filter(Boolean);
    card._progressGroup = group.slice();
    card._progressGroupIds = groupIds.slice();
    card._progressGroupKey = chat._progressGroupKey(msg, currentWorker, st);
    card.className = "message-card " + (isHuman ? "sender-human" : "sender-ai")
      + (isAiMsg ? " message-ai-relay is-" + (isOutAiMsg ? "out" : "in") : "")
      + (isProgress ? " message-progress" : "")
      + (msg.archive_file ? " is-archive" : "");
    if (msg.archive_file) card.setAttribute("data-archive-file", msg.archive_file);
    if (humanKind === "other") card.classList.add("is-other");
    const header = document.createElement("div");
    header.className = "message-header";
    const deliveryList = isHuman || isInAiMsg ? cards.createDeliveryList(msg, st, deliveries, deliveryLookup) : null;
    const hasDeliveryList = Boolean(deliveryList && deliveryList.children.length);
    const hasDeliveryTarget = Boolean(deliveryList && deliveryList.querySelector(".target-badge"));
    const headerActions = isHuman ? document.createElement("div") : header;
    if (isHuman) {
      const headerMain = document.createElement("div");
      headerMain.className = "message-header-main";
      cards.appendSenderBadges(headerMain, msg, st, humanKind, { omitTargetBadge: hasDeliveryTarget });
      if (hasDeliveryList) headerMain.appendChild(deliveryList);
      header.appendChild(headerMain);
      headerActions.className = "message-header-actions";
    } else {
      cards.appendSenderBadges(header, msg, st, humanKind,
        isAiMsg ? { omitTargetBadge: isOutAiMsg || hasDeliveryTarget } : undefined);
    }
    if (msg.billing === "api") {
      common.createNode(headerActions, "span", TEXTS.apiCredit, "badge-tag message-billing");
    }
    cards.appendMessageActions(headerActions, card, msg, st, group, groupIds);
    if (isHuman) header.appendChild(headerActions);
    const completionReport = !isHuman && !isAiMsg && plan.isTaskCompletionReport(msg);
    const showBody = isHuman || isAiMsg || (!msg.task_question
      && !(completionReport && msg.has_raw_text));
    const body = cards.createMessageBody(msg, isHuman, showBody, currentWorker, st, group);
    card.appendChild(header);
    const outcome = !isHuman && !isAiMsg && chat.createReportOutcome(msg, st);
    if (outcome) card.appendChild(outcome);
    if (showBody) card.appendChild(body);
    if (isOutAiMsg) cards.appendAiMessageStatus(card, msg);
    else if (isInAiMsg && hasDeliveryList) card.appendChild(deliveryList);
    if (!isHuman && !isAiMsg) cards.appendMarkerValues(card, msg);
    if (!isHuman && !isAiMsg && msg.implementation_control) cards.appendDeliveryList(card, msg, st, deliveries, deliveryLookup);
    if (isHuman && !msg.archive_file && msg.input_payload && msg.input_payload.plan_reference) cards.appendPlanReference(card, msg, st);
    cards.appendMessageNotices(card, msg);
    cards.appendEvidenceNotices(card, msg);
    cards.arrangeReportResult(card, msg, outcome, completionReport);
    if (msg.archive_file) {
      card.querySelectorAll("[data-result-action], .retry-action").forEach(function (btn) { btn.remove(); });
      return card;
    }
    if (!isHuman && plan.stepUsagePending(msg)) plan.appendStepUsageNotice(card);
    const worktreeRequest = !isHuman && worktreeRequestCard ? worktreeRequestCard(msg, st) : null;
    if (worktreeRequest) card.appendChild(worktreeRequest);
    return cards.wrapReportGroup(card, msg, st);
  }

  function findFeedItem(grouped, targetId) {
    return grouped.find(function (item) {
      if (item.type === "archive_divider") return false;
      if (item.data && item.data.id === targetId) return true;
      return Array.isArray(item.group) && item.group.some(function (m) { return m && m.id === targetId; });
    }) || null;
  }

  async function ensureMessageCard(targetId, options) {
    const isCancelled = options && typeof options.isCancelled === "function"
      ? options.isCancelled : function () { return false; };
    const initialState = common.getCurrentState();
    const initialRoom = common.activeRoom(initialState);
    if (!initialRoom) return { status: "not_found" };
    const roomId = initialRoom.id;
    const projectRoot = common.projectRoot(initialState);
    while (true) {
      if (isCancelled()) return { status: "cancelled" };
      const state = common.getCurrentState();
      const activeRoom = common.activeRoom(state);
      if (!activeRoom || activeRoom.id !== roomId || common.projectRoot(state) !== projectRoot) {
        return { status: "cancelled" };
      }
      const data = buildFeedData(state, roomId);
      const item = findFeedItem(data.grouped, targetId);
      if (item) {
        const key = feedItemKey(item);
        const isAlways = alwaysVisible(item);
        const itemIndex = isAlways ? -1 : data.history.findIndex(function (x) { return feedItemKey(x) === key; });
        let start = feedExpanded ? data.history.findIndex(function (x) { return feedItemKey(x) === feedWindowStart; }) : -1;
        if (start < 0 || data.history.length <= FEED_CARD_WINDOW) {
          start = Math.max(0, data.history.length - FEED_CARD_WINDOW);
        }
        let node = feedEl.querySelector('[data-render-key="' + key + '"]');
        if (!node || (itemIndex >= 0 && itemIndex < start)) {
          pinHistory(state);
          if (itemIndex >= 0) {
            const nextStart = Math.max(0, itemIndex - 5);
            feedWindowStart = data.history[nextStart] ? feedItemKey(data.history[nextStart]) : null;
          }
          renderMessagesAndProposals(state, roomId, true, undefined, data);
          node = feedEl.querySelector('[data-render-key="' + key + '"]');
        } else {
          pinHistory(state);
        }
        return node ? { status: "found", node: node } : { status: "not_found" };
      }
      const serverBefore = (state.feed_window && typeof state.feed_window.before === "number")
        ? state.feed_window.before : 0;
      const peekedAll = Boolean(archiveChunks[0] && archiveChunks[0].cursor) && archiveHasMore === false;
      const hasServerOlder = !peekedAll && (serverBefore > 0 || archiveHasMore === true
        || (archiveHasMore === null && canInvokeLoadOlder()));
      if (!hasServerOlder && olderLoadRoomId !== roomId) return { status: "not_found" };
      const prevArchiveCount = archiveChunks.length;
      const prevMsgCount = (state.messages || []).length;
      const loadPromise = olderLoadRoomId === roomId
        ? (olderLoadPromise || Promise.resolve({ loaded: false }))
        : requestOlderFromServer(state, roomId, projectRoot, { auto: false, skipAnchorRestore: true });
      const res = await loadPromise;
      if (isCancelled() || (res && res.cancelled)) return { status: "cancelled" };
      if (res && res.error) return { status: "error", error: res.error };
      const afterState = common.getCurrentState();
      const afterMsgCount = (afterState && afterState.messages ? afterState.messages : []).length;
      const afterBefore = (afterState && afterState.feed_window && typeof afterState.feed_window.before === "number")
        ? afterState.feed_window.before : 0;
      const progressed = archiveChunks.length > prevArchiveCount || afterMsgCount > prevMsgCount || afterBefore < serverBefore;
      if (!progressed) return { status: "not_found" };
    }
  }

  chat.renderChatArea = renderChatArea;
  chat._ensureMessageCard = ensureMessageCard;
  chat.loadedAnswers = function () {
    const state = common.getCurrentState();
    if (!state) return [];
    const worker = common.workerName(state, null);
    const live = (state.messages || []).filter(m => m.room_id === state.active_room_id);
    return archiveChunks.flatMap(chunk => chunk.messages || []).concat(live)
      .filter(m => !m.deleted_at && !chat._messageHumanKind(m, worker, state));
  };
  chat.createMessageCard = createMessageCard;
})();
