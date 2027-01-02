(function () {
  "use strict";

  const { common, texts, plan } = window.ADesk;
  const TEXTS = texts.planCards;

  function button(parent, label, action, handler) {
    return common.cardButton(parent, label, "data-action", action, action === "plan-run", handler);
  }
  function appendCodeText(parent, text) {
    String(text).split(/`([^`\n]+)`/).forEach(function (part, index) {
      if (index % 2) common.createNode(parent, "code", part, "md-code");
      else if (part) common.createNode(parent, "span", part);
    });
  }
  function showPlanDetail(prop) {
    const scope = common.roomKey();
    return common.invokeBridge("get_plan_source", prop.id).then(function (result) {
      if (scope !== common.roomKey()) return;
      return plan.planWorkspace.openSource(result.source);
    }).catch(common.showInputError);
  }
  function discardPlan(id, version, control) {
    if (control.disabled) return;
    control.disabled = true;
    return common.invokeBridge("manage_plan", id, version, "preview_discard").then(async function (preview) {
      if (!preview.ended) throw new Error(TEXTS.discardNotEnded);
      const changes = preview.uncommitted_changes || [];
      let files = "";
      let warning = "";
      if (preview.uncommitted_error) warning = TEXTS.uncommittedError + preview.uncommitted_error;
      else if (changes.length) {
        files = TEXTS.uncommittedFiles(changes.length)
          + changes.slice(0, 10).map(change => change.path).join("\n");
        if (changes.length > 10) files += TEXTS.moreFiles(changes.length - 10);
      }
      const fileLine = TEXTS.filePrefix + (preview.file || TEXTS.fileMissing);
      if (!(await common.confirmDialog(TEXTS.closeConfirm
        + TEXTS.planPrefix + preview.title + "\n" + fileLine
        + files + TEXTS.issuesPrefix + (preview.issues.join(" · ") || TEXTS.none) + warning))) { control.disabled = false; return; }
      return common.invokeBridge("manage_plan", id, version, "discard");
    }).catch(error => { control.disabled = false; common.showInputError(error); });
  }
  const approvalInputs = new Map();
  function executorInput(prop, auto) {
    const saved = prop.queue?.approval_input || {};
    const local = { auto };
    if (saved.wave_enabled === false) local.waveEnabled = false;
    if (!prop.queue?.approval_input) return local;
    const pick = prop.executor_pick || {};
    const valid = (choice, ranks) => choice && (typeof choice === "object" || ranks[choice]);
    if (auto) {
      if (pick.first) local.executor = "first";
    } else {
      if (saved.executor === "direct" || valid(saved.executor, pick)) local.executor = saved.executor;
      if (saved.wave_enabled === true) local.waveEnabled = true;
    }
    const candidates = prop.wave_candidates || [];
    if (!auto && saved.wave_step_keys) {
      const keys = candidates.map(step => step.key).filter(key => saved.wave_step_keys.includes(key));
      if (keys.length) local.waveSteps = new Set(keys);
    }
    local.waveChoices = new Map();
    for (const step of candidates) {
      const choice = auto ? "first" : saved.wave_executors?.[step.key];
      if (valid(choice, step.pick)) local.waveChoices.set(step.key, choice);
    }
    return local;
  }
  function approvalInput(prop) {
    const key = JSON.stringify([prop.id, prop.updated_at, prop.plan_path]);
    if (!approvalInputs.has(key)) approvalInputs.set(key, {
      selections: {}, previous: {}, note: prop.queue?.approval_input?.approval_note ?? prop.approval_note ?? "", changed: false
    });
    return approvalInputs.get(key);
  }
  function approvalValues(prop, executor, wave) {
    const local = approvalInput(prop);
    if (!local.changed && !local.note && !wave) return executor;
    const values = { executor, ...wave };
    if (local.changed || local.note) Object.assign(values, { plan_selections: { ...local.selections }, approval_note: local.note });
    return values;
  }
  function planRequestTitle(prop) {
    return (prop?.plan_view || {}).title || prop?.plan_path || TEXTS.defaultTitle;
  }
  function planTargetStep(prop) {
    const steps = (prop?.plan_view?.steps) || [];
    const target = (prop?.plan_progress || {}).target_step;
    const requested = prop?.status === "pending" && (prop.resubmit_options || {}).requested_step;
    return (requested && steps.find(item => item.number === requested))
      || steps.find(item => item.key === target) || steps[0] || null;
  }
  function planRunningWave(prop) {
    const progress = prop?.plan_progress || {};
    if (progress.execution !== "running") return "";
    const numbers = (prop.plan_view?.steps || [])
      .filter(step => (progress.wave_steps || []).includes(step.key)).map(step => step.number);
    return numbers.length > 1 ? TEXTS.waveRunning(numbers.join("·")) : "";
  }
  function planRequestTargetStep(prop) {
    const wave = planRunningWave(prop);
    if (wave) return wave;
    const step = planTargetStep(prop);
    return step ? TEXTS.step(step.number, step.title) : "";
  }

  function planDecisions(prop) {
    const wrap = common.createNode(null, "div", null, "plan-decisions");
    const editable = prop?.status === "pending";
    const local = editable ? approvalInput(prop) : null;
    ((prop?.plan_view?.decisions) || []).forEach(function (decision) {
      if (!decision || typeof decision !== "object") return;
      const card = common.createNode(null, "div", null, "plan-decision");
      card.setAttribute("data-decision", decision.id);
      const head = common.createNode(null, "div", null, "plan-decision-head");
      common.createNode(head, "strong", decision.question);
      common.createNode(head, "span", decision.required ? TEXTS.required : TEXTS.optional, "plan-badge" + (decision.required ? " is-required" : ""));
      card.appendChild(head);
      if ((decision.user && !decision.options?.length) || (decision.selected && !decision.from_user)) {
        const option = (Array.isArray(decision.options) ? decision.options : []).find(item => item?.id === decision.selected);
        appendCodeText(common.createNode(card, "div", null, "plan-decision-result md-body"),
          decision.user || option?.label || decision.selected);
        wrap.appendChild(card);
        return;
      }
      const selected = () => local?.selections[decision.id] || decision.selected
        || (decision.user ? { user: decision.user } : decision.recommended);
      function applySelection(value) {
        local.selections[decision.id] = value;
        local.changed = true;
        const choice = selected();
        card.querySelectorAll(".plan-option").forEach(node => {
          node.setAttribute("aria-pressed", String(node.getAttribute("data-option") === choice));
        });
      }
      const input = common.createNode(null, "textarea", null, "plan-decision-input");
      input.placeholder = TEXTS.customInput;
      input.setAttribute("aria-label", TEXTS.customInputLabel(decision.question));
      input.value = selected()?.user || "";
      input.readOnly = !editable;
      input.disabled = editable && common.isBackendWaiting();
      input.addEventListener("input", function () {
        if (!editable || input.disabled) return;
        if (input.value.trim()) {
          const choice = selected();
          if (typeof choice === "string") local.previous[decision.id] = choice;
          applySelection({ user: input.value });
        } else {
          applySelection(local.previous[decision.id] || decision.recommended);
        }
      });
      (Array.isArray(decision.options) ? decision.options : []).forEach(function (option) {
        if (!option || typeof option !== "object") return;
        const recommended = option.id === decision.recommended;
        const row = common.createNode(null, "button", null, "plan-option" + (recommended ? " is-recommended" : ""));
        row.type = "button";
        row.setAttribute("data-option", option.id);
        row.disabled = !editable || common.isBackendWaiting();
        row.setAttribute("aria-pressed", String(option.id === selected()));
        const label = common.createNode(null, "span", null, "plan-option-label md-body");
        appendCodeText(label, option.label);
        if (recommended) common.createNode(label, "span", TEXTS.recommended, "plan-badge is-recommended");
        row.appendChild(label);
        row.addEventListener("click", function () {
          if (row.disabled) return;
          local.previous[decision.id] = option.id;
          input.value = "";
          applySelection(option.id);
        });
        card.appendChild(row);
      });
      if (editable || decision.user) card.appendChild(input);
      if (decision.reason) common.createNode(card, "div", TEXTS.reasonPrefix + decision.reason, "plan-decision-reason");
      wrap.appendChild(card);
    });
    return wrap;
  }
  function planActions(card, prop, execute, onToggle) {
    const actions = document.createElement("div");
    actions.className = "inline-proposal-actions plan-review-actions";
    const local = approvalInput(prop);
    const label = common.createNode(null, "label", null, "plan-approval-label");
    common.createNode(label, "span", TEXTS.note);
    const note = common.createNode(null, "textarea", null, "plan-approval-note");
    note.value = local.note;
    note.setAttribute("aria-label", TEXTS.note);
    note.placeholder = TEXTS.notePlaceholder;
    note.disabled = common.isBackendWaiting();
    note.addEventListener("input", function () { local.note = note.value; local.changed = true; });
    label.appendChild(note);
    actions.appendChild(label);
    const state = common.getCurrentState();
    const pick = prop.executor_pick || {};
    const auto = common.roomToggle("executor_auto", common.findRoom(state, prop.room_id));
    const mode = plan.queueMode(state, prop);
    const reserve = mode === "busy" || mode === "choice";
    if (!local.execution || local.execution.auto !== auto) local.execution = executorInput(prop, auto);
    let selected = local.execution.executor || pick.chosen || "direct";
    const manual = !auto && (state.settings.agents || []).filter(plan._taskAgentAvailable).length > 1;
    const blocked = ((prop?.plan_view?.decisions) || []).some(d => !d?.user && !d?.selected
      && !((Array.isArray(d?.options) ? d.options : []).some(o => o.id === d.recommended)));
    if (blocked) {
      const notice = common.createNoticeBox("warning", null, TEXTS.blocked);
      notice.classList.add("plan-step-warning");
      actions.appendChild(notice);
    }
    const row = common.createNode(null, "div", null, "plan-execution-row");
    const discard = button(row, TEXTS.reject, "plan-discard", async function () {
      if (discard.disabled) return;
      discard.disabled = true;
      try {
        if (!(await common.confirmDialog(TEXTS.rejectConfirm(planRequestTitle(prop))))) {
          discard.disabled = false;
          return;
        }
        await common.invokeBridge("reject_proposal", prop.id);
      } catch (error) {
        discard.disabled = false;
        common.showInputError(error);
      }
    });
    const choices = common.createNode(null, "div", null, "plan-executor-options");
    row.appendChild(choices);
    let pending = false;
    const canRun = () => !pending && !blocked;
    function markStarting(target) {
      if (!target) return null;
      const children = target.children.length ? Array.from(target.children) : null;
      const label = children ? "" : target.textContent;
      const ariaLabel = target.getAttribute("aria-label");
      const minWidth = target.style.minWidth || "";
      const width = typeof target.getBoundingClientRect === "function" ? target.getBoundingClientRect().width : 0;
      if (width > 0) target.style.minWidth = width + "px";
      target.removeAttribute("aria-label");
      target.setAttribute("aria-busy", "true");
      target.textContent = TEXTS.starting;
      return function () {
        if (children) target.replaceChildren(...children);
        else target.textContent = label;
        if (ariaLabel === null) target.removeAttribute("aria-label");
        else target.setAttribute("aria-label", ariaLabel);
        target.removeAttribute("aria-busy");
        target.style.minWidth = minWidth;
      };
    }
    function invoke(choice, waveValues, target, enqueue = false) {
      if (!canRun()) return;
      pending = true;
      const controls = Array.from(actions.querySelectorAll("button, select, input"))
        .filter(node => node !== discard && !node.disabled);
      controls.forEach(node => { node.disabled = true; });
      const restore = markStarting(target);
      execute(enqueue ? "enqueue" : "confirm_and_run", approvalValues(prop, choice, waveValues)).catch(error => {
        restore?.();
        pending = false;
        controls.forEach(node => { node.disabled = false; });
        common.showInputError(error);
      });
    }
    function addRun(parent, values) {
      const label = reserve ? texts.planQueue.after : mode === "held" ? texts.planQueue.now : TEXTS.approve;
      if (mode === "choice") {
        const now = button(parent, texts.planQueue.now, "plan-now", () => {
          if (!now.disabled && !run.disabled) invoke(selected, values(), now);
        });
      }
      const run = button(parent, label, "plan-run", () => {
        if (!run.disabled) invoke(selected, values(), run, reserve);
      });
      return run;
    }
    const wave = plan.waveExecutorActions(actions, choices, prop, local.execution, addRun, canRun, onToggle);
    if (!wave) onToggle?.(false);
    const invokeSingle = (choice, target) => invoke(choice, wave?.values(), target);
    if (manual) {
      plan._planExecutorActions(choices, prop, mode ? choice => {
        local.execution.executor = selected = choice;
        plan.showSelection(choices, "data-executor", choice);
      } : invokeSingle, { selecting: !!mode });
      if (mode) plan.showSelection(choices, "data-executor", selected);
    }
    if (!manual || mode) addRun(choices, () => wave?.values());
    choices.querySelectorAll("button, select").forEach(node => {
      node.disabled = common.isBackendWaiting() || !canRun();
    });
    actions.appendChild(row);
    card.appendChild(actions);
  }
  plan.planActions = planActions;
  plan.planDecisions = planDecisions;
  plan.showPlanDetail = showPlanDetail;
  plan.discardPlan = discardPlan;
  plan.planRequestTitle = planRequestTitle;
  plan.planTargetStep = planTargetStep;
  plan.planRequestTargetStep = planRequestTargetStep;
  plan.planRunningWave = planRunningWave;
})();
