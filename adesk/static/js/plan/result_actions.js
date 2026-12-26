(function () {
  "use strict";

  const { common, texts, plan } = window.ADesk;
  plan.STEP_DONE = Object.freeze(["verified", "user_accepted"]);
  const TEXTS = texts.resultCards;
  const text = common.createNode;
  function button(parent, label, action, handler) {
    return common.cardButton(parent, label, "data-result-action", action, action === "accept" || action === "next_step", handler);
  }
  const PLAN_CHANGED_REASON = TEXTS.planChangedReason;
  const boundaryInputs = new Map();
  let usageComplete;

  function isBoundaryWaiting(boundary) {
    return boundary?.state === "waiting" && !boundary.auto_starting;
  }

  plan.configureStepUsage = function (isComplete) { usageComplete = isComplete; };
  plan.hasWaitingSteps = state => state?.proposals?.some(p => isBoundaryWaiting(p.step_boundary))
    || state?.messages?.some(m => isBoundaryWaiting(m.step_boundary));
  plan.stepUsagePending = message => isBoundaryWaiting(message.step_boundary)
    && message.step_boundary.blocked_reason !== PLAN_CHANGED_REASON && !usageComplete();

  plan.appendStepUsageNotice = function (parent) {
    text(parent, "p", TEXTS.stepUsagePending, "step-usage-pending").setAttribute("role", "status");
  };

  function resultApproval(result) {
    return result.approval_id || (result.binding || {}).approval_id;
  }

  function lockActionControls(actions, selector) {
    const controls = Array.from(actions.querySelectorAll(selector))
      .filter(node => !node.disabled);
    controls.forEach(node => { node.disabled = true; });
    return controls;
  }

  function reportInvoker(actions, messageId, approvalId) {
    let pending = false;
    return function invoke(action, values) {
      if (pending || common.isBackendWaiting()) return Promise.resolve();
      pending = true;
      const controls = lockActionControls(actions, "button, textarea, select, input");
      return common.invokeBridge("review_task_report", messageId, approvalId, action, values)
        .catch(error => {
          pending = false;
          controls.forEach(node => { node.disabled = false; });
          common.showInputError(error);
          throw error;
        });
    };
  }

  function appendStepActions(actions, proposal, boundary, invoke, state, onToggle) {
    actions.classList.add("step-executor-actions", "plan-executor-options");
    const pick = boundary.pick || { first: boundary.recommended, second: boundary.previous, chosen: "first" };
    const room = common.findRoom(state, proposal.room_id);
    const proceed = (choice, values) => invoke("next_step", { token: boundary.token, choice, ...values }).catch(function () {});
    let single = actions;
    let wave = null;
    if (boundary.wave_candidates?.length) {
      if (!boundaryInputs.has(boundary.token)) boundaryInputs.set(boundary.token, {});
      single = text(null, "div", null, "plan-executor-options");
      wave = plan.waveExecutorActions(actions, single, boundary, boundaryInputs.get(boundary.token), (parent, values) => {
        const run = button(parent, TEXTS.proceed, "next_step", () => {
          if (!run.disabled) proceed("recommended", values());
        });
        return run;
      }, () => true, onToggle);
      actions.appendChild(single);
    }
    plan._planExecutorActions(single, { ...proposal, executor_pick: pick },
      choice => proceed(choice, wave?.values()), { manual: !common.roomToggle("executor_auto", room) });
  }

  function boundaryProposal(message, state) {
    const boundary = message.step_boundary;
    if (!isBoundaryWaiting(boundary) || boundary.blocked_reason === PLAN_CHANGED_REASON) return null;
    const proposal = (state.proposals || []).find(p => p.step_boundary && p.step_boundary.token === boundary.token);
    if (!proposal || proposal.room_id !== message.room_id || proposal.room_id !== state.active_room_id
        || proposal.run_id !== boundary.run_id || (boundary.approval_id || proposal.approval_id) !== proposal.approval_id
        || proposal.status !== "completed" || plan.lifecycleClosed(proposal)) return null;
    return proposal;
  }

  function renderResultActionCard(message, state) {
    const result = message.plan_result;
    const boundary = message.step_boundary;
    const proposal = result ? (state.proposals || []).find(p => p.id === result.proposal_id)
      : boundaryProposal(message, state);
    if (!proposal || (result && (proposal.room_id !== message.room_id || proposal.run_id !== message.run_id
        || proposal.approval_id !== resultApproval(result) || ["running", "approved"].includes(proposal.status)
        || plan.lifecycleClosed(proposal)
        || boundary?.blocked_reason === PLAN_CHANGED_REASON))) return null;
    const next = !result || (isBoundaryWaiting(boundary) && proposal.status === "completed"
      && proposal.step_boundary?.token === boundary.token);
    const target = next && proposal.plan_view?.steps?.find(step => step.key === boundary.target_step);
    const numbers = next && (boundary.wave_candidates?.length
      ? boundary.wave_candidates.map(step => step.number) : boundary.wave_numbers);
    const nextHeading = next ? TEXTS.nextStep(boundary.target_number || target?.number || "")
      + (boundary.target_title || target?.title || TEXTS.chooseExecutor) : TEXTS.resultAction;
    const card = actionCard(nextHeading, proposal);
    const heading = card.querySelector(".decision-heading").querySelector("span");
    const singleHeading = heading.textContent;
    const work = next ? text(card, "div") : null;
    function showSteps(enabled, keys) {
      const rows = keys && boundary.wave_candidates?.length
        ? boundary.wave_candidates.filter(step => keys.includes(step.key)) : null;
      const chosen = rows ? rows.map(step => step.number) : numbers || [];
      const label = !chosen.length ? TEXTS.chooseSteps
        : rows?.length === 1 ? TEXTS.nextStep(rows[0].number) + (rows[0].title || "") : TEXTS.nextWave(chosen.join("·"));
      heading.textContent = enabled ? planHeading(label, proposal) : singleHeading;
      work.replaceChildren();
      if (enabled) {
        (proposal.plan_view?.steps || []).filter(step => chosen.includes(step.number) && step.work).forEach(step => {
          const item = text(work, "div", null, "step-executor-work");
          text(item, "div", texts.planCards.step(step.number, step.title || ""), "step-executor-title");
          common.renderMarkdownInto(text(item, "div", null, "md-body"), step.work);
        });
      } else if (next && (boundary.target_work || target?.work)) {
        common.renderMarkdownInto(text(work, "div", null, "step-executor-work md-body"), boundary.target_work || target.work);
      }
    }
    if (next) showSteps(Boolean(numbers && boundary.wave_enabled !== false));
    const actions = text(card, "div", "", "inline-proposal-actions task-report-actions");
    const invoke = reportInvoker(actions, message.id, result ? resultApproval(result) : proposal.approval_id);
    if (result) {
      const controls = result.controls || [];
      const progress = proposal.plan_progress || {};
      const steps = Object.values(progress.steps || {});
      const recoverCompletion = result.review === "accepted" && message.status === "completed"
        && message.process_ended === true && progress.execution === "completed" && steps.length > 0
        && steps.every(step => plan.STEP_DONE.includes(step.state) || step.state === "skipped")
        && !(state.locks || []).some(lock => lock.proposal_id === proposal.id);
      const redo = ["rework", "retry"].find(action => controls.includes(action));
      if (redo) button(actions, TEXTS.redo, "redo", function () {
        plan.openRetryDialog(message, proposal, redo).catch(common.showInputError);
      });
      const forced = Boolean(redo) || message.relay_final_hold === true;
      if (controls.includes("accept") || recoverCompletion) button(actions, forced ? TEXTS.forceAccept : TEXTS.accept, "accept", function () {
        invoke("accept", null).catch(function () {});
      });
      if (controls.includes("relay_switch")) button(actions, TEXTS.relaySwitch, "relay_switch", function () {
        plan.openRelaySwitchDialog(message, proposal).catch(common.showInputError);
      });
    }
    if (next) {
      appendStepActions(actions, proposal, boundary, invoke, state, showSteps);
      if (plan.stepUsagePending(message)) {
        lockActionControls(actions, "button, textarea, select, input");
        plan.appendStepUsageNotice(card);
      }
    }
    return actions.children.length ? card : null;
  }

  function questionWaiting(proposal) {
    const question = proposal.task_question || {};
    return question.state === "waiting" && (proposal.plan_lifecycle || {}).state === "question"
      && (["question", "cancelled"].includes(proposal.status)
        || question.kind === "rejected" && !["approved", "running"].includes(proposal.status));
  }

  function questionCurrent(state, report, question) {
    const proposal = ((state || {}).proposals || []).find(p => p.id === question.proposal_id);
    return Boolean(proposal && report && report.process_ended === true && questionWaiting(proposal)
      && proposal.room_id === report.room_id && state.active_room_id === report.room_id
      && proposal.approval_id === question.approval_id && proposal.run_id === question.run_id
      && proposal.task_question.message_id === report.id && question.state === "waiting");
  }

  function planHeading(label, proposal) {
    const title = proposal?.plan_view?.title || proposal?.plan_path || texts.proposals.planFallback;
    return label + " · " + title;
  }

  function actionCard(label, proposal) {
    const card = document.createElement("section");
    const head = text(card, "div", "", "inline-proposal-header decision-heading");
    text(head, "span", planHeading(label, proposal));
    return card;
  }

  function judgmentReport(message, state) {
    return (state.messages || []).find(m => m.id === message.task_report_id
      && m.room_id === message.room_id && !m.deleted_at);
  }

  function judgmentCurrent(message, question) {
    const latest = common.getCurrentState() || {};
    const source = judgmentReport(message, latest);
    return source?.task_question?.state === "waiting" && questionCurrent(latest, source, question);
  }

  function renderJudgmentActionCard(message, state, report, question) {
    const judgment = message.assertion_judgment;
    const userQuestions = question.user_questions || report.user_questions || [];
    if (judgment.accepted === true && !userQuestions.length) return null;
    const proposal = (state.proposals || []).find(p => p.id === question.proposal_id);
    const box = actionCard(TEXTS.judgmentAction, proposal);
    const current = () => judgmentCurrent(message, question);
    const actions = text(box, "div", "", "inline-proposal-actions");
    const status = text(box, "p", "");
    const errorBox = text(box, "div", "", "message-box message-box-error");
    errorBox.setAttribute("role", "alert");
    errorBox.hidden = true;
    const reference = { proposal_id: question.proposal_id, approval_id: question.approval_id, message_id: report.id };
    let pending = false;
    async function invoke(method, payload) {
      if (pending || !current() || !plan.questionInputState(
        (common.getCurrentState().messages || []).find(m => m.id === report.id) || report, common.getCurrentState()).human
        || common.isBackendWaiting()) return;
      pending = true;
      lockActionControls(actions, "button");
      errorBox.hidden = true;
      try {
        const response = await common.invokeBridge(method, payload);
        if (response && response.ok === false) throw new Error(response.error || TEXTS.requestFailed);
        if (response && response.waiting_for_answer) status.textContent = TEXTS.resumeAfterAnswer;
      } catch (error) {
        errorBox.textContent = error.message || String(error);
        errorBox.hidden = false;
      } finally {
        pending = false;
        actions.querySelectorAll("button").forEach(node => { node.disabled = !current() || common.isBackendWaiting(); });
      }
    }
    button(actions, TEXTS.acceptAssertion, "accept-assertion", function () {
      const source = (common.getCurrentState().messages || []).find(m => m.id === report.id);
      if (!((source || {}).task_question || {}).judgment_pending) {
        return invoke("accept_assertion_judgment", { room_id: message.room_id, task_response: reference });
      }
    });
    return box;
  }

  function createReportActionCard(message, state) {
    if (message.room_id !== state.active_room_id || message.deleted_at || plan.relayRunning(message, state)) return null;
    const judgment = message.purpose === "assertion_judge" && message.assertion_judgment;
    const report = judgment ? judgmentReport(message, state) : message;
    const question = report?.task_question;
    if (judgment || question) {
      if (question && questionCurrent(state, report, question) && plan.questionInputState(report, state).human) {
        if (judgment) return renderJudgmentActionCard(message, state, report, question);
        const proposal = (state.proposals || []).find(p => p.id === question.proposal_id);
        const card = actionCard(TEXTS.questionWaiting, proposal);
        const questions = [...new Set([...(question.questions || []), ...(question.user_questions || report.user_questions || [])])];
        if (questions.length) card.appendChild(common.createCardList(questions));
        text(card, "p", plan._taskWait.replyGuide(question.proposal_id));
        if (question.kind !== "rejected") {
          if ((message.plan_result?.controls || []).includes("relay_switch") && proposal) {
            const actions = text(card, "div", "", "inline-proposal-actions task-report-actions");
            button(actions, TEXTS.relaySwitch, "relay_switch", function () {
              plan.openRelaySwitchDialog(message, proposal).catch(common.showInputError);
            });
          }
          return card;
        }
        const resultCard = renderResultActionCard(message, state);
        if (resultCard) Array.from(resultCard.children).slice(1).forEach(node => card.appendChild(node));
        return card;
      }
      if (judgment || question.kind !== "rejected" || question.state === "waiting") return null;
    }
    if (!message.plan_result && !message.step_boundary) return null;
    const relay = plan.taskResultRelay(message, state);
    if (relay && (relay.status === "running" || relay.status === "progress")) return null;
    return renderResultActionCard(message, state);
  }

  plan.createReportActionCard = createReportActionCard;
  plan.resultApproval = resultApproval;
  plan.questionCurrent = questionCurrent;
  plan.judgmentCurrent = judgmentCurrent;
  plan.stepBoundaryProposal = boundaryProposal;
})();
