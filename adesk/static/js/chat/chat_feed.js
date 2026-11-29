(function () {
  "use strict";

  const { common, texts, chat, rooms, plan } = window.ADesk;
  let renderPet;
  chat.configurePetRender = function (render) { renderPet = render; };
  const cards = chat._messageCards;
  const feedEl = document.getElementById("chat-messages");
  const TEXTS = texts.feed;
  const FEED_CARD_WINDOW = 60;
  const FEED_PREFETCH_REMAINING = 10;
  function resultControlsState(proposal) {
    return proposal && [proposal.approval_id, proposal.run_id,
      proposal.status, proposal.room_id, proposal.plan_lifecycle, proposal.plan_progress,
      proposal.step_boundary, proposal.plan_view];
  }
  function renderChatArea(state) {
    const activeRoom = common.activeRoom(state);
    chat.renderChatStatusBar(state, activeRoom);
    renderPet(state);
    const nearBottom = isNearBottom(feedEl);
    chat.renderActionZone(state, activeRoom ? activeRoom.id : null);
    if (!activeRoom) {
      lastFeedRoomId = null;
      feedWindowStart = null;
      feedEl.onscroll = null;
      rooms.setActiveRoomTitle(TEXTS.noRoomTitle, true);
      feedEl.innerHTML = '<div class="text-empty" style="text-align:center; padding:40px;">' + TEXTS.selectRoom + '</div>';
      chat.updateContextMeter(state, null);
      if (chat.chatJump) { chat.chatJump.reset(); chat.chatJump.update(); }
      return;
    }
    rooms.setActiveRoomTitle(rooms.isDefaultRoomTitle(activeRoom.title) ? "" : activeRoom.title || TEXTS.roomFallback, false);
    renderMessagesAndProposals(state, activeRoom.id, false, nearBottom);
    chat.updateContextMeter(state, activeRoom);
  }
  function isNearBottom(feed) {
    return (feed.scrollHeight - feed.scrollTop - (feed.clientHeight || 0)) < 80;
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
  let feedWindowStart = null;
  let feedExpanded = false;
  let olderLoadRoomId = null;
  let olderLoadToken = 0;
  function feedItemKey(item) {
    return (item.type === "proposal" ? "p:" : "m:") + item.data.id;
  }
  function alwaysVisible(item) {
    return item.type === "live_progress" || (item.type === "message"
      && item.group.some(m => (m.task_question || {}).state === "waiting"
        || (m.status ? m.status === "progress" || m.status === "running" : m.progress === true)));
  }
  function proposalAfterStart(proposal, feedWindow) {
    if (!feedWindow || !(feedWindow.before > 0) || !feedWindow.start_at) return true;
    if (!proposal.created_at) return false;
    const pTime = Date.parse(proposal.created_at);
    const sTime = Date.parse(feedWindow.start_at);
    if (Number.isFinite(pTime) && Number.isFinite(sTime)) return pTime >= sTime;
    return String(proposal.created_at) >= String(feedWindow.start_at);
  }
  function buildFeedData(state, roomId) {
    const allMessages = (state.messages || []).filter(function (m) {
      return !m.deleted_at;
    });
    const allRoomMessages = allMessages.filter(function (m) {
      return m.room_id === roomId;
    });
    const roomMessages = allRoomMessages.filter(function (m) {
      return !m.feed_hidden && m.purpose !== "context_clear";
    });
    const allRoomProposals = (state.proposals || []).filter(function (p) {
      return p.room_id === roomId;
    });
    const roomProposals = allRoomProposals.filter(function (p) {
      return proposalAfterStart(p, state.feed_window);
    });
    const liveProgress = chat._filterLiveProgress(state, roomId, allRoomMessages);
    const items = [];
    for (let i = 0; i < roomMessages.length; i++) {
      items.push({ type: "message", data: roomMessages[i], time: new Date(roomMessages[i].created_at || 0) });
    }
    for (let j = 0; j < roomProposals.length; j++) {
      items.push({ type: "proposal", data: roomProposals[j], time: new Date(roomProposals[j].created_at || 0) });
    }
    for (let k = 0; k < liveProgress.length; k++) {
      items.push({ type: "live_progress", data: liveProgress[k], time: new Date(liveProgress[k].created_at || 0) });
    }
    items.sort(function (a, b) { return a.time - b.time; });
    const settings = state.settings || {};
    const worker = common.workerName(state, null);
    const grouped = [];
    items.forEach(function (item) {
      const isMsgOrLive = item.type === "message" || item.type === "live_progress";
      const pKey = isMsgOrLive ? chat._progressGroupKey(item.data, worker, state) : null;
      const last = grouped[grouped.length - 1];
      if (pKey && last && last.type === item.type && last.progressKey === pKey) {
        last.group.push(item.data);
      } else {
        grouped.push({ type: item.type, data: item.data, group: isMsgOrLive ? [item.data] : null, progressKey: pKey });
      }
    });
    const history = grouped.filter(item => !alwaysVisible(item));
    return { allMessages, allRoomMessages, roomMessages, allRoomProposals, roomProposals, items, grouped, history, settings, worker };
  }
  function captureScrollAnchor(feed) {
    const top = feed.getBoundingClientRect().top;
    const anchor = Array.from(feed.children).find(node => node.getAttribute("data-render-key")
      && node.getBoundingClientRect().bottom > top);
    return { anchor, before: anchor && anchor.getBoundingClientRect().top };
  }
  function restoreScrollAnchor(feed, roomId, anchor, before) {
    const restore = function () {
      if (lastFeedRoomId !== roomId || !anchor || anchor.parentElement !== feed) return;
      feed.scrollTop += anchor.getBoundingClientRect().top - before;
    };
    restore();
    if (window.requestAnimationFrame) window.requestAnimationFrame(function () {
      restore();
      window.requestAnimationFrame(restore);
    });
  }
  function renderMessagesAndProposals(state, roomId, loadingOlder, wasNearBottom) {
    const feed = feedEl;
    const data = buildFeedData(state, roomId);
    const { allMessages, allRoomMessages, allRoomProposals, items, grouped, history, settings, worker } = data;
    const roomChanged = lastFeedRoomId !== roomId;
    lastFeedRoomId = roomId;
    if (roomChanged) {
      feedWindowStart = null;
      feedExpanded = false;
    }
    feed.onscroll = null;
    if (items.length === 0) {
      feed.innerHTML = '<div class="text-empty" style="text-align:center; padding:40px;">' + TEXTS.empty + '</div>';
      chat._createCleanupBars(state, roomId).forEach(bar => feed.appendChild(bar));
      if (chat.chatJump) { chat.chatJump.reset(); chat.chatJump.update(); }
      return;
    }
    const existing = {};
    let previousCount = 0;
    Array.from(feed.children).forEach(function (child) {
      const key = child.getAttribute ? child.getAttribute("data-render-key") : null;
      if (key) {
        existing[key] = child;
        previousCount++;
      }
    });
    const nearBottom = typeof wasNearBottom === "boolean" ? wasNearBottom : isNearBottom(feed);
    const context = JSON.stringify([settings.operator_name, settings.worker,
      (settings.agents || []).map(function (a) { return [a.name, a.identity]; })]);
    const messagesById = firstByKey(allMessages, m => m.id);
    const proposalsById = firstByKey(allRoomProposals, p => p.id);
    const relaysByReport = firstByKey(allRoomMessages.filter(m => m.purpose === "task_relay"), m => m.task_report_id);
    const requestsById = firstByKey(state.requests || [], q => q.id);
    const proposalLocks = locksByProposal(state.locks || []);
    let start = feedExpanded ? history.findIndex(item => feedItemKey(item) === feedWindowStart) : -1;
    if (start < 0) start = Math.max(0, history.length - FEED_CARD_WINDOW);
    feedWindowStart = history[start] ? feedItemKey(history[start]) : null;
    const visibleHistory = new Set(history.slice(start));
    const desired = [];
    const serverBefore = (state.feed_window && typeof state.feed_window.before === "number")
      ? state.feed_window.before : 0;
    const hasServerOlder = start === 0 && serverBefore > 0;
    if (start > 0 || hasServerOlder) {
      const more = document.createElement("button");
      more.type = "button";
      more.className = "feed-load-older";
      const busy = hasServerOlder && olderLoadRoomId === roomId;
      more.disabled = busy;
      more.textContent = busy ? TEXTS.loadingOlder : TEXTS.loadOlder;
      const loadOlder = function () {
        if (start > 0) {
          const { anchor, before } = captureScrollAnchor(feed);
          feedExpanded = true;
          feedWindowStart = feedItemKey(history[Math.max(0, start - FEED_CARD_WINDOW)]);
          renderMessagesAndProposals(state, roomId, true);
          restoreScrollAnchor(feed, roomId, anchor, before);
          return;
        }
        if (!hasServerOlder || olderLoadRoomId === roomId) return;
        olderLoadRoomId = roomId;
        const token = ++olderLoadToken;
        const prevFirstKey = feedWindowStart;
        more.disabled = true;
        more.textContent = TEXTS.loadingOlder;
        Promise.resolve().then(function () {
          return common.invokeBridge("load_older_messages");
        }).then(function (res) {
          const nextState = res && res.state ? res.state : res;
          if (!nextState || !Array.isArray(nextState.messages)) return;
          if (lastFeedRoomId !== roomId || nextState.active_room_id !== roomId) return;
          if (rooms.roomViewCache && rooms.roomViewCache.isStale(nextState)) return;
          if (rooms.roomViewCache) rooms.roomViewCache.remember(nextState);
          common.setCurrentState(nextState);
          if (olderLoadToken === token) olderLoadRoomId = null;
          const { anchor, before } = captureScrollAnchor(feed);
          const nextHistory = buildFeedData(nextState, roomId).history;
          const prevIndex = prevFirstKey ? nextHistory.findIndex(item => feedItemKey(item) === prevFirstKey) : -1;
          const nextStart = prevIndex >= 0
            ? Math.max(0, prevIndex - FEED_CARD_WINDOW)
            : Math.max(0, nextHistory.length - FEED_CARD_WINDOW);
          feedExpanded = true;
          feedWindowStart = nextHistory[nextStart] ? feedItemKey(nextHistory[nextStart]) : null;
          renderMessagesAndProposals(nextState, roomId, true);
          restoreScrollAnchor(feed, roomId, anchor, before);
        }, function (err) {
          if (common.showInputError) common.showInputError(err);
        }).finally(function () {
          if (olderLoadToken === token) {
            olderLoadRoomId = null;
            const btn = feed.querySelector(".feed-load-older");
            if (btn) {
              btn.disabled = false;
              btn.textContent = TEXTS.loadOlder;
            }
          }
        });
      };
      more.addEventListener("click", loadOlder);
      desired.push(more);
      let previousTop = feed.scrollTop;
      feed.onscroll = function () {
        const upward = feed.scrollTop < previousTop;
        previousTop = feed.scrollTop;
        if (!upward) return;
        const threshold = history[Math.min(start + FEED_PREFETCH_REMAINING, history.length - 1)];
        const node = threshold && feed.querySelector('[data-render-key="' + feedItemKey(threshold) + '"]');
        if (node && node.getBoundingClientRect().top >= feed.getBoundingClientRect().top) loadOlder();
      };
    }
    let addedHuman = false;
    let addedCard = false;
    grouped.filter(item => alwaysVisible(item) || visibleHistory.has(item)).forEach(function (item) {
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
      const judgmentReport = isCardMsg && item.data.purpose === "assertion_judge"
        ? messagesById.get(item.data.task_report_id) : null;
      const judgmentProposal = judgmentReport && proposalsById.get((judgmentReport.task_question || {}).proposal_id);
      const boundaryProposal = isCardMsg && item.data.step_boundary && !item.data.plan_result
        && plan.stepBoundaryProposal ? plan.stepBoundaryProposal(item.data, state) : null;
      const signature = isCardMsg
        ? JSON.stringify([item.group, rooms.deletionBlockReason(state, item.data.room_id), context,
          resultControlsState(resultProposal),
          relay, relayReport, relayReport && plan.taskResultRelay(relayReport, state)?.id,
          resultControlsState(relayReport && proposalsById.get(relayReport.plan_result?.proposal_id)),
          proposalLocks.get((item.data.plan_result || relayReport?.plan_result)?.proposal_id) || [],
          cards.deliveryEntries(item.data, state),
          linkedReq && [linkedReq.model, linkedReq.effort], judgmentReport, judgmentProposal,
          isCardMsg && plan.relayRunning(item.data, state),
          isCardMsg && [chat._sessionRecommendationBusy(item.data, state), chat._sessionRecommendationBusy(relayReport, state)],
          (item.data.task_question || judgmentReport) && plan.questionInputState(judgmentReport || item.data, state),
          resultControlsState(boundaryProposal),
          Boolean(item.data.step_boundary) && common.roomToggle("executor_auto", common.findRoom(state, roomId))])
        : null;
      let node = existing[key];
      if (!node || signature === null || node._renderSig !== signature) {
        node = isLive
          ? chat._createLiveProgressCard(item.data, worker, state, item.group)
          : (isMessage
            ? createMessageCard(item.data, worker, state, item.group)
            : plan.createProposalRecord(item.data));
        node.setAttribute("data-render-key", key);
        node._renderSig = signature;
        if (!existing[key]) addedCard = true;
        if (isMessage && !existing[key] && node.classList.contains("sender-human")) addedHuman = true;
      }
      desired.push(node);
    });
    const desiredNodes = new Set(desired);
    Array.from(feed.children).forEach(function (child) {
      if (!desiredNodes.has(child)) child.remove();
    });
    desired.forEach(function (node, index) {
      if (feed.children[index] === node) return;
      if (node.parentElement === feed) node.remove();
      feed.insertBefore(node, feed.children[index] || null);
    });
    const working = (state.runs || []).some(run => run.room_id === roomId && chat._runIsActive(run));
    const resumeBar = working ? null : chat._createResumeBar(state, roomId);
    if (resumeBar) feed.appendChild(resumeBar);
    chat._createCleanupBars(state, roomId).forEach(bar => feed.appendChild(bar));
    const follow = !loadingOlder && (roomChanged || previousCount === 0 || nearBottom || addedHuman);
    if (follow) {
      feed.scrollTop = feed.scrollHeight;
    }
    if (chat.chatJump) {
      if (roomChanged) chat.chatJump.reset();
      else if (!loadingOlder && !follow && addedCard) chat.chatJump.notifyAdded();
      chat.chatJump.update();
    }
  }

  function createMessageCard(msg, currentWorker, state, progressGroup) {
    const notice = cards.createSystemNotice(msg, state);
    if (notice) return notice;
    if (msg.progress === true && Array.isArray(msg.desk_requests)) return chat._createDeskProgress(msg);
    const card = document.createElement("div");
    const st = state || common.getCurrentState();
    const humanKind = chat._messageHumanKind(msg, currentWorker, st);
    const isHuman = Boolean(humanKind);
    const isProgress = msg.progress === true || msg.status === "progress";
    const group = Array.isArray(progressGroup) && progressGroup.length > 0 ? progressGroup : [msg];
    const groupIds = group.map(function (m) { return m.id; }).filter(Boolean);
    card._progressGroup = group.slice();
    card._progressGroupIds = groupIds.slice();
    card._progressGroupKey = chat._progressGroupKey(msg, currentWorker, st);
    card.className = "message-card " + (isHuman ? "sender-human" : "sender-ai") + (isProgress ? " message-progress" : "");
    if (humanKind === "other") card.classList.add("is-other");
    const header = document.createElement("div");
    header.className = "message-header";
    const deliveryList = isHuman ? cards.createDeliveryList(msg, st) : null;
    const hasDeliveryList = Boolean(deliveryList && deliveryList.children.length);
    const hasDeliveryTarget = Boolean(deliveryList && deliveryList.querySelector(".target-badge"));
    if (isHuman) {
      const headerMain = document.createElement("div");
      headerMain.className = "message-header-main";
      cards.appendSenderBadges(headerMain, msg, st, humanKind, { omitTargetBadge: hasDeliveryTarget });
      if (hasDeliveryList) headerMain.appendChild(deliveryList);
      header.appendChild(headerMain);
      const headerActions = document.createElement("div");
      headerActions.className = "message-header-actions";
      if (msg.billing === "api") {
        const billing = document.createElement("span");
        billing.className = "badge-tag message-billing";
        billing.textContent = TEXTS.apiCredit;
        headerActions.appendChild(billing);
      }
      cards.appendMessageActions(headerActions, card, msg, st, group, groupIds);
      header.appendChild(headerActions);
    } else {
      cards.appendSenderBadges(header, msg, st, humanKind);
      if (msg.billing === "api") {
        const billing = document.createElement("span");
        billing.className = "badge-tag message-billing";
        billing.textContent = TEXTS.apiCredit;
        header.appendChild(billing);
      }
      cards.appendMessageActions(header, card, msg, st, group, groupIds);
    }
    const completionReport = !isHuman && plan.isTaskCompletionReport(msg);
    const showBody = isHuman || (!msg.task_question && !(msg.purpose === "assertion_judge" && msg.assertion_judgment)
      && !(completionReport && msg.has_raw_text));
    const body = cards.createMessageBody(msg, isHuman, showBody, currentWorker, st, group);
    card.appendChild(header);
    const outcome = !isHuman && chat.createReportOutcome(msg, st);
    if (outcome) card.appendChild(outcome);
    if (showBody) card.appendChild(body);
    if (!isHuman) cards.appendMarkerValues(card, msg);
    if (!isHuman && msg.implementation_control) cards.appendDeliveryList(card, msg, st);
    if (isHuman && msg.input_payload && msg.input_payload.plan_reference) cards.appendPlanReference(card, msg, st);
    cards.appendMessageNotices(card, msg);
    cards.appendEvidenceNotices(card, msg);
    cards.arrangeReportResult(card, msg, outcome, completionReport);
    return cards.wrapReportGroup(card, msg, st);
  }

  chat.renderChatArea = renderChatArea;
  chat.createMessageCard = createMessageCard;
})();
