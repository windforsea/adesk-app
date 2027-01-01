(function () {
  "use strict";

  const { common, texts, chat } = window.ADesk;
  let resumePending = false;
  const cleanupPending = new Set();

  function runButton({ label, className, parent, method, args, isPending, setPending, blocked = false }) {
    const button = common.createNode(parent, "button", label, className);
    button.type = "button";
    button.disabled = isPending() || blocked;
    button.addEventListener("click", async function () {
      if (isPending()) return;
      setPending(true);
      button.disabled = true;
      try {
        await common.invokeBridge(method, ...args);
      } catch (error) {
        common.showInputError(error);
      } finally {
        setPending(false);
        button.disabled = false;
      }
    });
  }

  function createCleanupBars(state, roomId) {
    const runs = (state.runs || []).filter(r => r.room_id === roomId);
    if (runs.some(chat._runIsActive)) return [];
    const runIds = new Set(runs.map(r => r.id));
    const pending = (state.requests || []).filter(q => runIds.has(q.run_id)
      && ["unresolved", "unverified"].includes((q.process_owner || {}).cleanup_status));
    const targets = new Set(pending.map(q => q.run_id));
    return Array.from(targets, function (runId) {
      const items = pending.filter(q => q.run_id === runId);
      const reasons = items.map(function (q) {
        const owner = q.process_owner;
        const t = texts.cleanupBar;
        if (!owner.cleanup_error) return "";
        return owner.first_cleanup_error
          ? t.firstCause + owner.first_cleanup_error + t.recentCause + owner.cleanup_error
          : t.cause + owner.cleanup_error;
      }).filter(Boolean);
      const bar = document.createElement("div");
      bar.className = "cleanup-bar system-notice";
      bar.setAttribute("role", "status");
      const label = document.createElement("span");
      label.textContent = texts.cleanupBar.label;
      bar.appendChild(label);
      const mention = items.find(q => q.kind === "mention" && q.id);
      runButton({
        parent: bar, label: texts.cleanupBar.button, className: "btn btn-secondary btn-xs btn-cleanup-run",
        method: mention ? "stop_cli" : "stop_run", args: [mention ? mention.id : runId],
        isPending: () => cleanupPending.has(runId),
        setPending: value => value ? cleanupPending.add(runId) : cleanupPending.delete(runId),
        blocked: common.isBackendWaiting(),
      });
      if (reasons.length) {
        const reason = document.createElement("div");
        reason.className = "cleanup-reason";
        reason.textContent = reasons.join(" / ");
        bar.appendChild(reason);
      }
      return bar;
    });
  }

  function createResumeBar(state, roomId) {
    const room = common.findRoom(state, roomId);
    const roomRuns = (state.runs || []).filter(function (r) { return r.room_id === roomId; });
    const run = roomRuns[roomRuns.length - 1];
    if (!room || !run || run.kind === "task") return null;
    if (!common.isStoppedStatus(run.status) || run.stopped_by_user) return null;
    if (!(run.turn < run.max_turns)) return null;
    if ((state.messages || []).some(function (m) { return m.run_id === run.id && m.deleted_at; })) return null;
    const last = (state.messages || []).filter(function (m) { return m.room_id === roomId && !m.deleted_at; }).pop();
    if (!last || (last.run_id !== run.id && !(last.deliveries || []).some(function (d) { return d.run_id === run.id; }))) return null;
    const t = texts.resumeBar;
    const statusText = t.status[run.status];
    const el = document.createElement("div");
    el.className = "resume-bar system-notice";
    el.setAttribute("role", "status");
    const label = document.createElement("span");
    const names = [...new Set((run.participants || []).map(common.agentDisplayName))].join("·");
    label.textContent = (names ? names + " " + t.stopped : t.runStopped) + " · " + statusText + " " + t.turns(run.turn, run.max_turns);
    el.appendChild(label);
    runButton({
      parent: el, label: t.resume, className: "btn btn-primary btn-xs btn-resume-run",
      method: "resume_run", args: [run.id], isPending: () => resumePending,
      setPending: value => { resumePending = value; },
    });
    return el;
  }

  chat._createCleanupBars = createCleanupBars;
  chat._createResumeBar = createResumeBar;
})();
