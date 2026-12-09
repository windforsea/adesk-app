(function () {
  "use strict";

  const { common, texts, plan } = window.ADesk;

  let readUsageSnapshot;
  plan.configureProposalUsage = function (getSnapshot) { readUsageSnapshot = getSnapshot; };
  plan._getUsageSnapshot = () => readUsageSnapshot();
  const TEXTS = texts.proposals, PICK = texts.executorPick;

  function executorActions(actions, prop, approve, options) {
    options = options || {};
    const hasPlan = Boolean(prop.plan_view);
    const pick = prop.executor_pick || {};
    const benchFailed = pick.bench_failed ?? (pick.reason || "").startsWith("벤치 표 읽기 실패 · ");
    const chosen = pick.chosen || "direct";
    const auto = !options.manual && common.roomToggle("executor_auto", common.findRoom(common.getCurrentState(), prop.room_id));
    function button(choice, label) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "btn btn-sm " + (chosen === choice ? "btn-primary" : "btn-secondary");
      btn.setAttribute(options.wave ? "data-wave-executor" : "data-executor", choice);
      btn.setAttribute("aria-pressed", String(chosen === choice));
      if ((!hasPlan || auto) && benchFailed) btn.setAttribute("data-tooltip", TEXTS.benchFailed);
      else btn.removeAttribute("data-tooltip");
      btn.textContent = label;
      btn.disabled = common.isBackendWaiting();
      actions.appendChild(btn);
      return btn;
    }
    if (auto) {
      button(chosen, chosen === "direct" ? TEXTS.confirmDirect : TEXTS.confirmFirst)
        .addEventListener("click", function () { approve(chosen); });
      return;
    } else {
      for (const [choice, rank] of [["first", PICK.first], ["second", PICK.second]]) {
        const target = pick[choice];
        if (target && (pick.first || options.manual)) {
          const label = (common.shortModelName(target.model) || target.model) + " " + target.effort;
          const control = button(choice, hasPlan ? label : rank + " " + label);
          if (hasPlan) {
            control.classList.add("plan-ranked-executor");
            control.setAttribute("aria-label", rank + " " + label);
            const badge = document.createElement("span");
            badge.className = "executor-rank-badge is-" + choice;
            badge.setAttribute("aria-hidden", "true");
            badge.innerHTML = '<svg viewBox="0 0 20 20" focusable="false" aria-hidden="true"><circle class="coin-base" cx="10" cy="10" r="8.75"/><path class="coin-milled" d="M 10 2.25 A 7.75 7.75 0 1 0 10 17.75 A 7.75 7.75 0 1 0 10 2.25 Z" fill="none" stroke="currentColor" stroke-width="0.75" stroke-dasharray="1 1.2"/><path class="coin-inner-rim" d="M 10 3.75 A 6.25 6.25 0 1 0 10 16.25 A 6.25 6.25 0 1 0 10 3.75 Z" fill="none" stroke="currentColor" stroke-width="0.5"/><path class="coin-laurel" d="M 3.5 10 C 3.5 6.5 5 4.5 7 3.5 M 16.5 10 C 16.5 6.5 15 4.5 13 3.5" fill="none" stroke="currentColor" stroke-width="0.6" stroke-linecap="round"/></svg>';
            const number = document.createElement("span");
            number.className = "executor-rank-number";
            number.textContent = choice === "first" ? "1" : "2";
            badge.appendChild(number);
            control.textContent = "";
            control.appendChild(badge);
            const modelLabel = document.createElement("span");
            modelLabel.className = "executor-model-label";
            modelLabel.textContent = label;
            control.appendChild(modelLabel);
          }
          control.addEventListener("click", function () { approve(choice); });
        }
      }
      if (!options.wave) {
        const direct = button("direct", TEXTS.direct);
        if (hasPlan) direct.setAttribute("data-tooltip", TEXTS.directTooltip);
        direct.addEventListener("click", function () { approve("direct"); });
      }
      const custom = button("custom", PICK.custom);
      const controls = document.createElement("div");
      controls.className = "executor-custom";
      controls.style.display = "none";
      const selects = common.createExecutorSelects(controls, options.companies, plan._getUsageSnapshot);
      const submit = common.createNode(controls, "button", options.wave ? texts.planCards.chooseExecutor : TEXTS.customApprove,
        "btn btn-success btn-sm executor-custom-approve");
      submit.type = "button";
      if (!hasPlan && benchFailed) submit.setAttribute("data-tooltip", TEXTS.benchFailed);
      submit.disabled = common.isBackendWaiting();
      submit.addEventListener("click", function () {
        approve(selects.selection());
        if (options.wave) close();
      });
      function close() { controls.style.display = "none"; custom.focus(); }
      if (options.wave) {
        const validate = () => {
          const { cli, model, effort } = selects.selection();
          submit.disabled = common.isBackendWaiting() || !cli || !model || !effort;
        };
        [selects.company, selects.model, selects.effort].forEach(select => select.addEventListener("change", validate));
        validate();
      }
      if (options.manual) {
        const cancel = document.createElement("button");
        cancel.type = "button";
        cancel.className = "btn btn-secondary btn-sm executor-custom-cancel";
        cancel.textContent = PICK.cancel;
        cancel.addEventListener("click", close);
        controls.addEventListener("keydown", function (event) {
          if (event.key === "Escape") { event.preventDefault(); event.stopPropagation(); close(); }
        });
        controls.appendChild(cancel);
      }
      custom.addEventListener("click", function () {
        controls.style.display = "flex";
        if (options.manual) selects.company.focus();
      });
      actions.appendChild(controls);
    }
  }

  function waveExecutorActions(parent, single, source, local, addRun, canRun, onToggle) {
    const candidates = source.wave_candidates;
    if (!candidates?.length) return null;
    const create = common.createNode;
    const group = create(parent, "div", null, "proposal-subgroup plan-wave-choice");
    group.style.width = "100%";
    const label = create(group, "label");
    const toggle = create(label, "input");
    toggle.type = "checkbox";
    toggle.checked = local.waveEnabled ?? (source.wave_enabled !== false);
    toggle.disabled = common.isBackendWaiting();
    create(label, "span", texts.planCards.waveChoice(candidates.map(step => step.number).join("·")));
    const rows = create(group, "div", null, "plan-decisions");
    const selections = local.waveChoices ??= new Map();
    const companies = (common.getCurrentState().settings.agents || [])
      .filter(agent => agent.installed !== false && agent.task_enabled !== false && common.executorCli(agent.name))
      .map(agent => agent.name);
    const choices = () => Object.fromEntries(candidates.filter(({ key, pick }) => {
      const choice = selections.get(key);
      return typeof choice === "string" ? Boolean(pick[choice]) : Boolean(choice);
    }).map(({ key }) => [key, selections.get(key)]));
    const values = () => toggle.checked
      ? { wave_enabled: true, wave_executors: choices() } : { wave_enabled: false };
    function refresh() {
      single.style.display = toggle.checked ? "none" : "";
      rows.style.display = toggle.checked ? "" : "none";
      run.disabled = common.isBackendWaiting() || !canRun() || Object.keys(choices()).length !== candidates.length;
    }
    candidates.forEach(function ({ key, number, title, pick }) {
      if (!selections.has(key) && ["first", "second"].includes(pick.chosen) && pick[pick.chosen]) {
        selections.set(key, pick.chosen);
      }
      const row = create(rows, "div", null, "plan-decision");
      row.setAttribute("data-wave-step", key);
      const heading = texts.planCards.step(number, title);
      row.setAttribute("role", "group");
      row.setAttribute("aria-label", heading);
      create(row, "strong", heading);
      const controls = create(row, "div", null, "plan-executor-options");
      controls.style.flex = "0 0 auto";
      function showSelection() {
        const choice = selections.get(key);
        controls.querySelectorAll("[data-wave-executor]").forEach(control => {
          const kind = control.getAttribute("data-wave-executor");
          const selected = kind === (typeof choice === "object" ? "custom" : choice);
          control.setAttribute("aria-pressed", String(selected));
          control.classList.toggle("btn-primary", selected);
          control.classList.toggle("btn-secondary", !selected);
          if (kind === "custom") control.textContent = selected
            ? PICK.custom + " · " + (common.shortModelName(choice.model) || choice.model) + " " + choice.effort
            : PICK.custom;
        });
      }
      executorActions(controls, { plan_view: true, executor_pick: pick }, choice => {
        selections.set(key, choice);
        showSelection();
        refresh();
      }, { manual: true, wave: true, companies });
      showSelection();
    });
    const run = addRun(rows, values);
    run.style.justifySelf = "end";
    toggle.addEventListener("change", function () {
      local.waveEnabled = toggle.checked;
      refresh();
      if (onToggle) onToggle(toggle.checked);
    });
    refresh();
    if (onToggle) onToggle(toggle.checked);
    return { values, refresh };
  }

  function executorSummary(prop) {
    const pick = prop.executor_pick || {};
    const room = common.findRoom(common.getCurrentState(), prop.room_id);
    const auto = common.roomToggle("executor_auto", room);
    const choice = pick.chosen || "direct";
    if (choice === "first" || choice === "second") {
      const target = pick[choice];
      if (!target) return (choice === "first" ? PICK.first : PICK.second) + TEXTS.noCandidate;
      const name = { codex: "Codex", claude: "Claude", agy: "Antigravity" }[target.cli] || target.cli;
      return (choice === "first" ? PICK.first : PICK.second) + " · " + name + " · " + (common.shortModelName(target.model) || target.model) + " · " + target.effort;
    }
    if (choice === "custom") return PICK.custom;
    const applicant = common.agentDisplayName ? common.agentDisplayName(prop.agent_id) : TEXTS.applicantFallback;
    return TEXTS.direct + " · " + applicant + (prop.model ? " · " + (common.shortModelName(prop.model) || prop.model) : "") + (prop.effort ? " · " + prop.effort : "");
  }

  const otherChoices = new Map();
  function otherAttempts(prop, body) {
    const others = prop.status === "pending" && prop.plan_view && prop.other_attempts;
    const items = others && Array.isArray(others.items) ? others.items : [];
    if (!items.length) return null;
    const key = JSON.stringify([prop.id, prop.updated_at, prop.plan_path]);
    const group = document.createElement("div");
    group.className = "proposal-subgroup proposal-other-attempts";
    const title = common.createNoticeBox("warning", null, TEXTS.otherAttempts);
    title.classList.add("plan-step-warning");
    group.appendChild(title);
    for (const item of items) {
      const line = document.createElement("div");
      line.className = "proposal-other-attempt";
      line.textContent = (item.title || TEXTS.planFallback) + ": " + (item.files || []).join(", ");
      group.appendChild(line);
    }
    const state = { choice: otherChoices.get(key) || null };
    if (state.choice === "restore" && !others.git) state.choice = null;
    const options = [["keep", TEXTS.otherChoices.keep]].concat(others.git ? [["restore", TEXTS.otherChoices.restore]] : []);
    for (const [value, label] of options) {
      const wrap = document.createElement("label");
      wrap.className = "proposal-other-choice";
      const input = document.createElement("input");
      input.type = "radio";
      input.className = "proposal-other-input";
      input.name = "other-attempts-" + prop.id;
      input.value = value;
      input.checked = state.choice === value;
      input.addEventListener("change", function () {
        state.choice = value;
        otherChoices.set(key, value);
        state.refresh();
      });
      wrap.appendChild(input);
      wrap.appendChild(document.createTextNode(" " + label));
      group.appendChild(wrap);
    }
    body.appendChild(group);
    return state;
  }
  function withOtherChoice(values, choice) {
    if (!choice) return values;
    const approval = values && typeof values === "object" && "executor" in values ? Object.assign({}, values) : { executor: values };
    approval.other_attempts = choice;
    return approval;
  }

  function createInlineProposalCard(prop) {
    const card = document.createElement("div");
    card.className = "inline-proposal-card" + (prop.status === "pending" ? " is-awaiting-approval" : "");
    if (prop && prop.id) {
      card.setAttribute("data-proposal-id", prop.id);
    }

    const header = document.createElement("div");
    header.className = "inline-proposal-header";

    const titleGroup = document.createElement("div");
    titleGroup.className = "proposal-title-group";
    const heading = document.createElement("span");
    heading.className = "proposal-heading decision-heading";
    heading.textContent = plan._planRequestSentence(prop);
    titleGroup.appendChild(heading);
    if (prop.status === "pending") {
      const badge = document.createElement("span");
      badge.className = "request-badge";
      badge.textContent = TEXTS.awaitingBadge;
      titleGroup.appendChild(badge);
    }
    header.appendChild(titleGroup);

    const body = document.createElement("div");
    body.className = "inline-proposal-body";

    const step = plan.planRequestTargetStep(prop);
    if (step) {
      const line = document.createElement("div");
      line.className = "proposal-target-step";
      line.textContent = TEXTS.targetStep + step;
      body.appendChild(line);
    }
    appendStepTexts(body, plan.planTargetStep(prop));
    const executor = executorSummary(prop);
    if (executor) {
      const line = document.createElement("div");
      line.className = "proposal-executor-line";
      line.textContent = TEXTS.executor + executor;
      body.appendChild(line);
    }
    const requested = prop.status === "pending" && (prop.resubmit_options || {}).requested_step;
    if (requested) {
      const group = document.createElement("div");
      group.className = "proposal-subgroup proposal-requested-step";
      group.textContent = TEXTS.requestedStep + requested;
      body.appendChild(group);
    }
    const other = otherAttempts(prop, body);
    const open = document.createElement("button");
    open.type = "button";
    open.className = "btn btn-secondary btn-xs btn-view-plan";
    open.setAttribute("data-action", "open-plan");
    open.setAttribute("data-plan-open", prop.id);
    open.textContent = TEXTS.openPlan;
    open.disabled = common.isBackendWaiting();
    open.addEventListener("click", function () { plan.showPlanDetail(prop); });
    body.appendChild(open);

    if (prop.plan_file && prop.plan_file.warning) {
      const warning = common.createNoticeBox("warning", null, prop.plan_file.warning);
      warning.classList.add("plan-step-warning");
      body.appendChild(warning);
    }
    appendPathCheck(body, prop.path_check);

    card.appendChild(header);
    card.appendChild(body);

    if (prop.status === "pending" && prop.plan_view) {
      body.appendChild(plan.planDecisions(prop));
      plan.planActions(card, prop, function (action, executor) {
        return common.invokeBridge("review_plan", prop.id, action, withOtherChoice(executor, other && other.choice));
      }, other);
    }

    return card;
  }

  function appendStepTexts(body, step) {
    [["work", TEXTS.stepWork], ["acceptance", TEXTS.stepAcceptance]].forEach(function ([field, label]) {
      const value = String((step || {})[field] || "").trim();
      if (!value) return;
      const item = common.createNode(body, "div", null, "proposal-step-text proposal-step-" + field);
      common.createNode(item, "div", label, "proposal-step-label");
      common.renderMarkdownInto(common.createNode(item, "div", null, "proposal-step-body md-body"), value);
    });
  }

  function pathRows(items, features, withStatus) {
    const labels = TEXTS.pathStates;
    const list = common.createCardList(items.map(function (item) {
      const candidates = (item.candidates || []).filter(candidate => candidate !== item.path);
      return (withStatus ? (labels[item.status] || labels.unknown) + ": " : "") + item.path
        + (features[item.path] ? " (" + features[item.path] + ")" : "")
        + (candidates.length ? TEXTS.pathCandidates + candidates.join(", ") : "")
        + (item.detail ? " · " + item.detail : "");
    }));
    Array.from(list.children).forEach(row => row.classList.add("proposal-path-item"));
    return list;
  }

  function appendPathCheck(body, check) {
    const items = check && Array.isArray(check.items) ? check.items.filter(item => item.status !== "exact") : [];
    if (!items.length) return;
    const features = check.labels || {};
    const fixes = items.filter(item => item.status !== "new");
    const created = items.filter(item => item.status === "new");
    let group = null;
    if (fixes.length || check.blocked) {
      group = common.createNode(body, "div", null, "proposal-subgroup proposal-path-check");
      if (fixes.length) {
        common.createNode(group, "div", TEXTS.pathCheckTitle + (check.source === "git" ? TEXTS.pathSources.git : TEXTS.pathSources.files));
        group.appendChild(pathRows(fixes, features, true));
      }
    }
    if (created.length) {
      body.appendChild(common.createCardSection(null, TEXTS.pathNewTitle(created.length),
        pathRows(created, features, false), { className: "proposal-path-new" }));
    }
    if (check.blocked) common.createNode(group, "div", TEXTS.pathBlocked);
  }

  function recordText(prop) {
    const title = plan._planRequestSentence(prop);
    const record = TEXTS.record;
    if (!prop.status || prop.status === "pending") return record.pending(title);
    if (prop.approval_id || prop.run_id) return record.approved(title);
    if (prop.status === "rejected") return record.rejected(title);
    if (prop.status === "superseded") return record.superseded(title);
    if (prop.status === "cancelled") return record.cancelled(title);
    return record.approved(title);
  }

  function proposalRecordText(prop) {
    const wave = plan.planRunningWave(prop);
    return recordText(prop) + (wave ? " · " + wave : "");
  }

  function createProposalRecord(prop, label = proposalRecordText(prop)) {
    const line = document.createElement("div");
    line.className = "system-notice proposal-record";
    if (prop && prop.id) line.setAttribute("data-proposal-id", prop.id);
    line._proposalRecord = prop;
    common.createNode(line, "span", label, "proposal-record-text");
    const open = document.createElement("button");
    open.type = "button";
    open.className = "btn btn-secondary btn-xs btn-view-plan";
    open.setAttribute("data-action", "open-plan");
    open.textContent = TEXTS.openPlan;
    open.disabled = common.isBackendWaiting();
    open.addEventListener("click", function () { plan.showPlanDetail(line._proposalRecord); });
    line.appendChild(open);
    return line;
  }

  plan.createInlineProposalCard = createInlineProposalCard;
  plan.createProposalRecord = createProposalRecord;
  plan.proposalRecordText = proposalRecordText;
  plan._planExecutorActions = executorActions;
  plan.waveExecutorActions = waveExecutorActions;
})();
