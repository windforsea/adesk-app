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
    if (usesResultWarnings(message) || !evidence.git_warnings?.length) {
      const gitWarnings = evidence.git_warnings?.length ? evidence.git_warnings : message.git_warnings || [];
      const preexistingPaths = evidence.preexisting_changes?.map(item => item.path).join(", ");
      const duplicate = texts.taskReport.preexistingChanges + ": " + preexistingPaths;
      gitWarnings.filter(item => item !== duplicate).forEach(item => line(warnings, TEXTS.gitWarning + item));
    }
    appendRelayErrorLine(errors, message);
    if (message.board_warning && plan.isTaskCompletionReport(message)) line(warnings, message.board_warning, "task-report-board-warning");
    const proposalProgress = proposal?.plan_progress || {};
    const incomplete = (proposalProgress.wave_steps || [proposalProgress.target_step]).filter(key => {
      const step = (proposalProgress.steps || {})[key];
      return step && !plan.STEP_DONE.includes(step.state);
    });
    if (proposal && proposal.run_id === message.run_id && proposal.approval_id === plan.resultApproval(result)
        && !["running", "approved"].includes(proposal.status)
        && !plan.lifecycleClosed(proposal)
        && (message.step_boundary || {}).blocked_reason !== PLAN_CHANGED_REASON
        && result.review !== "accepted" && incomplete.length) {
      const views = (proposal.plan_view || {}).steps || [];
      const numbers = incomplete.map(key => views.find(s => s.key === key)?.number || key);
      const notes = new Set(incomplete.map(key => proposalProgress.steps[key].note).filter(Boolean));
      line(warnings, TEXTS.stepIncomplete(numbers)
        + (Array.from(notes).join(" · ") || TEXTS.stepReportHint)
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
    if (plan.relayRunning(report, state)) return { human: false, phase: "relay" };
    const human = question.state === "waiting";
    return { human, phase: human ? "human" : "resuming" };
  };

  function renderQuestionProgress(box, inputState, kind, card) {
    if (inputState.phase === "relay" && card.querySelector(".task-question-progress")) return;
    const status = text(box, "p", "", "task-question-progress");
    status.setAttribute("role", "status");
    status.textContent = inputState.phase !== "relay" ? TEXTS.autoResuming
      : kind === "rejected" ? TEXTS.relayCheckingRejection : TEXTS.relayOrganizing;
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
    (question.questions || []).concat(question.user_questions || message.user_questions || []).forEach(value => text(box, "p", value));
    const files = (message.evidence || {}).changed_files || [];
    if (files.length) text(box, "p", TEXTS.changedFiles + files.join(", "));
    if (!current()) return;
    if (!inputState.human) renderQuestionProgress(box, inputState, question.kind, card);
  }

  function createResultDialog(label, extraClass = "") {
    const existing = document.querySelector(".retry-confirmation");
    if (existing) existing.remove();
    const overlay = text(document.body, "div", "", "plan-detail-overlay retry-confirmation");
    overlay.setAttribute("tabindex", "-1");
    overlay.focus();
    const panel = text(overlay, "section", "", "plan-detail-panel");
    panel.setAttribute("role", "dialog");
    if (extraClass) overlay.classList.add(extraClass);
    panel.setAttribute("aria-label", label);
    const closeBtn = document.createElement("button");
    closeBtn.type = "button";
    closeBtn.className = "btn btn-secondary btn-xs retry-dialog-close card-action-secondary";
    closeBtn.setAttribute("aria-label", RETRY.close);
    closeBtn.textContent = "✕";
    const close = () => overlay.remove();
    closeBtn.addEventListener("click", close);
    panel.appendChild(closeBtn);
    let pressedOutside = false;
    overlay.addEventListener("pointerdown", event => { pressedOutside = event.target === overlay; });
    overlay.addEventListener("click", event => { if (pressedOutside && event.target === overlay) close(); });
    overlay.addEventListener("keydown", event => { if (event.key === "Escape") close(); });
    return { panel, close };
  }

  function createDialogErrorBanner(parent) {
    const banner = text(parent, "div", "", "retry-dialog-error message-box message-box-error");
    banner.setAttribute("role", "alert");
    banner.style.display = "none";
    return banner;
  }

  function showDialogError(banner, error) {
    banner.textContent = (error && error.message) ? error.message : String(error);
    banner.style.display = "block";
    common.showInputError(error);
  }

  async function startDialogRequest(dialog, request) {
    if (dialog.pending) return;
    dialog.pending = true;
    dialog.update();
    dialog.errorBanner.style.display = "none";
    dialog.errorBanner.textContent = "";
    try {
      const response = await request();
      dialog.close();
      return response;
    } catch (error) {
      dialog.pending = false;
      dialog.update();
      showDialogError(dialog.errorBanner, error);
    }
  }

  plan.setPanelShown = function (panel, shown, display, { animate = true, onOpen } = {}) {
    if (!animate) {
      common.cancelSizeSlide(panel, "height");
      panel.style.display = shown ? display : "none";
    } else if (shown) {
      panel.style.display = display;
      common.slideSize(panel, "height", 0, null, { fold: "open", onComplete: onOpen });
    } else {
      common.slideSize(panel, "height", null, 0, {
        fold: "close",
        onComplete: function () { panel.style.display = "none"; }
      });
    }
  };

  async function openRetryDialog(message, proposal, action) {
    const scope = common.roomScopeKey();
    const composer = (draftBridge.readDraftText ? draftBridge.readDraftText() : "") || "";
    const preview = await common.invokeBridge("review_task_report", message.id, proposal.approval_id, "preview_retry", { mode: action });
    if (common.roomScopeKey() !== scope) return;
    const { panel, close } = createResultDialog(RETRY.label);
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
    const input = document.createElement("textarea");
    input.setAttribute("aria-label", RETRY.instructionLabel);
    input.className = "result-change-input retry-instruction-input";
    input.placeholder = RETRY.instructionPlaceholder;
    input.value = composer;
    panel.appendChild(input);
    const errorBanner = createDialogErrorBanner(panel);
    const actions = text(panel, "div", "", "retry-executor-actions");
    const controls = [];
    const dialog = { pending: false, errorBanner, close, update: updateButtons };
    function updateButtons() {
      controls.forEach(function (item) {
        item.node.disabled = dialog.pending || item.unavailable || common.isBackendWaiting();
      });
      [selects.company, selects.model, selects.effort].forEach(node => { node.disabled = dialog.pending; });
    }
    function run(selectedChoice) {
      return startDialogRequest(dialog, async () => {
        const response = await common.invokeBridge("review_task_report", message.id, proposal.approval_id, action,
          { token: preview.token, choice: selectedChoice, step: preview.step, instruction: input.value });
        if (composer && common.roomScopeKey() === scope && draftBridge.readDraftText() === composer) draftBridge.replaceDraftText("");
        return response;
      });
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
    let customOpen = false;
    const custom = button(actions, PICK.custom, "retry-custom", function () {
      if (custom.disabled) return;
      customOpen = !customOpen;
      plan.setPanelShown(customBox, customOpen, "flex");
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
    button(panel, PICK.cancel, "cancel-retry", close);
  }

  async function openRelaySwitchDialog(message, proposal) {
    const preview = await common.invokeBridge("review_task_report", message.id, proposal.approval_id, "preview_relay_switch", {});
    const { panel, close } = createResultDialog(TEXTS.relaySwitchTitle, "relay-switch-dialog");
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
      models.forEach(m => common.appendOption(modelSel, m.id, common.modelOptionLabel(m)));
      modelSel.value = models.length ? models[0].id : "";
      fillEfforts();
    }
    candidates.forEach(c => common.appendOption(agentSel, c.agent_id, c.name || c.agent_id));
    agentSel.value = candidates.length ? candidates[0].agent_id : "";
    agentSel.addEventListener("change", fillModels);
    modelSel.addEventListener("change", fillEfforts);
    fillModels();
    if (!candidates.length) text(panel, "p", TEXTS.relaySwitchEmpty, "retry-executor-reason");
    const errorBanner = createDialogErrorBanner(panel);
    const actions = text(panel, "div", "", "retry-executor-actions");
    let confirmBtn = null;
    const dialog = { pending: false, errorBanner, close, update: updateControls };
    function updateControls() {
      const disabled = dialog.pending || !candidates.length || !agentSel.value || !modelSel.value || !effortSel.value || common.isBackendWaiting();
      if (confirmBtn) confirmBtn.disabled = disabled;
      [agentSel, modelSel, effortSel].forEach(node => { node.disabled = dialog.pending || !candidates.length; });
    }
    confirmBtn = button(actions, TEXTS.relaySwitchConfirm, "confirm-relay-switch", function () {
      if (confirmBtn.disabled) return;
      return startDialogRequest(dialog, () => common.invokeBridge("review_task_report", message.id, proposal.approval_id,
        "relay_switch", { agent_id: agentSel.value, model: modelSel.value, effort: effortSel.value }));
    });
    updateControls();
    if (!confirmBtn.disabled) confirmBtn.focus();
    button(panel, PICK.cancel, "cancel-relay-switch", close);
  }

  plan.renderTaskResult = renderTaskResult;
  plan.usesResultWarnings = usesResultWarnings;
  plan.openRetryDialog = openRetryDialog;
  plan.openRelaySwitchDialog = openRelaySwitchDialog;
})();
