(function () {
  "use strict";

  const { common, texts, chat, plan } = window.ADesk;
  const TEXTS = texts.proposals;
  const zoneEl = document.getElementById("chat-actions");
  const resizerEl = document.getElementById("chat-actions-resizer");
  const feedEl = document.getElementById("chat-messages");
  const choices = new Map();
  const MIN_ZONE_PX = 48;
  const zoneDrag = common.createDragGesture();

  function awaitingApproval(proposal) {
    return !proposal.status || proposal.status === "pending";
  }

  function setCollapsed(card, toggle, collapsed) {
    card.classList.toggle("is-collapsed", collapsed);
    toggle.setAttribute("aria-expanded", String(!collapsed));
    toggle.textContent = collapsed ? TEXTS.expand : TEXTS.collapse;
  }

  function reportKind(message, state) {
    if (message.purpose === "assertion_judge") return "action_question";
    const question = message.task_question;
    if (question && plan.questionCurrent(state, message, question)
      && plan.questionInputState(message, state).human) return "action_question";
    return message.step_boundary ? "action_step" : "action_result";
  }

  function frameCard(key, kind, card) {
    card.classList.add("action-card");
    const head = card.children[0];
    const toggle = document.createElement("button");
    toggle.type = "button";
    toggle.className = "btn btn-secondary btn-xs action-card-toggle";
    toggle.addEventListener("click", function () {
      const opened = card.classList.contains("is-collapsed");
      choices.set(key, opened);
      setCollapsed(card, toggle, !opened);
      common.saveCardSection(kind, opened, toggle);
    });
    (head || card).appendChild(toggle);
    const opened = choices.has(key) ? choices.get(key) : common.cardSectionOpen(kind, true);
    setCollapsed(card, toggle, !opened);
    return card;
  }

  function proposalSignature(proposal, state) {
    const agents = ((state.settings || {}).agents || []).map(a => [a.name, a.installed, a.task_enabled]);
    return JSON.stringify([proposal, common.roomToggle("executor_auto", common.findRoom(state, proposal.room_id)),
      agents, common.isBackendWaiting()]);
  }

  function reportSignature(message, state) {
    const source = message.purpose === "assertion_judge"
      ? (state.messages || []).find(m => m.id === message.task_report_id && m.room_id === message.room_id && !m.deleted_at)
      : message;
    const proposalId = source?.task_question?.proposal_id || message.plan_result?.proposal_id;
    const proposal = (state.proposals || []).find(p => p.id === proposalId)
      || plan.stepBoundaryProposal(message, state);
    const relay = plan.taskResultRelay(message, state);
    const applicant = source?.task_question && state.settings?.agents?.find(a => a.identity === proposal?.agent_id);
    return JSON.stringify([message, source === message ? null : source,
      proposal && proposalSignature(proposal, state),
      applicant && [applicant.name, applicant.chat_enabled],
      source?.task_question && plan.questionInputState(source, state),
      plan.relayRunning(message, state), relay?.status,
      (state.locks || []).some(lock => lock.proposal_id === proposalId)]);
  }

  function renderActionZone(state, roomId) {
    if (!zoneEl) return;
    const proposals = roomId ? (state.proposals || [])
      .filter(p => p.room_id === roomId && awaitingApproval(p))
      .sort((a, b) => String(a.created_at || "").localeCompare(String(b.created_at || ""))) : [];
    const existing = new Map();
    Array.from(zoneEl.children).forEach(child => {
      const key = child.getAttribute("data-render-key");
      if (key) existing.set(key, child);
    });
    const desired = proposals.map(function (proposal) {
      const key = "p:" + proposal.id;
      const signature = proposalSignature(proposal, state);
      const reused = existing.get(key);
      if (reused && reused._renderSig === signature) return reused;
      const card = frameCard(key, "action_proposal", plan.createInlineProposalCard(proposal));
      card.setAttribute("data-render-key", key);
      card._renderSig = signature;
      return card;
    });
    const reports = roomId ? (state.messages || [])
      .filter(m => m.room_id === roomId && !m.deleted_at
        && (m.plan_result || m.step_boundary || m.task_question || m.purpose === "assertion_judge"))
      .sort((a, b) => String(a.created_at || "").localeCompare(String(b.created_at || ""))) : [];
    reports.forEach(function (message) {
      const key = "m:" + message.id;
      const signature = reportSignature(message, state);
      const reused = existing.get(key);
      if (reused && reused._renderSig === signature) {
        desired.push(reused);
        return;
      }
      const action = plan.createReportActionCard(message, state);
      if (!action) return;
      const card = frameCard(key, reportKind(message, state), action);
      card.setAttribute("data-render-key", key);
      card._renderSig = signature;
      desired.push(card);
    });
    const keep = new Set(desired);
    Array.from(zoneEl.children).forEach(child => { if (!keep.has(child)) child.remove(); });
    desired.forEach(function (node, index) {
      if (zoneEl.children[index] === node) return;
      if (node.parentElement === zoneEl) node.remove();
      zoneEl.insertBefore(node, zoneEl.children[index] || null);
    });
    zoneEl.hidden = desired.length === 0;
  }

  function setZoneCap(height, pinFeed) {
    zoneEl.style.maxHeight = height === null ? "" : Math.round(height) + "px";
    if (pinFeed && feedEl) feedEl.scrollTop = feedEl.scrollHeight;
  }

  function finishResize() {
    document.body.classList.remove("action-zone-resizing");
  }

  function resizeDown(e) {
    if (zoneDrag.current() || (e.button !== undefined && e.button !== 0)) return;
    const pin = Boolean(feedEl) && feedEl.scrollHeight - feedEl.scrollTop - (feedEl.clientHeight || 0) < 4;
    Object.assign(zoneDrag.start(e, resizerEl), { y: e.clientY, height: zoneEl.getBoundingClientRect().height,
      cap: zoneEl.style.maxHeight || "", pin: pin, requested: null });
  }

  function resizeMove(e) {
    if (!zoneDrag.matches(e)) return;
    const g = zoneDrag.current();
    const delta = e.clientY - g.y;
    if (!zoneDrag.passThreshold(delta)) return;
    document.body.classList.add("action-zone-resizing");
    g.requested = Math.max(MIN_ZONE_PX, g.height + delta);
    setZoneCap(g.requested, g.pin);
    e.preventDefault();
  }

  function resizeUp(e) {
    if (!zoneDrag.matches(e)) return;
    if (Number.isFinite(e.clientY)) resizeMove(e);
    const g = zoneDrag.end(e);
    finishResize();
    if (g.dragging && g.requested > zoneEl.getBoundingClientRect().height + 1) setZoneCap(null, g.pin);
  }

  function resizeCancel(e) {
    if (!zoneDrag.matches(e)) return;
    const g = zoneDrag.cancel();
    finishResize();
    if (g.dragging) zoneEl.style.maxHeight = g.cap;
  }

  if (zoneEl && resizerEl) {
    resizerEl.addEventListener("pointerdown", resizeDown);
    resizerEl.addEventListener("lostpointercapture", resizeCancel);
    common.bindDragWindow({ move: resizeMove, up: resizeUp, cancel: resizeCancel });
  }

  chat.renderActionZone = renderActionZone;
})();
