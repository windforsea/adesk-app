(function () {
  "use strict";

  const { common, texts, plan } = window.ADesk;
  const REPORT_TEXTS = texts.taskReport;

  function isTaskCompletionReport(msg) {
    return !msg.task_question && msg.purpose !== "assertion_judge"
      && msg.purpose !== "task_board" && msg.purpose !== "task_relay"
      && Boolean(msg.proposal_id || msg.plan_result || msg.details || msg.task_cost || msg.relay_error
        || Object.hasOwn(msg, "report_collapsed") || ["task", "task_report"].includes(msg.purpose));
  }

  function relayRunning(msg, state) {
    const proposalId = (msg.plan_result || {}).proposal_id || msg.proposal_id;
    return Boolean(proposalId && msg.run_id && ((state || {}).requests || []).some(r =>
      r.kind === "task_relay" && r.status === common.requestStatus.RUNNING && r.room_id === msg.room_id
      && r.proposal_id === proposalId && r.run_id === msg.run_id));
  }

  function taskResultRelay(message, state) {
    if (message.relay_error || !message.plan_result || message.task_question) return null;
    return (state.messages || []).find(m => !m.deleted_at && m.room_id === message.room_id
      && m.purpose === "task_relay" && m.task_report_id === message.id && m.text && m.text.trim()) || null;
  }

  function createCommitReport(msg) {
    const evidence = msg.evidence || {};
    const box = document.createElement("div");
    box.className = "task-commit-report";
    function section(key, label, items, render) {
      if (!items.length) return;
      box.appendChild(common.createCardSection(key, REPORT_TEXTS.count(label, items.length),
        common.createCardList(items.map(render)), { className: key.replaceAll("_", "-") }));
    }
    if (!isTaskCompletionReport(msg)) section("committed_files", REPORT_TEXTS.committedFiles, evidence.committed_files || [], path => path);
    section("preexisting_changes", REPORT_TEXTS.preexistingChanges, evidence.preexisting_changes || [], item => {
      if (!item.start_blob) return item.path + REPORT_TEXTS.noStartBlob;
      const quote = value => "'" + value.replaceAll("'", "''") + "'";
      return item.path + (evidence.commit
        ? REPORT_TEXTS.diffSinceStart + quote(item.start_blob) + " " + quote(evidence.commit + ":" + item.path)
        : REPORT_TEXTS.startContent + quote(item.start_blob) + REPORT_TEXTS.noCommit);
    });
    return box.children.length ? box : null;
  }

  plan.isTaskCompletionReport = isTaskCompletionReport;
  plan.relayRunning = relayRunning;
  plan.taskResultRelay = taskResultRelay;
  plan.createCommitReport = createCommitReport;
})();
