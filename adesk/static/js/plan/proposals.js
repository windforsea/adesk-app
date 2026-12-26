(function () {
  "use strict";

  const { common, texts, plan } = window.ADesk;

  let readUsageSnapshot;
  plan.configureProposalUsage = function (getSnapshot) { readUsageSnapshot = getSnapshot; };
  plan._getUsageSnapshot = () => readUsageSnapshot();
  const TEXTS = texts.proposals, PICK = texts.executorPick;

  function revealCustomControls(controls) {
    const zone = controls && typeof controls.closest === "function" ? controls.closest(".chat-action-zone") : null;
    if (!zone || typeof controls.getBoundingClientRect !== "function" || typeof zone.getBoundingClientRect !== "function") return;
    const zoneRect = zone.getBoundingClientRect();
    const ctrlRect = controls.getBoundingClientRect();
    const card = controls.closest(".action-card");
    const head = card && (card.firstElementChild || (card.children && card.children[0]));
    const headTop = head && typeof head.getBoundingClientRect === "function" ? head.getBoundingClientRect().height + 16 : 0;
    const visibleTop = zoneRect.top + headTop;
    const visibleBottom = zoneRect.bottom;
    if (ctrlRect.top >= visibleTop && ctrlRect.bottom <= visibleBottom) return;
    const target = controls.querySelector("select, input, button") || controls;
    const targetRect = typeof target.getBoundingClientRect === "function" ? target.getBoundingClientRect() : ctrlRect;
    if (ctrlRect.height <= visibleBottom - visibleTop) {
      if (ctrlRect.bottom > visibleBottom) zone.scrollTop += ctrlRect.bottom - visibleBottom;
      else if (ctrlRect.top < visibleTop) zone.scrollTop -= visibleTop - ctrlRect.top;
    } else {
      const anchorTop = Math.min(targetRect.top, ctrlRect.top);
      zone.scrollTop += anchorTop - visibleTop;
    }
  }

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
      let customOpen = false;
      function close() {
        if (!customOpen) return;
        customOpen = false;
        custom.focus();
        common.slideSize(controls, "height", null, 0, {
          fold: "close",
          onComplete: function () { controls.style.display = "none"; }
        });
      }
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
        if (customOpen) {
          if (options.manual) selects.company.focus();
          return;
        }
        customOpen = true;
        controls.style.display = "flex";
        common.slideSize(controls, "height", 0, null, {
          fold: "open",
          onComplete: function () {
            if (customOpen) revealCustomControls(controls);
          }
        });
        if (options.manual) selects.company.focus({ preventScroll: true });
      });
      actions.appendChild(controls);
    }
  }

  function taskAgentAvailable(agent) {
    return agent.installed !== false && agent.task_enabled !== false;
  }

  function waveExecutorActions(parent, single, source, local, addRun, canRun, onToggle) {
    const candidates = source.wave_candidates;
    if (!candidates?.length) return null;
    const create = common.createNode;
    const CARD = texts.planCards;
    const group = create(parent, "div", null, "proposal-subgroup plan-wave-choice");
    group.style.width = "100%";
    const label = create(group, "label");
    const toggle = create(label, "input");
    toggle.type = "checkbox";
    toggle.checked = local.waveEnabled ?? (source.wave_enabled !== false);
    toggle.disabled = common.isBackendWaiting();
    create(label, "span", CARD.waveChoice(candidates.map(step => step.number).join("·")));
    const rows = create(group, "div", null, "plan-decisions");
    const selections = local.waveChoices ??= new Map();
    const picked = local.waveSteps ??= new Set(candidates.map(step => step.key));
    const selected = () => candidates.filter(step => picked.has(step.key));
    const companies = (common.getCurrentState().settings.agents || [])
      .filter(agent => taskAgentAvailable(agent) && common.executorCli(agent.name))
      .map(agent => agent.name);
    const choices = () => Object.fromEntries(selected().filter(({ key, pick }) => {
      const choice = selections.get(key);
      return typeof choice === "string" ? Boolean(pick[choice]) : Boolean(choice);
    }).map(({ key }) => [key, selections.get(key)]));
    const values = () => toggle.checked
      ? { wave_enabled: true, wave_step_keys: selected().map(step => step.key), wave_executors: choices() }
      : { wave_enabled: false };
    const tools = create(rows, "div", null, "plan-wave-tools");
    const all = create(tools, "button", CARD.waveSelectAll, "btn btn-secondary btn-xs");
    all.type = "button";
    all.setAttribute("data-wave-select", "all");
    const none = create(tools, "button", CARD.waveClearAll, "btn btn-secondary btn-xs");
    none.type = "button";
    none.setAttribute("data-wave-select", "none");
    const summary = create(tools, "span", "", "plan-wave-summary");
    summary.setAttribute("aria-live", "polite");
    const boxes = [];
    let run, runLabel;
    let lastWaveEnabled = null;
    function setPanelShown(panel, shown, animate) {
      if (!animate) {
        common.cancelSizeSlide(panel, "height");
        panel.style.display = shown ? "" : "none";
      } else if (shown) {
        panel.style.display = "";
        common.slideSize(panel, "height", 0, null, { fold: "open" });
      } else {
        common.slideSize(panel, "height", null, 0, {
          fold: "close",
          onComplete: function () { panel.style.display = "none"; }
        });
      }
    }
    function refresh() {
      const chosen = selected();
      const enabled = toggle.checked;
      const animate = lastWaveEnabled !== null && lastWaveEnabled !== enabled;
      lastWaveEnabled = enabled;
      setPanelShown(single, !enabled, animate);
      setPanelShown(rows, enabled, animate);
      summary.textContent = CARD.waveSelected(chosen.length, candidates.length);
      boxes.forEach(update => update());
      all.disabled = common.isBackendWaiting() || chosen.length === candidates.length;
      none.disabled = common.isBackendWaiting() || !chosen.length;
      run.textContent = chosen.length ? runLabel + " · " + CARD.waveRunSteps(chosen.map(step => step.number).join("·")) : runLabel;
      run.disabled = common.isBackendWaiting() || !canRun() || !chosen.length
        || Object.keys(choices()).length !== chosen.length;
    }
    function changed() {
      refresh();
      if (onToggle) onToggle(toggle.checked, selected().map(step => step.key));
    }
    candidates.forEach(function ({ key, number, title, pick }) {
      if (!selections.has(key) && ["first", "second"].includes(pick.chosen) && pick[pick.chosen]) {
        selections.set(key, pick.chosen);
      }
      const row = create(rows, "div", null, "plan-decision");
      row.setAttribute("data-wave-step", key);
      const heading = CARD.step(number, title);
      row.setAttribute("role", "group");
      row.setAttribute("aria-label", heading);
      const name = create(row, "label", null, "plan-wave-step");
      const box = create(name, "input");
      box.type = "checkbox";
      box.setAttribute("data-wave-pick", key);
      box.setAttribute("aria-label", heading);
      create(name, "strong", heading);
      box.addEventListener("change", function () {
        if (box.checked) picked.add(key);
        else picked.delete(key);
        changed();
      });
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
      boxes.push(function () {
        const on = picked.has(key);
        box.checked = on;
        box.disabled = common.isBackendWaiting();
        row.classList.toggle("is-excluded", !on);
        controls.querySelectorAll("button, select, input").forEach(control => {
          if (!on && !("waveHeld" in control)) {
            control.waveHeld = control.disabled;
            control.disabled = true;
          } else if (on && "waveHeld" in control) {
            control.disabled = control.waveHeld;
            delete control.waveHeld;
          }
        });
      });
    });
    all.addEventListener("click", function () {
      if (all.disabled) return;
      candidates.forEach(step => picked.add(step.key));
      changed();
    });
    none.addEventListener("click", function () {
      if (none.disabled) return;
      picked.clear();
      changed();
    });
    run = addRun(rows, values);
    runLabel = run.textContent;
    run.style.justifySelf = "end";
    toggle.addEventListener("change", function () {
      local.waveEnabled = toggle.checked;
      changed();
    });
    changed();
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
      const name = { codex: "Codex", claude: "Claude", agy: "Antigravity", grok: "Grok" }[target.cli] || target.cli;
      return (choice === "first" ? PICK.first : PICK.second) + " · " + name + " · " + (common.shortModelName(target.model) || target.model) + " · " + target.effort;
    }
    if (choice === "custom") return PICK.custom;
    const applicant = common.agentDisplayName ? common.agentDisplayName(prop.agent_id) : TEXTS.applicantFallback;
    return TEXTS.direct + " · " + applicant + (prop.model ? " · " + (common.shortModelName(prop.model) || prop.model) : "") + (prop.effort ? " · " + prop.effort : "");
  }

  function otherAttempts(prop, body) {
    const items = prop.other_attempts?.items;
    if (!items?.length) return;
    const protectedPaths = new Set(items.flatMap(item => item.files || []).map(common.normalizePath));
    let warning;
    return function (together, keys) {
      warning?.remove();
      const steps = together
        ? prop.plan_view.steps.filter(step => (keys || []).includes(step.key))
        : [plan.planTargetStep(prop)];
      const paths = new Set(steps.flatMap(step => step?.files || []).map(common.normalizePath)
        .filter(path => protectedPaths.has(path)));
      if (!paths.size) return;
      warning = common.createNoticeBox("warning", TEXTS.otherAttempts(paths.size), [...paths]);
      warning.classList.add("plan-step-warning", "proposal-other-attempts");
      body.appendChild(warning);
    };
  }

  function appendOpenPlanButton(parent, getProposal) {
    const open = common.createNode(parent, "button", TEXTS.openPlan, "btn btn-secondary btn-xs btn-view-plan");
    open.type = "button";
    open.setAttribute("data-action", "open-plan");
    open.disabled = common.isBackendWaiting();
    open.addEventListener("click", function () { plan.showPlanDetail(getProposal()); });
    return open;
  }

  function createInlineProposalCard(prop) {
    const card = document.createElement("div");
    card.className = "inline-proposal-card" + (prop.status === "pending" ? " is-awaiting-approval" : "");
    if (prop && prop.id) {
      card.setAttribute("data-proposal-id", prop.id);
    }

    const header = common.createNode(card, "div", null, "inline-proposal-header");
    const titleGroup = common.createNode(header, "div", null, "proposal-title-group");
    common.createNode(titleGroup, "span", plan.planRequestTitle(prop), "proposal-heading decision-heading");
    if (prop.status === "pending") common.createNode(titleGroup, "span", TEXTS.awaitingBadge, "request-badge");

    const body = common.createNode(card, "div", null, "inline-proposal-body");
    const step = plan.planRequestTargetStep(prop);
    if (step) common.createNode(body, "div", TEXTS.targetStep + step, "proposal-target-step");
    appendStepTexts(body, plan.planTargetStep(prop));
    const executor = executorSummary(prop);
    if (executor) common.createNode(body, "div", TEXTS.executor + executor, "proposal-executor-line");
    const requested = prop.status === "pending" && (prop.resubmit_options || {}).requested_step;
    if (requested) common.createNode(body, "div", TEXTS.requestedStep + requested, "proposal-subgroup proposal-requested-step");
    const open = appendOpenPlanButton(body, () => prop);
    open.setAttribute("data-plan-open", prop.id);

    if (prop.plan_file && prop.plan_file.warning) {
      const warning = common.createNoticeBox("warning", null, prop.plan_file.warning);
      warning.classList.add("plan-step-warning");
      body.appendChild(warning);
    }
    appendPathCheck(body, prop.path_check);
    const staged = prop.path_check?.staged_files;
    if (prop.status === "pending" && staged?.length) {
      body.appendChild(common.createNoticeBox("warning", TEXTS.remainingStaging, staged));
    }

    if (prop.status === "pending" && prop.plan_view) {
      body.appendChild(plan.planDecisions(prop));
      plan.planActions(card, prop, function (action, executor) {
        return common.invokeBridge("review_plan", prop.id, action, executor);
      }, otherAttempts(prop, body));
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
    const title = plan.planRequestTitle(prop);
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
    appendOpenPlanButton(line, () => line._proposalRecord);
    return line;
  }

  plan.createInlineProposalCard = createInlineProposalCard;
  plan.createProposalRecord = createProposalRecord;
  plan.proposalRecordText = proposalRecordText;
  plan._planExecutorActions = executorActions;
  plan._taskAgentAvailable = taskAgentAvailable;
  plan.waveExecutorActions = waveExecutorActions;
})();
