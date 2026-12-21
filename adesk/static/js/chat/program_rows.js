(function () {
  "use strict";

  const { common, texts, chat, rooms } = window.ADesk;
  const VISIBLE_PROGRAM_ROWS = 3;
  const stopPending = new Set();
  const dismissedRequests = new Set();
  let programsFoldExpanded = false;

  const ACTIVE_PROGRAM_STATUSES = new Set(["starting", "running", "stopping", "stop_failed", "failed"]);
  const STOP_DISABLED_STATUSES = new Set(["stopping", "exited"]);

  function programTexts() {
    return texts.managedPrograms;
  }

  function validTime(value) {
    const parsed = Date.parse(value);
    return Number.isFinite(parsed) && parsed <= Date.now() ? parsed : null;
  }

  function pathBase(value) {
    const normalized = common.normalizePath(value);
    if (!normalized) return "";
    const parts = normalized.split("/");
    return parts[parts.length - 1] || normalized;
  }

  function normalizeProject(value) {
    return common.normalizePath(value).toLowerCase();
  }

  function projectChatsList() {
    if (!rooms || typeof rooms.projectChats !== "function") return [];
    const list = rooms.projectChats();
    return Array.isArray(list) ? list : [];
  }

  function originInfo(state, item) {
    const targetRoot = String(item.project_root || "");
    const targetRoomId = String(item.room_id || "");
    const currentRoot = common.projectRoot(state);
    const currentRoomId = String((state && state.active_room_id) || "");
    const sameProject = normalizeProject(targetRoot) === normalizeProject(currentRoot);
    const sameRoom = targetRoomId === currentRoomId;
    let projectName = "";
    let roomTitle = "";
    const entry = projectChatsList().find(function (cp) {
      return cp && normalizeProject(cp.project_root) === normalizeProject(targetRoot);
    });
    if (entry) {
      projectName = String(entry.project_name || "");
      const foundRoom = (entry.rooms || []).find(function (r) { return r && r.id === targetRoomId; });
      if (foundRoom) roomTitle = String(foundRoom.title || "");
    }
    if (!roomTitle && sameProject) {
      const localRoom = common.findRoom(state, targetRoomId);
      if (localRoom) roomTitle = String(localRoom.title || "");
    }
    if (!projectName) projectName = pathBase(targetRoot);
    if (!roomTitle) roomTitle = targetRoomId;
    return {
      sameProject: sameProject,
      sameRoom: sameRoom,
      projectName: projectName,
      roomTitle: roomTitle,
      label: sameProject && sameRoom ? "" : programTexts().otherProject(sameProject ? "" : projectName, roomTitle),
      fullLabel: programTexts().otherProject(projectName, roomTitle)
    };
  }

  function programName(item) {
    const raw = String(item.name || "").trim();
    if (raw) return raw;
    if (item.program && typeof item.program === "object") {
      const nested = String(item.program.name || "").trim();
      if (nested) return nested;
    }
    const exeName = pathBase(item.executable || "");
    if (exeName) return exeName;
    return String(item.request_id || item.file || item.id || "");
  }

  function buildDetailTooltip(state, item, extraLines) {
    const t = programTexts().tooltip;
    const origin = originInfo(state, item);
    const lines = [];
    if (origin.fullLabel) lines.push(t.origin + ": " + origin.fullLabel);
    if (item.purpose) lines.push(t.purpose + ": " + item.purpose);
    const exe = item.executable || (item.program && item.program.executable) || "";
    if (exe) lines.push(t.executable + ": " + exe);
    const args = Array.isArray(item.args) ? item.args : (item.program && Array.isArray(item.program.args) ? item.program.args : []);
    if (args.length) lines.push(t.args + ": " + args.join(" "));
    const cwd = item.cwd || (item.program && item.program.cwd) || "";
    if (cwd) lines.push(t.cwd + ": " + cwd);
    const pid = item.pid !== undefined && item.pid !== null ? item.pid : (item.program ? item.program.pid : null);
    if (pid !== undefined && pid !== null) lines.push(t.pid + ": " + pid);
    if (item.error) lines.push(t.error + ": " + item.error);
    if (item.response_save_error) lines.push(t.responseError + ": " + item.response_save_error);
    (extraLines || []).forEach(function (line) {
      if (line) lines.push(line);
    });
    return lines.join("\n");
  }

  function programDotClass(status) {
    if (status === "running") return "status-running";
    if (status === "starting") return "status-queued";
    if (status === "stopping") return "status-cleanup";
    return "status-program-error";
  }

  function programStatusText(status) {
    const statuses = programTexts().statuses;
    return Object.prototype.hasOwnProperty.call(statuses, status) ? statuses[status] : statuses.running;
  }

  function stopDisabled(program) {
    return STOP_DISABLED_STATUSES.has(program.status) || stopPending.has(program.id) || common.isBackendWaiting();
  }

  function stopLabel(program) {
    const t = programTexts();
    const action = program.status === "stopping" || stopPending.has(program.id) ? t.stopping : t.stop;
    return t.stopTarget(programName(program), action);
  }

  function createProgramDot(program) {
    const dot = document.createElement("span");
    const statusText = programStatusText(program.status);
    const tip = programName(program) + " · " + statusText;
    dot.className = "cli-status-dot " + programDotClass(program.status);
    dot.setAttribute("data-status", program.status || "running");
    dot.setAttribute("data-tooltip", tip);
    dot.setAttribute("aria-label", tip);
    return dot;
  }

  function updateProgramElapsed(row, program) {
    const elapsed = row.querySelector(".program-elapsed");
    if (!elapsed) return;
    const start = validTime(program.started_at);
    elapsed.textContent = start === null ? "" : texts.statusBar.elapsed(Math.floor((Date.now() - start) / 1000));
    elapsed.hidden = !elapsed.textContent;
  }

  async function stopManagedProgram(programId) {
    try {
      const res = await common.invokeBridge("stop_managed_program", programId);
      if (res && res.ok === false) {
        common.showInputError(res.error || programTexts().stopFailed);
        return false;
      }
      return true;
    } catch (err) {
      common.showInputError((err && err.message) ? err.message : String(err));
      return false;
    }
  }

  function createStopButton(program) {
    const t = programTexts();
    const button = document.createElement("button");
    button.type = "button";
    button.className = "btn btn-icon btn-xs program-stop";
    button.textContent = t.stopIcon;
    const target = stopLabel(program);
    button.setAttribute("aria-label", target);
    button.setAttribute("data-tooltip", target);
    button.setAttribute("data-program-id", program.id);
    button.disabled = stopDisabled(program);
    button.addEventListener("click", function () {
      if (stopPending.has(program.id)) return;
      stopPending.add(program.id);
      button.disabled = true;
      stopManagedProgram(program.id).then(function (ok) {
        stopPending.delete(program.id);
        if (ok === false && button.isConnected !== false) {
          const fresh = (common.getCurrentState() && common.getCurrentState().managed_programs || [])
            .find(function (p) { return p && p.id === program.id; }) || program;
          button.disabled = stopDisabled(fresh);
          const nextLabel = stopLabel(fresh);
          button.setAttribute("aria-label", nextLabel);
          button.setAttribute("data-tooltip", nextLabel);
        }
      });
    });
    return button;
  }

  function createProgramRow(state, program) {
    const t = programTexts();
    const row = document.createElement("div");
    row.className = "program-line";
    row.setAttribute("data-program-id", program.id);
    row.setAttribute("data-program-status", program.status || "running");

    const main = document.createElement("span");
    main.className = "program-main";
    main.appendChild(createProgramDot(program));

    const label = document.createElement("span");
    label.className = "program-label";
    const name = programName(program);
    const statusText = programStatusText(program.status);
    const summary = t.role + " · " + name + " " + statusText + (program.error ? " · " + program.error : "");
    label.textContent = summary;
    const detail = buildDetailTooltip(state, program);
    label.setAttribute("data-overflow-tooltip", detail ? summary + "\n" + detail : summary);
    main.appendChild(label);

    const origin = originInfo(state, program);
    if (origin.label) {
      const originBadge = document.createElement("span");
      originBadge.className = "program-origin";
      originBadge.textContent = origin.label;
      originBadge.setAttribute("data-tooltip", origin.fullLabel);
      main.appendChild(originBadge);
    }

    const side = document.createElement("span");
    side.className = "program-side";
    const elapsed = document.createElement("span");
    elapsed.className = "program-elapsed";
    side.appendChild(elapsed);
    side.appendChild(createStopButton(program));

    row.appendChild(main);
    row.appendChild(side);
    updateProgramElapsed(row, program);
    return row;
  }

  function requestNoticeKey(req) {
    return [
      req.call_id || "",
      req.file || "",
      req.request_id || "",
      req.processed_at || "",
      req.status || "",
      req.response_saved === false ? "unsaved" : "saved",
      req.response_save_error || ""
    ].join("|");
  }

  function classifyRequest(req) {
    if (!req || typeof req !== "object") return null;
    const responseFailed = req.response_saved === false || Boolean(req.response_save_error);
    const status = String(req.status || "");
    if (!responseFailed && status === "started") return null;
    const kinds = programTexts().requestKinds;
    if (responseFailed) {
      const baseKind = status && status !== "started" && Object.prototype.hasOwnProperty.call(kinds, status)
        ? kinds[status] + " · " + programTexts().responseSaveFailedSuffix
        : kinds.response_save_failed;
      return { kind: "response_save_failed", label: baseKind, rawStatus: status };
    }
    if (Object.prototype.hasOwnProperty.call(kinds, status)) {
      return { kind: status, label: kinds[status], rawStatus: status };
    }
    return { kind: "failed", label: kinds.failed, rawStatus: status };
  }

  function noticeDetailText(req, classified) {
    const parts = [];
    if (classified.kind === "duplicate" && req.reused) parts.push(programTexts().reusedLabel);
    if (req.response_save_error) parts.push(req.response_save_error);
    if (req.error) parts.push(req.error);
    return parts.join(" · ");
  }

  function createRequestNoticeRow(state, req, classified) {
    const t = programTexts();
    const key = requestNoticeKey(req);
    const row = document.createElement("div");
    row.className = "program-notice-line";
    row.setAttribute("data-request-key", key);
    row.setAttribute("data-request-status", classified.kind);
    if (classified.rawStatus) row.setAttribute("data-request-raw-status", classified.rawStatus);

    const main = document.createElement("span");
    main.className = "program-main";

    const dot = document.createElement("span");
    const isWarn = classified.kind === "duplicate" || classified.kind === "invalid"
      || classified.kind === "expired" || classified.kind === "cancelled";
    dot.className = "cli-status-dot " + (isWarn ? "status-queued" : "status-program-error");
    dot.setAttribute("data-status", classified.kind);
    dot.setAttribute("aria-label", classified.label);
    dot.setAttribute("data-tooltip", classified.label);
    main.appendChild(dot);

    const kindBadge = document.createElement("span");
    kindBadge.className = "program-kind";
    kindBadge.textContent = classified.label;
    main.appendChild(kindBadge);

    const label = document.createElement("span");
    label.className = "program-label";
    const name = programName(req);
    const detailText = noticeDetailText(req, classified);
    const summary = name + (detailText ? " · " + detailText : "");
    label.textContent = summary;
    const tooltip = buildDetailTooltip(state, req);
    label.setAttribute("data-overflow-tooltip", tooltip ? classified.label + " · " + summary + "\n" + tooltip : classified.label + " · " + summary);
    main.appendChild(label);

    const origin = originInfo(state, req);
    if (origin.label) {
      const originBadge = document.createElement("span");
      originBadge.className = "program-origin";
      originBadge.textContent = origin.label;
      originBadge.setAttribute("data-tooltip", origin.fullLabel);
      main.appendChild(originBadge);
    }

    const side = document.createElement("span");
    side.className = "program-side";
    const dismiss = document.createElement("button");
    dismiss.type = "button";
    dismiss.className = "btn btn-icon btn-xs program-notice-dismiss";
    dismiss.textContent = t.stopIcon;
    const dismissText = t.dismissLabel(classified.label, name);
    dismiss.setAttribute("aria-label", dismissText);
    dismiss.setAttribute("data-tooltip", dismissText);
    dismiss.addEventListener("click", function () {
      dismissedRequests.add(key);
      const current = common.getCurrentState() || state;
      chat.renderChatStatusBar(current, common.activeRoom(current));
    });
    side.appendChild(dismiss);

    row.appendChild(main);
    row.appendChild(side);
    return row;
  }

  function applyProgramFold(container, foldedRows) {
    const tab = container.querySelector(".program-fold");
    foldedRows.forEach(function (row) { row.hidden = !programsFoldExpanded; });
    if (!tab) return;
    tab.setAttribute("aria-expanded", String(programsFoldExpanded));
    tab.setAttribute("aria-label", programTexts().foldToggle(foldedRows.length, programsFoldExpanded));
  }

  function createProgramFoldTab(container, foldedRows, count) {
    const tab = document.createElement("button");
    tab.type = "button";
    tab.className = "btn btn-xs program-fold collapse-chevron";
    tab.textContent = programTexts().foldMore(count);
    tab.addEventListener("click", function () {
      programsFoldExpanded = !programsFoldExpanded;
      applyProgramFold(container, foldedRows);
    });
    return tab;
  }

  function visiblePrograms(state) {
    const list = state && Array.isArray(state.managed_programs) ? state.managed_programs : [];
    return list.filter(function (item) {
      return item && typeof item === "object" && item.id && ACTIVE_PROGRAM_STATUSES.has(item.status || "running");
    });
  }

  function visibleRequestNotices(state) {
    const list = state && Array.isArray(state.managed_program_requests) ? state.managed_program_requests : [];
    const notices = [];
    for (let index = list.length - 1; index >= 0; index -= 1) {
      const req = list[index];
      const classified = classifyRequest(req);
      if (!classified) continue;
      if (dismissedRequests.has(requestNoticeKey(req))) continue;
      notices.push({ req: req, classified: classified });
    }
    return notices;
  }

  function createProgramIndicator(state) {
    const programs = visiblePrograms(state);
    const notices = visibleRequestNotices(state);
    if (!programs.length && !notices.length) {
      programsFoldExpanded = false;
      return null;
    }

    const container = document.createElement("div");
    container.className = "program-indicator";
    container.setAttribute("role", "status");
    container.setAttribute("aria-live", "polite");

    const entries = [];
    programs.forEach(function (program) {
      entries.push({ type: "program", data: program });
    });
    notices.forEach(function (notice) {
      entries.push({ type: "notice", data: notice });
    });

    const foldedRows = [];
    const hiddenCount = Math.max(0, entries.length - VISIBLE_PROGRAM_ROWS);
    if (!hiddenCount) programsFoldExpanded = false;
    else container.appendChild(createProgramFoldTab(container, foldedRows, hiddenCount));

    entries.forEach(function (entry, index) {
      const row = entry.type === "program"
        ? createProgramRow(state, entry.data)
        : createRequestNoticeRow(state, entry.data.req, entry.data.classified);
      if (index >= VISIBLE_PROGRAM_ROWS) foldedRows.push(row);
      container.appendChild(row);
    });
    applyProgramFold(container, foldedRows);

    const timed = programs.some(function (program) { return validTime(program.started_at) !== null; });
    function tick() {
      if (!container.isConnected) return;
      const current = common.getCurrentState() || state;
      const byId = new Map(visiblePrograms(current).map(function (p) { return [p.id, p]; }));
      Array.from(container.querySelectorAll(".program-line")).forEach(function (row) {
        const program = byId.get(row.getAttribute("data-program-id"));
        if (program) updateProgramElapsed(row, program);
      });
      setTimeout(tick, 1000);
    }
    if (timed) setTimeout(tick, 1000);

    return container;
  }

  function hasProgramStatus(state) {
    return visiblePrograms(state).length > 0 || visibleRequestNotices(state).length > 0;
  }

  function resetDismissedProgramNotices() {
    dismissedRequests.clear();
  }

  chat.createProgramIndicator = createProgramIndicator;
  chat.hasProgramStatus = hasProgramStatus;
  chat.stopManagedProgram = stopManagedProgram;
  chat.resetDismissedProgramNotices = resetDismissedProgramNotices;
})();
