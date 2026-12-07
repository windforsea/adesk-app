(function () {
  "use strict";

  const { common, texts, git, plan } = window.ADesk;

  const TEXTS = texts.blackboard, STEP_LABELS = TEXTS.steps;

  const TOGGLE_TITLE = TEXTS.toggleTitle;
  const SIGNAL_CLASSES = ["signal-lock", "signal-behind", "signal-push"];
  const STEP_SIGNALS = {
    verified: "done", user_accepted: "done", running: "running",
    verification_pending: "check", question: "check",
    interrupted: "blocked", verification_failed: "blocked",
    pending: "pending", skipped: "pending"
  };
  const CLOSED_LIFECYCLES = ["completed", "discarded"];
  plan.lifecycleClosed = proposal => CLOSED_LIFECYCLES.includes(((proposal || {}).plan_lifecycle || {}).state);
  const CLOSE_TITLE = TEXTS.closeTitle;
  const CLOSE_LOCKED_TITLE = TEXTS.closeLockedTitle;
  let closingPlanId = null;

  let isEventsBound = false;

  function escapeRegExp(text) {
    return String(text).replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  }
  function stepPrefix(keys) {
    return keys.step + " ";
  }
  function stepLinePattern(keys) {
    return new RegExp("^- \\[(?: |x)\\] " + escapeRegExp(stepPrefix(keys)) + "\\S+\\. .+");
  }
  function stepSignalPattern(keys) {
    return new RegExp("^\\[( |x)\\] (" + escapeRegExp(stepPrefix(keys)) + "(\\S+?)\\. .+)$");
  }

  function renderPlanFileErrors(state) {
    const container = document.getElementById("bb-plan-file-errors");
    if (!container) return;
    container.textContent = "";
    const failed = (state.proposals || []).filter(function (proposal) {
      const file = proposal.plan_file || {};
      const closed = proposal.status === "rejected" || proposal.status === "cancelled"
        || plan.lifecycleClosed(proposal);
      return closed && ["cleanup_error", "cleanup_pending"].includes(file.status);
    });
    container.hidden = failed.length === 0;
    if (!failed.length) return;
    common.createNode(container, "strong", TEXTS.planFileCleanup);
    failed.forEach(function (proposal) {
      const file = proposal.plan_file || {};
      const title = (proposal.plan_view || {}).title || proposal.id || TEXTS.defaultPlan;
      common.createNode(container, "p", title + (file.path ? " · " + file.path : "") + (file.error ? " · " + file.error : ""));
      const retry = common.createNode(container, "button", TEXTS.retryCleanup, "btn btn-secondary btn-sm");
      retry.type = "button";
      retry.setAttribute("data-action", "plan-file-retry-cleanup");
      retry.disabled = common.isBackendWaiting();
      retry.addEventListener("click", function () {
        retry.disabled = true;
        common.invokeBridge("manage_plan", proposal.id, proposal.approval_id || null, "retry_cleanup")
          .catch(function (error) { retry.disabled = false; common.showInputError(error); });
      });
    });
  }

  function updateBlackboardSignal() {
    const btn = document.getElementById("btn-toggle-right");
    if (!btn) return;
    const state = common.getCurrentState() || {};
    const locks = state.locks || [];
    const gitSignal = git.gitPushSignal ? git.gitPushSignal() : null;
    const sig = locks.length > 0 ? "lock" : gitSignal;
    if (sig === "lock" && !btn.classList.contains("signal-lock")) {
      common.markSignalPhase(btn.closest(".blackboard-wrap") || btn.parentElement);
    }
    SIGNAL_CLASSES.forEach(function (cls) { btn.classList.remove(cls); });
    if (sig) btn.classList.add("signal-" + sig);
    btn.classList.remove("is-blinking");
    if ((sig === "push" || sig === "behind") && git.gitPushBlinking && git.gitPushBlinking()) btn.classList.add("is-blinking");
    const count = btn.querySelector(".bb-tab-count");
    const panel = document.getElementById("panel-right");
    if (count) {
      const pending = git.gitPushCount ? git.gitPushCount() : 0;
      count.hidden = !(pending > 0 && panel && panel.classList.contains("collapsed"));
      count.textContent = pending > 99 ? "99+" : pending ? String(pending) : "";
    }
    const reason = sig === "lock" ? TEXTS.lockReason
      : sig && git.gitPushDescription ? git.gitPushDescription() : "";
    btn.setAttribute("data-tooltip", reason ? TOGGLE_TITLE + " · " + reason : TOGGLE_TITLE);
  }

  function bindBoardEventsOnce() {
    if (isEventsBound) return;
    isEventsBound = true;
    const btnToggleRight = document.getElementById("btn-toggle-right");
    if (btnToggleRight) btnToggleRight.addEventListener("click", function () {
      Promise.resolve().then(updateBlackboardSignal);
    });
    window.addEventListener("resize", function () {
      Promise.resolve().then(updateBlackboardSignal);
    });
    const close = document.getElementById("btn-plan-close");
    if (close) close.addEventListener("click", closeBoardPlan);
  }

  function activeBoardProposal(state, board) {
    return ((state && state.proposals) || []).filter(function (p) {
      return board && board.plan_path && p.plan_path === board.plan_path && !p.deleted_at
        && (!board.room_id || !p.room_id || p.room_id === board.room_id);
    }).sort(function (a, b) { return String(b.created_at || "").localeCompare(String(a.created_at || "")); })[0] || null;
  }
  function boardStepStates(state, board) {
    const proposal = activeBoardProposal(state, board);
    const states = {};
    if (!proposal) return states;
    const progress = (proposal.plan_progress || {}).steps || {};
    ((proposal.plan_view || {}).steps || []).forEach(function (step) {
      const item = progress[step.key];
      if (item && item.state) states[step.number] = item.state;
    });
    return states;
  }
  function openRoomPlan(state, roomId = state && state.active_room_id) {
    return ((state && state.proposals) || []).filter(function (p) {
      const lifecycle = (p.plan_lifecycle || {}).state;
      return p.plan_path && p.approval_id && !p.deleted_at && p.room_id === roomId
        && !["pending", "rejected", "superseded"].includes(p.status)
        && !plan.lifecycleClosed(p)
        && (p.status !== "cancelled" || lifecycle === "question");
    }).sort(function (a, b) { return String(b.created_at || "").localeCompare(String(a.created_at || "")); })[0] || null;
  }
  function renderPlanClose(state) {
    const wrap = document.getElementById("bb-plan-close-wrap");
    const btn = document.getElementById("btn-plan-close");
    if (!wrap || !btn) return;
    const plan = openRoomPlan(state || {});
    wrap.hidden = !plan;
    if (!plan) {
      btn.removeAttribute("data-plan-id");
      return;
    }
    const locked = ((state && state.locks) || []).some(function (lock) { return lock.proposal_id === plan.id; });
    btn.setAttribute("data-plan-id", plan.id);
    btn.setAttribute("data-plan-version", plan.approval_id);
    btn.disabled = locked || closingPlanId === plan.id || common.isBackendWaiting();
    const tip = locked ? CLOSE_LOCKED_TITLE : CLOSE_TITLE;
    wrap.setAttribute("data-tooltip", tip);
    btn.setAttribute("aria-label", TEXTS.closeLabel + tip);
  }
  function closeBoardPlan() {
    const btn = document.getElementById("btn-plan-close");
    const id = btn && btn.getAttribute("data-plan-id");
    if (!id || btn.disabled) return;
    closingPlanId = id;
    Promise.resolve(plan.discardPlan(id, btn.getAttribute("data-plan-version"), btn)).then(function () {
      if (closingPlanId === id) closingPlanId = null;
      renderPlanClose(common.getCurrentState() || {});
    });
  }
  function formatPlanSteps(proposal, keys) {
    const steps = ((proposal && proposal.plan_view) || {}).steps || [];
    if (!steps.length) return "";
    const progress = ((proposal && proposal.plan_progress) || {}).steps || {};
    const prefix = stepPrefix(keys);
    return steps.map(function (step) {
      const item = progress[step.key];
      const done = item && plan.STEP_DONE.includes(item.state);
      const title = step.title || (prefix + step.number);
      return "- [" + (done ? "x" : " ") + "] " + prefix + step.number + ". " + title;
    }).join("\n");
  }
  function visibleHumanText(board, proposal) {
    const source = String(board.human_text || "").replace(/\r\n/g, "\n");
    if (!/^### /m.test(source)) return source;
    const keys = board.keys;
    const linePattern = stepLinePattern(keys);
    const goal = String(board.goal_text || "");
    const steps = String(board.current_text || "").split("\n").filter(function (line) {
      return linePattern.test(line);
    }).join("\n") || formatPlanSteps(proposal, keys);
    return (goal ? "### " + keys.goal + "\n" + goal : "") + (steps ? "\n\n" + steps : "");
  }
  function hasNonEmptySectionContent(text) {
    if (!text || !String(text).trim()) return false;
    return String(text).replace(/^### [^\n]*$/gm, "").trim().length > 0;
  }
  function renderBoardMarkdown(container, text, stepStates, keys) {
    const preview = text.replace(/(^### [^\n]+\n?)([\s\S]*?)(?=^### |$(?![\s\S]))/gm, function (match, heading, body) {
      return body.trim() ? match : heading.trimEnd() + "\n" + TEXTS.emptySection + "\n";
    });
    common.renderMarkdownInto(container, preview);
    container.querySelectorAll("p").forEach(function (paragraph) {
      if (paragraph.textContent === TEXTS.emptySection) paragraph.classList.add("text-empty");
    });
    container.querySelectorAll("li").forEach(function (item) {
      renderStepSignal(item, stepStates || {}, keys);
    });
  }
  function stepSignal(text, stepStates, keys) {
    const match = stepSignalPattern(keys).exec(text.trim());
    if (!match) return null;
    const fallback = match[1] === "x" ? "verified" : "pending";
    const key = STEP_SIGNALS[stepStates[match[3]]] ? stepStates[match[3]] : fallback;
    return { signal: STEP_SIGNALS[key], label: STEP_LABELS[key], title: match[2] };
  }
  function renderTabSteps(text, stepStates, keys) {
    const container = document.getElementById("blackboard-strip-steps");
    if (!container) return;
    container.textContent = "";
    const steps = text.split("\n").filter(function (line) { return /^- \[/.test(line); })
      .map(function (line) { return stepSignal(line.slice(2), stepStates, keys); }).filter(Boolean);
    container.style.setProperty("--bb-tab-step-count", String(steps.length || 1));
    steps.forEach(function (step) {
      const bar = document.createElement("span");
      bar.className = "bb-tab-step is-" + step.signal;
      bar.setAttribute("data-tooltip", step.title + " · " + step.label);
      bar.setAttribute("aria-label", step.title + " · " + step.label);
      container.appendChild(bar);
    });
    container.hidden = steps.length === 0;
  }
  function renderStepSignal(item, stepStates, keys) {
    const step = stepSignal(item.textContent, stepStates, keys);
    if (!step) return;
    const signal = step.signal;
    const label = step.label;
    item.textContent = "";
    item.className = "bb-step is-" + signal;
    const dot = document.createElement("span");
    dot.className = "bb-step-dot";
    dot.textContent = "";
    const title = document.createElement("span");
    title.className = "bb-step-title";
    title.textContent = step.title;
    item.setAttribute("aria-label", step.title + " · " + label);
    dot.setAttribute("aria-hidden", "true");
    item.appendChild(dot);
    item.appendChild(title);
    if (item.parentNode) item.parentNode.classList.add("bb-steps");
  }
  function renderBlackboard(state) {
    bindBoardEventsOnce();
    const bbAiDetails = document.getElementById("bb-ai-details");
    const lockBadge = document.getElementById("lock-badge");
    const blackboardUpdatedAt = document.getElementById("blackboard-updated-at");
    const bbHuman = document.getElementById("bb-human");
    const bbAi = document.getElementById("bb-ai");
    const board = (state && state.blackboard) || {};
    const locks = (state && state.locks) || [];
    if (bbAiDetails) bbAiDetails.hidden = true;
    if (lockBadge) {
      lockBadge.hidden = locks.length === 0;
      if (locks.length > 0) {
        lockBadge.className = "badge badge-lock locked";
        lockBadge.textContent = "lock";
      } else {
        lockBadge.className = "badge badge-lock unlocked";
        lockBadge.textContent = "";
      }
    }
    updateBlackboardSignal();
    const bbView = document.getElementById("bb-view");
    if (bbView) bbView.hidden = false;
    if ((common.activeRoom(state || {}) || {}).hub) {
      if (bbView) bbView.hidden = true;
      document.getElementById("bb-plan-close-wrap").hidden = true;
      document.getElementById("bb-updated-at").hidden = true;
      document.getElementById("bb-plan-file-errors").hidden = true;
      renderTabSteps("", {}, board.keys);
      return;
    }
    renderPlanClose(state);
    if (blackboardUpdatedAt) {
      const title = board.board_path || board.plan_path ? String(board.plan_title || "").trim() : "";
      const confirmed = title && board.plan_path && board.confirmed_at
        ? " · " + new Date(board.confirmed_at).toLocaleString() : "";
      blackboardUpdatedAt.textContent = title + confirmed;
      document.getElementById("bb-updated-at").hidden = !title;
    }
    renderPlanFileErrors(state || {});
    const proposal = activeBoardProposal(state || {}, board);
    const humanPreview = visibleHumanText(board, proposal);
    const stepStates = boardStepStates(state || {}, board);
    renderTabSteps(humanPreview, stepStates, board.keys);
    const hasHumanContent = hasNonEmptySectionContent(humanPreview);
    const clearedHandoff = Boolean(board.human_text && String(board.human_text).trim()) && !hasNonEmptySectionContent(board.human_text);
    if (bbHuman) {
      if (hasHumanContent) {
        renderBoardMarkdown(bbHuman, humanPreview, stepStates, board.keys);
        bbHuman.classList.remove("text-empty");
      } else {
        bbHuman.textContent = "";
        bbHuman.classList.add("text-empty");
      }
    }
    if (bbAi) {
      if (!clearedHandoff && hasNonEmptySectionContent(board.ai_text)) {
        renderBoardMarkdown(bbAi, board.ai_text, {}, board.keys);
        bbAi.classList.remove("text-empty");
      } else {
        bbAi.textContent = TEXTS.noAiLayer;
        bbAi.classList.add("text-empty");
      }
    }
    Promise.resolve().then(updateBlackboardSignal);
  }
  plan.openRoomPlan = openRoomPlan;
  plan.renderBlackboard = renderBlackboard;
  plan.updateBlackboardSignal = updateBlackboardSignal;
})();
