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
  const motions = new Map();
  const leaving = new Set();
  let shownRoom;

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
      common.saveCardSection(kind, opened, toggle, saved => {
        choices.set(key, saved);
        setCollapsed(card, toggle, !saved);
      }, true);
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
      plan.stepUsagePending(message),
      applicant && [applicant.name, applicant.chat_enabled],
      source?.task_question && plan.questionInputState(source, state),
      plan.relayRunning(message, state), relay?.status,
      (state.locks || []).some(lock => lock.proposal_id === proposalId)]);
  }

  const MOTION_STYLES = ["transform", "clipPath", "marginBottom"];

  function keepFeed(change) {
    const before = feedEl ? feedEl.getBoundingClientRect().top : 0;
    change();
    if (!feedEl) return;
    const moved = feedEl.getBoundingClientRect().top - before;
    if (moved) feedEl.scrollTop += moved;
  }

  function placeCard(motion, shown) {
    const card = motion.card;
    const height = card.getBoundingClientRect().height;
    const rest = height * (1 - shown);
    card.style.transform = "translateY(" + (-rest) + "px)";
    card.style.clipPath = "inset(" + rest + "px 0 0 0)";
    card.style.marginBottom = (-(height + motion.gap) * (1 - shown)) + "px";
    if (!motion.zone) return;
    zoneEl.style.marginTop = motion.zone.top * shown + "px";
    if (resizerEl) resizerEl.style.marginTop = (-motion.zone.line * (1 - shown)) + "px";
  }

  function settleCard(card) {
    const motion = motions.get(card);
    if (!motion) return;
    if (motion.frame !== null) common.cancelRaf(motion.frame);
    motion.finish();
  }

  function handOver(old, card) {
    const motion = motions.get(old);
    if (!motion || !motion.opening) return false;
    motions.delete(old);
    MOTION_STYLES.forEach(name => { old.style[name] = ""; });
    motion.card = card;
    motions.set(card, motion);
    return true;
  }

  function slideCard(card, opening, withZone) {
    settleCard(card);
    const style = typeof window.getComputedStyle === "function" ? window.getComputedStyle(zoneEl) : null;
    const others = Array.from(zoneEl.children).some(child => child !== card);
    const motion = { card, opening, frame: null, gap: others ? parseFloat(style && style.rowGap) || 0 : 0,
      zone: withZone ? { top: parseFloat(style && style.marginTop) || 0,
        line: resizerEl ? resizerEl.getBoundingClientRect().height : 0 } : null };
    const slide = common.slideEasing();
    motion.finish = function () {
      const target = motion.card;
      motions.delete(target);
      MOTION_STYLES.forEach(name => { target.style[name] = ""; });
      if (motion.zone) {
        zoneEl.style.marginTop = "";
        if (resizerEl) resizerEl.style.marginTop = "";
      }
      if (opening) return;
      leaving.delete(target);
      target.remove();
      if (!zoneEl.children.length) zoneEl.hidden = true;
    };
    motions.set(card, motion);
    function step() {
      motion.frame = null;
      const frame = slide.next();
      if (frame.progress >= 1) { keepFeed(motion.finish); return; }
      keepFeed(() => placeCard(motion, opening ? frame.eased : 1 - frame.eased));
      motion.frame = common.raf(step);
    }
    if (slide.reduced) step();
    else {
      placeCard(motion, opening ? 0 : 1);
      motion.frame = common.raf(step);
    }
  }

  function renderActionZone(state, roomId) {
    if (!zoneEl) return;
    const animate = roomId === shownRoom;
    if (!animate) {
      Array.from(motions.keys()).forEach(settleCard);
      shownRoom = roomId;
    }
    const entering = [];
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
      if (!reused) entering.push(card);
      else handOver(reused, card);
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
      if (!reused) entering.push(card);
      else handOver(reused, card);
      desired.push(card);
    });
    const keep = new Set(desired);
    const keys = new Set(desired.map(node => node.getAttribute("data-render-key")));
    const leavers = [];
    Array.from(zoneEl.children).forEach(function (child) {
      if (keep.has(child) || leaving.has(child)) return;
      if (animate && !keys.has(child.getAttribute("data-render-key"))) leavers.push(child);
      else child.remove();
    });
    const zoneEmptied = desired.length === 0 && leaving.size === 0;
    leavers.forEach(function (card) {
      leaving.add(card);
      card.removeAttribute("data-render-key");
      card.inert = true;
    });
    desired.forEach(function (node, index) {
      const live = Array.from(zoneEl.children).filter(child => !leaving.has(child));
      if (live[index] === node) return;
      if (node.parentElement === zoneEl) node.remove();
      zoneEl.insertBefore(node, live[index] || null);
    });
    const wasHidden = zoneEl.hidden;
    zoneEl.hidden = desired.length === 0 && leaving.size === 0;
    if (!animate) return;
    leavers.forEach((card, index) => slideCard(card, false, zoneEmptied && index === 0));
    entering.forEach((card, index) => slideCard(card, true, wasHidden && index === 0));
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
