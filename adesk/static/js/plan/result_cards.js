(function () {
  "use strict";

  const { common, texts, plan } = window.ADesk;
  const TEXTS = texts.resultCards, RETRY = texts.retryDialog;
  const PICK = texts.executorPick;
  const text = common.createNode;
  let draftBridge = {};
  plan.configureRetryDraft = function (bridge) { draftBridge = bridge || {}; };
  function button(parent, label, action, handler) {
    return common.cardButton(parent, label, "data-result-action", action, action === "accept", handler);
  }
  const PLAN_CHANGED_REASON = TEXTS.planChangedReason;

  function usesResultWarnings(message) {
    return message.task_question ? message.task_question.kind === "rejected"
      : plan.isTaskCompletionReport(message);
  }

  function formatRelayResetTime(reset) {
    if (reset == null || reset === "") return "";
    const date = typeof reset === "number" ? new Date(reset < 1e12 ? reset * 1000 : reset) : new Date(reset);
    if (Number.isNaN(date.getTime())) return "";
    return String(date.getHours()).padStart(2, "0") + ":" + String(date.getMinutes()).padStart(2, "0");
  }

  function appendRelayErrorLine(errors, message) {
    if (!message.relay_error) return;
    if (message.relay_error_kind === "relay_exhausted") {
      const exhaustion = message.relay_exhaustion || {};
      const resetTime = formatRelayResetTime(exhaustion.resets_at) || formatRelayResetTime(exhaustion.five_hour_resets_at);
      const suffix = resetTime ? TEXTS.relayResetAt(resetTime)
        : (exhaustion.kind === "api_credit" ? "" : TEXTS.relayResetUnknown);
      errors.push(text(null, "span", message.relay_error + suffix, "task-exhaustion-status"));
      return;
    }
    const detail = message.relay_error_kind ? message.relay_error
      : message.relay_error.replace(/^(?:중계 실패:\s*)+/, "");
    errors.push(text(null, "span", TEXTS.relayFailed + detail, "task-report-relay-error"));
  }

  function renderTaskResult(card, message) {
    if (message.purpose === "assertion_judge" && message.assertion_judgment) {
      renderAssertionJudgment(card, message);
      return;
    }
    if (message.task_question) {
      renderTaskQuestion(card, message);
      if (message.task_question.kind !== "rejected") {
        if (message.relay_error_kind === "relay_exhausted") {
          const errors = [];
          appendRelayErrorLine(errors, message);
          if (errors.length) {
            const box = text(card, "div", "", "task-report-warnings");
            box.appendChild(common.createNoticeBox("error", "", errors));
          }
        }
        return;
      }
    }
    const result = message.plan_result;
    if (!card.querySelector(".task-commit-report")) {
      const commitReport = plan.createCommitReport(message);
      if (commitReport) card.appendChild(commitReport);
    }
    const evidence = message.evidence || {};
    const errors = [], warnings = [];
    function line(rows, value, className) {
      rows.push(text(null, "span", value, className));
    }
    const proposal = result && (common.getCurrentState().proposals || []).find(p => p.id === result.proposal_id);
    if (message.exhaustion) {
      line(errors, message.exhaustion.text, "task-exhaustion-status");
      if (message.exhaustion.details) line(errors, message.exhaustion.details);
    } else if (usesResultWarnings(message)
        && (common.isStoppedStatus(message.status) || message.status === "error") && !message.execution_error) {
      line(errors, TEXTS.stoppedStatus + message.status, "task-exhaustion-status");
    }
    if (message.exhaustion || usesResultWarnings(message)) {
      if (message.execution_error) line(errors, message.execution_error);
      (message.processing_errors || []).forEach(error => line(errors, error));
    }
    const checks = usesResultWarnings(message) ? evidence.checks || [] : [];
    checks.filter(check => check.passed !== true && !check.preexisting).forEach(check =>
      line(errors, check.name + " · " + (check.passed === false ? TEXTS.checkStates.failed : TEXTS.checkStates.notRun) + " · " + (check.detail || "")));
    const preexisting = usesResultWarnings(message)
      ? [...(evidence.preexisting_checks || []), ...checks.filter(check => check.preexisting && check.passed !== true)] : [];
    const seen = new Set();
    preexisting.forEach(check => {
      const key = check.name + "\n" + (check.detail || "");
      if (seen.has(key)) return;
      seen.add(key);
      line(warnings, TEXTS.preexistingWarning + check.name + " · " + (check.detail || ""), "task-preexisting-warning");
    });
    if ((evidence.completion_judgment_skipped || {}).reason === "assertion_judge_disabled") {
      if ((evidence.assertion_changes || []).length || evidence.assertion_changes_truncated) {
        const warning = card.querySelector(".message-assertion-warning");
        if (warning) warning.classList.add("task-test-change-warning");
      }
    }
    if (usesResultWarnings(message) || !evidence.git_warnings?.length) {
      const gitWarnings = evidence.git_warnings?.length ? evidence.git_warnings : message.git_warnings || [];
      const preexistingPaths = evidence.preexisting_changes?.map(item => item.path).join(", ");
      const duplicate = texts.taskReport.preexistingChanges + ": " + preexistingPaths;
      gitWarnings.filter(item => item !== duplicate).forEach(item => line(warnings, TEXTS.gitWarning + item));
    }
    appendRelayErrorLine(errors, message);
    if (message.board_warning && plan.isTaskCompletionReport(message)) line(warnings, message.board_warning, "task-report-board-warning");
    const proposalProgress = proposal?.plan_progress || {};
    const targetStep = (proposalProgress.steps || {})[proposalProgress.target_step];
    if (proposal && proposal.run_id === message.run_id && proposal.approval_id === plan.resultApproval(result)
        && !["running", "approved"].includes(proposal.status)
        && !["completed", "discarded"].includes((proposal.plan_lifecycle || {}).state)
        && (message.step_boundary || {}).blocked_reason !== PLAN_CHANGED_REASON
        && result.review !== "accepted" && targetStep && !plan.STEP_DONE.includes(targetStep.state)) {
      const view = ((proposal.plan_view || {}).steps || []).find(s => s.key === proposalProgress.target_step) || {};
      line(warnings, TEXTS.stepIncomplete(view.number || proposalProgress.target_step)
        + (targetStep.note || TEXTS.stepReportHint)
        + (proposalProgress.report_error ? TEXTS.progressReportError + proposalProgress.report_error : ""), "task-step-warning");
    }
    if (!errors.length && !warnings.length) return;
    const box = text(card, "div", "", "task-report-warnings");
    if (errors.length) box.appendChild(common.createNoticeBox("error", "", errors));
    if (warnings.length) box.appendChild(common.createNoticeBox("warning", "", warnings));
  }

  plan.questionInputState = function (report, state) {
    state = state || {};
    const question = report.task_question || {};
    const requests = state.requests || [];
    const judging = requests.find(r => r.kind === "assertion_judge" && r.status === common.requestStatus.RUNNING
      && r.task_report_id === report.id);
    if (question.judgment_pending || judging) return { human: false, phase: "judging", request: judging };
    if (plan.relayRunning(report, state)) return { human: false, phase: "relay" };
    const judgment = question.assertion_judgment || report.assertion_judgment;
    const userQuestions = question.user_questions || report.user_questions || [];
    const human = question.state === "waiting" && (userQuestions.length > 0 || ["stopped", "rejected"].includes(question.kind)
      || (judgment && (judgment.accepted == null || judgment.error || judgment.resume_error
        || judgment.accepted === false && question.auto_resume_count >= question.auto_resume_limit))
      || report.relay_error
      || (!judgment && (question.judgment_skipped || !(report.assertion_requests || []).length)
        && (question.questions || []).length > 0));
    return { human: Boolean(human), phase: human ? "human" : "resuming" };
  };

  function renderQuestionProgress(box, inputState, kind, card) {
    if (inputState.phase === "relay" && card.querySelector(".task-question-progress")) return;
    const status = text(box, "p", "", "task-question-progress");
    status.setAttribute("role", "status");
    if (inputState.phase === "judging") {
      const request = inputState.request || {};
      const started = Date.parse(request.created_at);
      function update() {
        const seconds = Math.max(0, Math.floor((Date.now() - started) / 1000));
        status.textContent = TEXTS.judging + (request.model || TEXTS.choosingJudge)
          + (Number.isFinite(seconds) ? TEXTS.elapsed(Math.floor(seconds / 60), seconds % 60) : "")
          + TEXTS.judgingDetail;
        if (Number.isFinite(started) && status.isConnected) setTimeout(update, 1000);
      }
      update();
      if (Number.isFinite(started) && !status.isConnected) {
        setTimeout(function () { if (status.isConnected) update(); }, 1000);
      }
    } else {
      status.textContent = inputState.phase !== "relay" ? TEXTS.autoResuming
        : kind === "rejected" ? TEXTS.relayCheckingRejection : TEXTS.relayOrganizing;
    }
  }

  function renderAssertionJudgment(card, message) {
    const state = common.getCurrentState() || {};
    const report = (state.messages || []).find(m => m.id === message.task_report_id && !m.deleted_at);
    const question = (report || {}).task_question || {};
    const judgment = message.assertion_judgment;
    const box = text(card, "section", "", "assertion-judgment-card");
    text(box, "strong", TEXTS.judgmentTitle + (judgment.accepted === true ? TEXTS.judgmentResults.accepted
      : judgment.accepted === false ? TEXTS.judgmentResults.rejected : TEXTS.judgmentResults.failed));
    text(box, "p", TEXTS.judgmentReason);
    const reason = text(box, "div", "", "md-body assertion-judgment-reason");
    common.renderMarkdownInto(reason, message.text || "");
    text(box, "p", TEXTS.requestedTests);
    ((report || {}).assertion_requests || []).forEach(item => text(box, "p", item.test + " · " + item.reason));
    const userQuestions = question.user_questions || (report || {}).user_questions || [];
    if (userQuestions.length) {
      text(box, "p", TEXTS.userQuestions);
      userQuestions.forEach(value => text(box, "p", value));
    }
    function current() {
      const latest = common.getCurrentState() || {};
      const source = (latest.messages || []).find(m => m.id === message.task_report_id && !m.deleted_at);
      return Boolean(source) && source.room_id === message.room_id
        && (source.task_question || {}).state === "waiting" && plan.questionCurrent(latest, source, question);
    }
    if (!current()) return;
    const inputState = plan.questionInputState(report, state);
    if (!inputState.human) renderQuestionProgress(box, inputState, null, card);
  }

  function renderTaskQuestion(card, message) {
    const question = message.task_question;
    function current() {
      return plan.questionCurrent(common.getCurrentState(), message, question);
    }
    const box = text(card, "section", "", "task-question-card");
    const inputState = plan.questionInputState(message, common.getCurrentState());
    const rejected = question.kind === "rejected";
    const owner = ((common.getCurrentState() || {}).proposals || []).find(p => p.id === question.proposal_id) || {};
    const progress = owner.plan_progress || {};
    const stepState = ((progress.steps || {})[question.target_step || progress.target_step] || {}).state;
    const rejectedLabel = (message.evidence || {}).commit_error
      && plan.STEP_DONE.includes(stepState) ? TEXTS.commitFailedDone : TEXTS.incompleteResult;
    text(box, "strong", question.state === "answered" ? TEXTS.answered
      : current() ? (!inputState.human ? TEXTS.autoProcessing : rejected ? rejectedLabel + TEXTS.relayCheck
        : question.kind === "stopped" ? TEXTS.stoppedWaiting : TEXTS.questionWaiting)
      : rejected ? rejectedLabel : TEXTS.previousQuestion);
    if (rejected && (question.questions || []).length) text(box, "p", TEXTS.rejectionReason);
    const judged = (message.assertion_requests || []).length > 0 && !question.judgment_skipped;
    (question.questions || []).concat(judged ? [] : question.user_questions || []).forEach(value => text(box, "p", value));
    if (question.judgment_skipped) {
      (message.assertion_requests || []).forEach(item => text(box, "p", item.test + " · " + item.reason));
    }
    const files = (message.evidence || {}).changed_files || [];
    if (files.length) text(box, "p", TEXTS.changedFiles + files.join(", "));
    if (!current()) return;
    if (!inputState.human) renderQuestionProgress(box, inputState, question.kind, card);
  }

  async function openRetryDialog(message, proposal, action) {
    const preview = await common.invokeBridge("review_task_report", message.id, proposal.approval_id, "preview_retry", { mode: action });
    const existing = document.querySelector(".retry-confirmation");
    if (existing) existing.remove();
    const overlay = text(document.body, "div", "", "plan-detail-overlay retry-confirmation");
    overlay.setAttribute("tabindex", "-1");
    overlay.focus();
    const panel = text(overlay, "section", "", "plan-detail-panel");
    panel.setAttribute("role", "dialog");
    panel.setAttribute("aria-label", RETRY.label);
    const closeBtn = document.createElement("button");
    closeBtn.type = "button";
    closeBtn.className = "btn btn-secondary btn-xs retry-dialog-close card-action-secondary";
    closeBtn.setAttribute("aria-label", RETRY.close);
    closeBtn.textContent = "✕";
    closeBtn.addEventListener("click", () => overlay.remove());
    panel.appendChild(closeBtn);
    text(panel, "p", preview.title + " · " + preview.changes_text);
    const checks = preview.checks || {};
    const candidateEntries = [["recommended", PICK.first, preview.recommended || preview.first]];
    if (preview.escalated) candidateEntries.unshift(["escalated", preview.escalation === "resume"
      ? RETRY.escalateResume : preview.escalation === "new"
        ? RETRY.escalateNew : RETRY.escalateLevel(preview.escalation), preview.escalated]);
    if (preview.second || preview.second_recommended) {
      candidateEntries.push(["second", PICK.second, preview.second || preview.second_recommended]);
    }
    candidateEntries.push(["previous", RETRY.previousSession, preview.previous]);
    const customBox = text(panel, "div", "", "retry-custom-executor executor-custom");
    customBox.style.display = "none";
    const selects = common.createExecutorSelects(customBox, Array.isArray(preview.custom_candidates)
      ? preview.custom_candidates.map(c => c.name) : [], plan._getUsageSnapshot);
    (preview.existing_changes || []).forEach(item => text(panel, "p", item.path));
    text(panel, "p", RETRY.instructionHint);
    const composer = (draftBridge.readDraftText ? draftBridge.readDraftText() : "") || "";
    const input = document.createElement("textarea");
    input.setAttribute("aria-label", RETRY.instructionLabel);
    input.className = "result-change-input retry-instruction-input";
    input.placeholder = RETRY.instructionPlaceholder;
    input.value = composer;
    panel.appendChild(input);
    const errorBanner = text(panel, "div", "", "retry-dialog-error message-box message-box-error");
    errorBanner.setAttribute("role", "alert");
    errorBanner.style.display = "none";
    const actions = text(panel, "div", "", "retry-executor-actions");
    const controls = [];
    let pending = false;
    function updateButtons() {
      controls.forEach(function (item) {
        item.node.disabled = pending || item.unavailable || common.isBackendWaiting();
      });
      [selects.company, selects.model, selects.effort].forEach(node => { node.disabled = pending; });
    }
    async function run(selectedChoice) {
      if (pending) return;
      pending = true;
      updateButtons();
      errorBanner.style.display = "none";
      errorBanner.textContent = "";
      try {
        const response = await common.invokeBridge("review_task_report", message.id, proposal.approval_id, action,
          { token: preview.token, choice: selectedChoice, step: preview.step, instruction: input.value });
        if (composer && draftBridge.readDraftText && draftBridge.readDraftText() === composer) draftBridge.replaceDraftText("");
        overlay.remove();
        return response;
      } catch (error) {
        pending = false;
        updateButtons();
        errorBanner.textContent = (error && error.message) ? error.message : String(error);
        errorBanner.style.display = "block";
        common.showInputError(error);
      }
    }
    candidateEntries.forEach(function ([choice, rank, actual]) {
      const check = checks[choice] || {};
      const unavailable = !actual || check.usable === false || check.allowed === false;
      let label = rank;
      if (choice !== "previous" && actual) {
        const model = common.shortModelName(actual.model) || actual.model;
        label += " " + model + " " + actual.effort;
        if (choice === "escalated" && preview.escalation === "resume")
          label = rank + " (" + model + " " + preview.previous.effort + " → " + model + " " + actual.effort + ")";
      }
      const item = text(actions, "div", "", "retry-executor-option");
      const control = button(item, label, "retry-" + choice, () => {
        if (!control.disabled) return run(choice);
      });
      control.setAttribute("data-executor", choice);
      if (choice === preview.default_choice) control.setAttribute("data-default", "true");
      if (check.reason) control.setAttribute("data-tooltip", check.reason);
      if (unavailable && check.reason) text(item, "span", check.reason, "retry-executor-reason");
      controls.push({ node: control, choice, unavailable });
    });
    const customCheck = checks.custom || {};
    const custom = button(actions, PICK.custom, "retry-custom", function () {
      if (!custom.disabled) customBox.style.display = customBox.style.display === "none" ? "flex" : "none";
    });
    custom.setAttribute("data-executor", "custom");
    if (customCheck.reason) custom.setAttribute("data-tooltip", customCheck.reason);
    const customUnavailable = customCheck.usable === false || customCheck.allowed === false;
    if (customUnavailable && customCheck.reason) text(actions, "span", customCheck.reason, "retry-executor-reason");
    controls.push({ node: custom, choice: "custom", unavailable: customUnavailable });
    panel.appendChild(customBox);
    const customRun = button(customBox, RETRY.customRun, "retry-custom-run", function () {
      if (customRun.disabled) return;
      return run(selects.selection());
    });
    controls.push({ node: customRun, choice: "custom", unavailable: customUnavailable });
    updateButtons();
    const defaultControl = controls.find(c => c.choice === preview.default_choice && !c.node.disabled);
    if (defaultControl) defaultControl.node.focus();
    button(panel, PICK.cancel, "cancel-retry", () => overlay.remove());
    overlay.addEventListener("click", function (e) { if (e.target === overlay) overlay.remove(); });
    overlay.addEventListener("keydown", event => { if (event.key === "Escape") overlay.remove(); });
  }

  async function openRelaySwitchDialog(message, proposal) {
    const preview = await common.invokeBridge("review_task_report", message.id, proposal.approval_id, "preview_relay_switch", {});
    const existing = document.querySelector(".retry-confirmation");
    if (existing) existing.remove();
    const overlay = text(document.body, "div", "", "plan-detail-overlay retry-confirmation relay-switch-dialog");
    overlay.setAttribute("tabindex", "-1");
    overlay.focus();
    const panel = text(overlay, "section", "", "plan-detail-panel");
    panel.setAttribute("role", "dialog");
    panel.setAttribute("aria-label", TEXTS.relaySwitchTitle);
    const closeBtn = document.createElement("button");
    closeBtn.type = "button";
    closeBtn.className = "btn btn-secondary btn-xs retry-dialog-close card-action-secondary";
    closeBtn.setAttribute("aria-label", RETRY.close);
    closeBtn.textContent = "✕";
    closeBtn.addEventListener("click", () => overlay.remove());
    panel.appendChild(closeBtn);
    text(panel, "p", TEXTS.relaySwitchTitle);
    text(panel, "p", TEXTS.relaySwitchHint);
    const candidates = Array.isArray(preview?.candidates) ? preview.candidates : [];
    const selectBox = text(panel, "div", "", "retry-custom-executor executor-custom");
    selectBox.style.display = "flex";
    function makeSelect(kind, label) {
      const node = common.createNode(selectBox, "select", null, "form-select executor-" + kind);
      node.setAttribute("aria-label", label);
      return node;
    }
    const agentSel = makeSelect("company", PICK.company);
    const modelSel = makeSelect("model", PICK.model);
    const effortSel = makeSelect("effort", PICK.effort);
    function fillEfforts() {
      effortSel.replaceChildren();
      const agent = candidates.find(c => c.agent_id === agentSel.value);
      const model = (agent?.models || []).find(m => m.id === modelSel.value);
      const efforts = model?.efforts || [];
      efforts.forEach(e => common.appendOption(effortSel, e, e));
      const chosen = efforts.includes("medium") ? "medium" : (efforts[0] || "");
      effortSel.value = chosen;
    }
    function fillModels() {
      modelSel.replaceChildren();
      const agent = candidates.find(c => c.agent_id === agentSel.value);
      const models = agent?.models || [];
      models.forEach(m => common.appendOption(modelSel, m.id, m.label || m.id));
      modelSel.value = models.length ? models[0].id : "";
      fillEfforts();
    }
    candidates.forEach(c => common.appendOption(agentSel, c.agent_id, c.name || c.agent_id));
    agentSel.value = candidates.length ? candidates[0].agent_id : "";
    agentSel.addEventListener("change", fillModels);
    modelSel.addEventListener("change", fillEfforts);
    fillModels();
    if (!candidates.length) text(panel, "p", TEXTS.relaySwitchEmpty, "retry-executor-reason");
    const errorBanner = text(panel, "div", "", "retry-dialog-error message-box message-box-error");
    errorBanner.setAttribute("role", "alert");
    errorBanner.style.display = "none";
    const actions = text(panel, "div", "", "retry-executor-actions");
    let pending = false;
    let confirmBtn = null;
    function updateControls() {
      const disabled = pending || !candidates.length || !agentSel.value || !modelSel.value || !effortSel.value || common.isBackendWaiting();
      if (confirmBtn) confirmBtn.disabled = disabled;
      [agentSel, modelSel, effortSel].forEach(node => { node.disabled = pending || !candidates.length; });
    }
    confirmBtn = button(actions, TEXTS.relaySwitchConfirm, "confirm-relay-switch", async function () {
      if (pending || confirmBtn.disabled) return;
      pending = true;
      updateControls();
      errorBanner.style.display = "none";
      errorBanner.textContent = "";
      try {
        const response = await common.invokeBridge("review_task_report", message.id, proposal.approval_id, "relay_switch",
          { agent_id: agentSel.value, model: modelSel.value, effort: effortSel.value });
        overlay.remove();
        return response;
      } catch (error) {
        pending = false;
        updateControls();
        errorBanner.textContent = (error && error.message) ? error.message : String(error);
        errorBanner.style.display = "block";
        common.showInputError(error);
      }
    });
    updateControls();
    if (!confirmBtn.disabled) confirmBtn.focus();
    button(panel, PICK.cancel, "cancel-relay-switch", () => overlay.remove());
    overlay.addEventListener("click", function (e) { if (e.target === overlay) overlay.remove(); });
    overlay.addEventListener("keydown", event => { if (event.key === "Escape") overlay.remove(); });
  }

  plan.renderTaskResult = renderTaskResult;
  plan.usesResultWarnings = usesResultWarnings;
  plan.openRetryDialog = openRetryDialog;
  plan.openRelaySwitchDialog = openRelaySwitchDialog;
})();
