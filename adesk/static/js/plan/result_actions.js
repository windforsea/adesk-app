(function () {
  "use strict";

  const { common, texts, plan } = window.ADesk;
  plan.STEP_DONE = Object.freeze(["verified", "user_accepted"]);
  const TEXTS = texts.resultCards;
  const text = common.createNode;
  function button(parent, label, action, handler) {
    return common.cardButton(parent, label, "data-result-action", action, action === "accept", handler);
  }
  const PLAN_CHANGED_REASON = TEXTS.planChangedReason;

  function resultApproval(result) {
    return result.approval_id || (result.binding || {}).approval_id;
  }

  function reportInvoker(actions, messageId, approvalId) {
    function disabled(value) {
      ["button", "textarea", "select"].forEach(tag => actions.querySelectorAll(tag).forEach(node => { node.disabled = value; }));
    }
    let pending = false;
    return function invoke(action, values) {
      if (pending || common.isBackendWaiting()) return Promise.resolve();
      pending = true;
      disabled(true);
      return common.invokeBridge("review_task_report", messageId, approvalId, action, values)
        .catch(error => { pending = false; disabled(false); common.showInputError(error); throw error; });
    };
  }

  function appendStepActions(actions, proposal, boundary, invoke, state) {
    actions.classList.add("step-executor-actions", "plan-executor-options");
    const pick = boundary.pick || { first: boundary.recommended, second: boundary.previous, chosen: "first" };
    const room = common.findRoom(state, proposal.room_id);
    plan._planExecutorActions(actions, Object.assign({}, proposal, { executor_pick: pick }), choice => invoke("next_step", {
      token: boundary.token, choice: choice }).catch(function () {}), { manual: !common.roomToggle("executor_auto", room) });
  }

  function boundaryProposal(message, state) {
    const boundary = message.step_boundary;
    if (!boundary || boundary.state !== "waiting" || boundary.blocked_reason === PLAN_CHANGED_REASON) return null;
    const proposal = (state.proposals || []).find(p => p.step_boundary && p.step_boundary.token === boundary.token);
    if (!proposal || proposal.room_id !== message.room_id || proposal.room_id !== state.active_room_id
        || proposal.run_id !== boundary.run_id || (boundary.approval_id || proposal.approval_id) !== proposal.approval_id
        || proposal.status !== "completed" || ["completed", "discarded"].includes((proposal.plan_lifecycle || {}).state)) return null;
    return proposal;
  }

  function renderResultActionCard(message, state) {
    const result = message.plan_result;
    const boundary = message.step_boundary;
    const proposal = result ? (state.proposals || []).find(p => p.id === result.proposal_id)
      : boundaryProposal(message, state);
    if (!proposal || (result && (proposal.room_id !== message.room_id || proposal.run_id !== message.run_id
        || proposal.approval_id !== resultApproval(result) || ["running", "approved"].includes(proposal.status)
        || ["completed", "discarded"].includes(proposal.plan_lifecycle?.state)
        || boundary?.blocked_reason === PLAN_CHANGED_REASON))) return null;
    const next = !result || (boundary?.state === "waiting" && proposal.status === "completed"
      && proposal.step_boundary?.token === boundary.token);
    const target = next && proposal.plan_view?.steps?.find(step => step.key === boundary.target_step);
    const heading = next ? TEXTS.nextStep(boundary.target_number || target?.number || "")
      + (boundary.target_title || target?.title || TEXTS.chooseExecutor) : TEXTS.resultAction;
    const card = actionCard(heading, proposal);
    if (next && (boundary.target_work || target?.work)) {
      text(card, "p", boundary.target_work || target.work, "step-executor-work");
    }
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
    if (next) appendStepActions(actions, proposal, boundary, invoke, state);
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

  function actionCard(label, proposal) {
    const card = document.createElement("section");
    const title = proposal?.plan_view?.title || proposal?.plan_path || texts.proposals.planFallback;
    const head = text(card, "div", "", "inline-proposal-header decision-heading");
    text(head, "span", label + " · " + title);
    return card;
  }

  function judgmentReport(message, state) {
    return (state.messages || []).find(m => m.id === message.task_report_id
      && m.room_id === message.room_id && !m.deleted_at);
  }

  function renderJudgmentActionCard(message, state, report, question) {
    const judgment = message.assertion_judgment;
    const userQuestions = question.user_questions || report.user_questions || [];
    if (judgment.accepted === true && !userQuestions.length) return null;
    const proposal = (state.proposals || []).find(p => p.id === question.proposal_id);
    const box = actionCard(TEXTS.judgmentAction, proposal);
    function current() {
      const latest = common.getCurrentState() || {};
      const source = judgmentReport(message, latest);
      return source?.task_question?.state === "waiting" && questionCurrent(latest, source, question);
    }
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
      actions.querySelectorAll("button").forEach(node => { node.disabled = true; });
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
  plan.stepBoundaryProposal = boundaryProposal;
})();
