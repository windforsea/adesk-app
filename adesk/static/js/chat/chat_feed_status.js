(function () {
  "use strict";

  const { common, texts, chat, cli, plan } = window.ADesk;
  const toolActivities = new Map();
  const VISIBLE_LINES = 3;
  const cliStatus = cli.cliStatus;
  const STATUS = cliStatus.STATUS;

  function requestView(state, requestId) {
    return (state.request_views || {})[requestId] || {};
  }

  function requestRole(item, request) {
    if (request.kind === "task_relay") return "relay";
    if (request.kind === "task") return "task";
    if (request.kind === "assertion_judge") return "judge";
    return item.applicant_conversation ? "relay" : "chat";
  }

  function displayData(source) {
    return { status: source.status, rawClass: source.class, processPhase: source.process_phase,
      cleanupStatus: source.cleanup_status };
  }

  function statusLine(source, fields) {
    return Object.assign({ data: displayData(source), model: source.model || "", effort: source.effort || "",
      request: null, detailId: null, itemId: null, activityItem: null, startedAt: "", summary: "", hasChildren: false,
      cli: "" }, fields);
  }

  function waveFields(wave) {
    return wave ? { wave, name: texts.cliPanel.waveTitle(wave.steps), model: "", effort: "", activityItem: null } : {};
  }

  function itemLines(state, item) {
    const requestId = item.request_id;
    const findRun = id => (state.runs || []).find(r => r.id === id) || {};
    const findRequest = id => (state.requests || []).find(q => q.id === id) || {};
    const run = findRun(item.run_id);
    const request = findRequest(requestId);
    const children = item.children || [];
    const merged = !!children[0] && children[0].item_id === requestId;
    const shared = { run, requestId, runId: item.run_id };
    const lines = [];
    const delegations = [];
    let owner = null;
    if (item.status !== STATUS.RELAYING) {
      const detailId = merged ? item.conversation_request_id || null : requestId;
      owner = statusLine(item, Object.assign({}, shared, {
        key: "q:" + requestId, role: merged ? "relay" : requestRole(item, request),
        name: common.runnerName(item.model, item.ai), cli: item.ai || "", detailId, request: detailId ? findRequest(detailId) : null,
        activityItem: detailId ? "" : null, startedAt: merged ? item.relay_started_at : item.started_at,
        hasChildren: children.length > 0 }, waveFields(item.wave)));
      lines.push(owner);
    }
    children.forEach(function (child, index) {
      const fields = Object.assign({}, shared, {
        name: common.runnerName(child.model, child.cli), itemId: child.item_id, summary: child.summary || "",
        cli: child.cli || "" });
      if (child.request_id) {
        const runId = findRequest(child.request_id).run_id || null;
        Object.assign(fields, { requestId: child.request_id, runId, run: findRun(runId) });
      }
      fields.key = "d:" + fields.requestId + ":" + child.item_id;
      if (merged && index === 0) {
        owner = statusLine(child, Object.assign(fields,
          { role: "task", request, detailId: requestId, activityItem: "", startedAt: item.started_at },
          waveFields(child.wave)));
        lines.push(owner);
      } else {
        delegations.push(statusLine(child, Object.assign(fields,
          { role: "delegate", detailId: fields.requestId, activityItem: child.item_id, owner,
            startedAt: child.started_at || "" })));
      }
    });
    return { lines, delegations, merged };
  }

  function statusGroups(state, roomId) {
    const order = { relay: 0, chat: 0, task: 1, judge: 2 };
    const groups = new Map();
    (state.cli_runs || []).filter(item => item.room_id === roomId).forEach(function (item) {
      const key = item.run_id || item.request_id;
      if (!groups.has(key)) groups.set(key, { lines: [], delegations: [] });
      const made = itemLines(state, item);
      groups.get(key).lines.push(...made.lines);
      groups.get(key).delegations.push(...made.delegations);
    });
    groups.forEach(group => group.lines.sort((a, b) => order[a.role] - order[b.role]));
    return Array.from(groups.values()).filter(g => g.lines.length || g.delegations.length);
  }

  function statusLines(state, roomId) {
    const groups = statusGroups(state, roomId);
    let room = VISIBLE_LINES;
    let closed = false;
    groups.forEach(function (group, index) {
      group.shown = !closed && (group.lines.length <= room || index === 0);
      if (group.shown) room -= group.lines.length; else closed = true;
    });
    groups.forEach(function (group) {
      group.delegations.forEach(function (line) {
        line.folded = !group.shown || room <= 0;
        if (!line.folded) room -= 1;
      });
      group.lines.forEach(line => { line.folded = !group.shown; });
    });
    return groups.flatMap(function (group) {
      return group.lines.flatMap(line => [line].concat(group.delegations.filter(d => d.owner === line)))
        .concat(group.delegations.filter(d => !d.owner));
    });
  }

  function lineStatus(line) {
    const t = texts.statusBar;
    if (line.run.live_input_interrupting) return t.interrupting;
    if (line.role === "delegate") return line.data.status === STATUS.QUEUED ? t.delegationQueued
      : line.data.status === STATUS.ENDED ? t.delegationEnded : "";
    if (line.role === "task" && line.run.task_stop_waiting) return t.stopWaiting;
    return cliStatus.processPhaseLabel(line.data.processPhase);
  }

  function lineLabelParts(state, line, withRole) {
    const t = texts.statusBar;
    const status = lineStatus(line);
    if (line.wave) {
      const rest = [texts.cliPanel.wavePhases[line.wave.phase], status].filter(Boolean).map(part => " · " + part).join("");
      return { head: "", badge: null, name: line.name, rest };
    }
    const head = withRole ? t.roles[line.role] + " · " : "";
    const badge = line.model ? common.createModelBadge(state, line.model, line.effort) : null;
    const activity = lineActivity(line, status);
    return { head, badge, name: badge ? badge.textContent : line.name, rest: (status ? " " + status : "")
      + (line.request && line.request.billing === "api" ? " · " + t.api : "")
      + (activity ? " · " + activity : "") };
  }

  function delegationIsLive(line) {
    return line.data.status !== STATUS.ENDED && line.data.status !== STATUS.QUEUED;
  }

  function lineToolActivity(line) {
    return (toolActivities.get(line.detailId) || new Map()).get(line.activityItem);
  }

  function lineActivity(line, status) {
    if (line.activityItem === null) return "";
    const entry = lineToolActivity(line);
    const text = entry ? entry.text : "";
    const thinking = texts.statusBar.thinking;
    if (line.role === "delegate") return delegationIsLive(line) ? text || thinking : "";
    if (status === texts.statusBar.stopWaiting) return "";
    if (line.data.processPhase === "answering") return text;
    if (cliStatus.processPhaseLabel(line.data.processPhase)) return "";
    return text || (line.data.status === STATUS.RUNNING ? thinking : "");
  }

  function activityTargets(state) {
    const targets = new Map();
    (state.cli_runs || []).forEach(function (item) {
      const made = itemLines(state, item);
      made.lines.concat(made.delegations).forEach(function (line) {
        if (line.activityItem === null) return;
        let target = targets.get(line.detailId);
        if (!target) {
          target = { runId: null, own: false, phase: "", items: new Map() };
          targets.set(line.detailId, target);
        }
        if (line.detailId === line.requestId) target.runId = line.runId;
        if (line.role === "delegate") target.items.set(line.itemId, delegationIsLive(line));
        else if (line.data.status === STATUS.RUNNING) {
          target.own = true;
          target.phase = line.data.processPhase || "";
        }
      });
    });
    return targets;
  }

  function acceptsActivity(target, item) {
    if (!target) return false;
    return target.items.has(item) ? target.items.get(item) : target.own;
  }

  function activityPhase(target, item) {
    return target.items.has(item) ? "" : target.phase;
  }

  function renderChatStatusBar(state, activeRoom) {
    const targets = activityTargets(state);
    toolActivities.forEach(function (entries, requestId) {
      entries.forEach(function (entry, item) {
        const target = targets.get(requestId);
        if (!acceptsActivity(target, item) || entry.phase !== activityPhase(target, item)) entries.delete(item);
      });
      if (!entries.size) toolActivities.delete(requestId);
    });
    const statusBar = document.getElementById("ai-status-bar");
    const previousWorking = statusBar.querySelector(".working-indicator");
    if (previousWorking) previousWorking.remove();
    const previousPrograms = statusBar.querySelector(".program-indicator");
    if (previousPrograms) previousPrograms.remove();
    const working = activeRoom ? createWorkingIndicator(state, activeRoom.id) : null;
    const programs = chat.createProgramIndicator ? chat.createProgramIndicator(state, activeRoom) : null;
    statusBar.hidden = !working && !programs;
    if (working) statusBar.appendChild(working);
    if (programs) statusBar.appendChild(programs);
  }

  function syncStatusInset() {
    const statusBar = document.getElementById("ai-status-bar");
    const container = document.getElementById("chat-viewport-container");
    const feed = document.getElementById("chat-messages");
    if (!statusBar || !container) return;
    const height = statusBar.hidden ? 0 : Math.ceil(statusBar.getBoundingClientRect().height || 0);
    const value = height + "px";
    if (container.style.getPropertyValue("--ai-status-height") === value) return;
    const atBottom = feed && feed.scrollHeight - feed.scrollTop - (feed.clientHeight || 0) < 4;
    container.style.setProperty("--ai-status-height", value);
    if (feed && atBottom) feed.scrollTop = feed.scrollHeight;
  }

  const insetTarget = document.getElementById("ai-status-bar");
  if (insetTarget && typeof window.ResizeObserver === "function") new window.ResizeObserver(syncStatusInset).observe(insetTarget);

  function updateToolActivity(event) {
    const state = common.getCurrentState();
    if (!state || typeof event.text !== "string" || !event.text.trim()) return;
    const item = typeof event.item === "string" && event.item ? event.item : "";
    const target = activityTargets(state).get(event.request_id);
    if (!acceptsActivity(target, item) || (target.runId !== null && target.runId !== event.run_id)) return;
    let entries = toolActivities.get(event.request_id);
    if (!entries) {
      entries = new Map();
      toolActivities.set(event.request_id, entries);
    }
    const previous = entries.get(item);
    if (previous && previous.text === event.text && previous.attempt === event.attempt) return;
    entries.set(item, { text: event.text, attempt: event.attempt, phase: activityPhase(target, item) });
    updateWorkingIndicatorLabel(state, state.active_room_id);
    if (!previous || textAct(previous.text) !== textAct(event.text)) chat._renderPet(state);
  }

  function characterId(value) {
    const cli = common.executorCli(value);
    return cli === "agy" ? "antigravity" : cli;
  }

  const REWORK_MODES = ["rework", "retry"];
  const ENDED_RESULTS = { done: "completed", run_error: "failed", boundary_violation: "failed",
    skipped: "cancelled", cancelled: "cancelled", not_run: "cancelled" };

  function requestResult(status) {
    if (status === common.requestStatus.COMPLETED) return "completed";
    return status === common.requestStatus.CANCELLED ? "cancelled" : "failed";
  }

  function taskKey(request) {
    return request.task_relay ? "d:" + request.id + ":" + request.id : "q:" + request.id;
  }

  function taskResult(state, request) {
    const result = requestResult(request.status);
    if (result !== "completed" || !request.task_relay) return result;
    const report = (state.messages || []).filter(msg => msg.plan_result
      && (msg.plan_result.binding || {}).request_id === request.id).pop();
    const review = report ? report.plan_result.review : "";
    if (review !== "pending") return result;
    const proposal = (state.proposals || []).find(p => p.id === report.plan_result.proposal_id);
    if (!proposal || plan.lifecycleClosed(proposal)) return "closed";
    const retried = (state.requests || []).some(q => q.kind === "task" && q.id !== request.id && q.retry_of === request.run_id);
    if (retried || (!report.relay_pending && (report.relay_final_hold || report.relay_request_id))) return "failed";
    if (proposal.run_id && request.run_id && proposal.run_id !== request.run_id) return "closed";
    return "waiting";
  }

  function retryFrom(state, line) {
    const request = line.role === "task" && line.request;
    if (!request || !request.retry_of) return null;
    const previous = (state.requests || []).find(q => q.kind === "task" && q.run_id === request.retry_of && q.id !== request.id);
    return previous ? taskKey(previous) : null;
  }

  function textAct(text) {
    const t = texts.statusBar;
    if (!text || text === t.thinking) return "think";
    return t.noteTools.some(word => text === word || text.startsWith(word + ": ")) ? "write" : "type";
  }

  function lineAct(line) {
    if (line.data.processPhase === "command_wait") return "write";
    const entry = lineToolActivity(line);
    return textAct(entry ? entry.text : "");
  }

  function personChar(person) {
    const own = characterId(person.card);
    if (own) return own;
    const agent = (person.ai || []).find(a => characterId(a.identity));
    return agent ? characterId(agent.identity) : "claude";
  }

  function hubPeople(state, roomId, talks) {
    const live = common.hubLive(state, roomId);
    if (live.connected !== true) return [];
    const me = (state.settings || {}).pc_id;
    return (live.participants || []).filter(person => person.online).map(function (person) {
      const own = person.pc_id === me;
      const name = common.hubDisplayName(state, roomId, person);
      const act = !(person.running || []).length ? "" : own && talks.length ? lineAct(talks[0]) : "random";
      return { key: person.pc_id, char: personChar(person), name: own ? name + " (" + texts.hub.me + ")" : name, act };
    });
  }

  function petCrew(state, roomId, sceneOnly = false) {
    if (sceneOnly) return plan.openRoomPlan(state, roomId) ? { scene: true } : {};
    const items = (state.cli_runs || []).filter(item => item.room_id === roomId);
    const made = items.map(item => itemLines(state, item));
    const lines = made.flatMap(m => m.lines.concat(m.delegations));
    const room = common.findRoom(state, roomId);
    const shared = Boolean(room && room.hub);
    const host = characterId(chat.effectiveRecipientTarget(state));
    const talks = lines.filter(line => line.role === "chat" && line.data.status === STATUS.RUNNING);
    const callers = lines.filter(line => ["chat", "relay"].includes(line.role) && line.data.status === STATUS.RUNNING)
      .map(line => ({ key: line.key, cli: line.cli, act: lineAct(line) }));
    items.forEach(function (item, index) {
      const key = "q:" + item.request_id;
      if (made[index].merged && !callers.some(c => c.key === key)) callers.push({ key, cli: item.ai || "", act: "coffee" });
    });
    const own = callers.filter(c => characterId(c.cli) === host);
    const workers = lines.filter(line => !line.wave && (line.role === "task" || (line.role === "delegate"
      && line.data.status !== STATUS.QUEUED && line.data.status !== STATUS.ENDED))).map(function (line) {
      const from = retryFrom(state, line);
      return Object.assign({ key: line.key, char: characterId(line.cli), act: lineAct(line),
        rework: line.role === "task" && !!line.request && REWORK_MODES.includes(line.request.retry_mode) }, from ? { from } : {});
    }).concat(shared ? [] : callers.filter(c => !own.includes(c)).map(c => ({
      key: c.key, char: characterId(c.cli), act: c.act, rework: false, talk: true })));
    const ended = {};
    const requestById = new Map((state.requests || []).map(q => [q.id, q]));
    lines.filter(line => line.role === "delegate" && line.data.status === STATUS.ENDED)
      .forEach(function (line) { ended[line.key] = "waiting"; });
    items.forEach(item => (item.ended || []).forEach(function (done) {
      if (!ENDED_RESULTS[done.class]) return;
      const reqId = done.request_id || item.request_id;
      const req = requestById.get(reqId);
      const result = done.class === "done" && req && req.kind === "task" && req.wave_delegated && req.task_relay
        ? (common.isTerminalStatus(req.status) ? taskResult(state, req) : "waiting")
        : ENDED_RESULTS[done.class];
      ended["d:" + reqId + ":" + done.item_id] = result;
    }));
    (state.requests || []).filter(q => q.room_id === roomId && q.kind === "task" && common.isTerminalStatus(q.status))
      .forEach(function (q) { ended[taskKey(q)] = taskResult(state, q); });
    (state.messages || []).filter(msg => msg.room_id === roomId && msg.system_notice === true
      && msg.purpose === "delegation_result" && Array.isArray(msg.delegation_results)).forEach(function (msg) {
      msg.delegation_results.forEach(function (done) {
        if (done && ENDED_RESULTS[done.class]) ended["d:" + msg.request_id + ":" + done.id] = ENDED_RESULTS[done.class];
      });
    });
    const people = shared ? hubPeople(state, roomId, talks) : [];
    return Object.assign({ host, hostAct: own.length ? own[0].act : "", workers, ended, people },
      plan.openRoomPlan(state, roomId) ? { scene: true } : {});
  }

  function helperCount(state, roomId, request) {
    const item = (state.cli_runs || []).find(entry => entry.room_id === roomId && entry.request_id === request.id);
    if (!item || !(item.wave || (item.children || [])[0]?.wave)) return 1;
    return Math.max(1, itemLines(state, item).delegations.filter(delegationIsLive).length);
  }

  function petActivity(state, roomId) {
    const runs = (state.runs || []).filter(r => r.room_id === roomId && chat._runIsActive(r));
    const requests = (state.requests || []).filter(q => q.status === common.requestStatus.RUNNING && runs.some(r => r.id === q.run_id));
    const explicit = requests.some(q => typeof q.task_relay === "boolean");
    const helpers = explicit ? requests.filter(q => q.task_relay) : requests.slice(1);
    const count = explicit ? helpers.reduce((sum, q) => sum + helperCount(state, roomId, q), 0)
      : Math.max(0, (requests.length || runs.filter(r => r.status === common.requestStatus.RUNNING).length) - 1);
    const names = [...new Set(helpers.map(q => String(q.agent_id || "").split("(")[0].trim()).filter(Boolean))];
    const workingShown = statusLines(state, roomId).length > 0;
    const programShown = Boolean(chat.hasProgramStatus && chat.hasProgramStatus(state));
    return { running: workingShown, shown: workingShown || programShown, count, names };
  }

  function updateWorkingIndicatorLabel(state, roomId) {
    const statusBar = document.getElementById("ai-status-bar");
    const indicator = statusBar ? statusBar.querySelector(".working-indicator") : null;
    if (!indicator) return false;
    const lines = statusLines(state, roomId);
    const withRole = lines.length > 1;
    const rows = new Map();
    indicator.querySelectorAll(".working-line").forEach(row => {
      const key = row.getAttribute("data-line-key");
      if (!rows.has(key)) rows.set(key, row);
    });
    lines.forEach(function (line) {
      const row = rows.get(line.key);
      if (row) chat._fillWorkingRow(state, row, line, withRole);
    });
    return true;
  }

  function createWorkingIndicator(state, roomId) {
    const lines = statusLines(state, roomId);
    if (lines.length === 0) return null;
    const el = document.createElement("div");
    el.className = "working-indicator";
    el.setAttribute("role", "status");
    el.setAttribute("aria-live", "polite");
    chat._appendWorkingRows(el, state, lines);
    const timed = lines.some(line => chat._lineStart(line) !== null);
    function tick() {
      if (!el.isConnected) return;
      updateWorkingIndicatorLabel(common.getCurrentState() || state, roomId);
      setTimeout(tick, 1000);
    }
    if (timed) setTimeout(tick, 1000);
    return el;
  }

  chat._requestView = requestView;
  chat._statusLineLabel = lineLabelParts;
  chat.petActivity = petActivity;
  chat.petCrew = petCrew;
  chat.renderChatStatusBar = renderChatStatusBar;
  chat.updateToolActivity = updateToolActivity;
})();
