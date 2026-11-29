(function () {
  "use strict";

  const { common, texts, chat, cli } = window.ADesk;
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
      request: null, detailId: null, itemId: null, activityItem: null, startedAt: "", summary: "", hasChildren: false }, fields);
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
        name: common.runnerName(item.model, item.ai), detailId, request: detailId ? findRequest(detailId) : null,
        activityItem: detailId ? "" : null, startedAt: merged ? item.relay_started_at : item.started_at,
        hasChildren: children.length > 0 }));
      lines.push(owner);
    }
    children.forEach(function (child, index) {
      const fields = Object.assign({}, shared, {
        name: common.runnerName(child.model, child.cli), itemId: child.item_id, summary: child.summary || "" });
      if (child.request_id) {
        const runId = findRequest(child.request_id).run_id || null;
        Object.assign(fields, { requestId: child.request_id, runId, run: findRun(runId) });
      }
      fields.key = "d:" + fields.requestId + ":" + child.item_id;
      if (merged && index === 0) {
        owner = statusLine(child, Object.assign(fields,
          { role: "task", request, detailId: requestId, activityItem: "", startedAt: item.started_at }));
        lines.push(owner);
      } else {
        delegations.push(statusLine(child, Object.assign(fields,
          { role: "delegate", detailId: fields.requestId, activityItem: child.item_id, owner })));
      }
    });
    return { lines, delegations };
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

  function lineActivity(line, status) {
    if (line.activityItem === null) return "";
    const entry = (toolActivities.get(line.detailId) || new Map()).get(line.activityItem);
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
    const working = activeRoom ? createWorkingIndicator(state, activeRoom.id) : null;
    statusBar.hidden = !working;
    if (working) statusBar.appendChild(working);
    syncStatusInset();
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
  }

  function petActivity(state, roomId) {
    const runs = (state.runs || []).filter(r => r.room_id === roomId && chat._runIsActive(r));
    const requests = (state.requests || []).filter(q => q.status === common.requestStatus.RUNNING && runs.some(r => r.id === q.run_id));
    const explicit = requests.some(q => typeof q.task_relay === "boolean");
    const helpers = explicit ? requests.filter(q => q.task_relay) : requests.slice(1);
    const count = explicit ? helpers.length : Math.max(0, (requests.length || runs.filter(r => r.status === common.requestStatus.RUNNING).length) - 1);
    const names = [...new Set(helpers.map(q => String(q.agent_id || "").split("(")[0].trim()).filter(Boolean))];
    const shown = statusLines(state, roomId).length > 0;
    return { running: shown, shown, count, names };
  }

  function updateWorkingIndicatorLabel(state, roomId) {
    const statusBar = document.getElementById("ai-status-bar");
    const indicator = statusBar ? statusBar.querySelector(".working-indicator") : null;
    if (!indicator) return false;
    const lines = statusLines(state, roomId);
    const withRole = lines.length > 1;
    lines.forEach(function (line) {
      const row = Array.from(indicator.querySelectorAll(".working-line")).find(r => r.getAttribute("data-line-key") === line.key);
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
  chat.renderChatStatusBar = renderChatStatusBar;
  chat.updateToolActivity = updateToolActivity;
})();
