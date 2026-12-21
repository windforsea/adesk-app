(function () {
  "use strict";

  const { common, texts, plan, chat } = window.ADesk;
  const TEXTS = texts.taskReport, COST = texts.taskCost;
  const LEGACY_DELEGATE_ROLES = ["위임", "하위 위임"];
  const RECORDED_DEFAULT_WORKER = "사용자";

  chat._messageHumanKind = function (msg, worker, state) {
    if (msg.remote) return msg.remote.kind === "human" ? "other" : null;
    const settings = (state || {}).settings || {};
    const names = [worker, RECORDED_DEFAULT_WORKER, settings.operator_name, settings.worker].filter(Boolean);
    if (names.includes(msg.sender) || (msg.sender === "human" && names.includes(msg.name))) return "self";
    return msg.sender === "human" && typeof msg.name === "string" && msg.name.trim() ? "other" : null;
  };
  chat._withoutSessionMark = function (text) {
    return String(text || "").replace(/^[ \t]*\[세션권고\][ \t]*\r?$(?:\n)?/gm, "").trim();
  };
  chat.createReportOutcome = function (msg, state) {
    if (msg.task_question && !plan.relayRunning(msg, state)) return null;
    if (msg.purpose === "task_relay") {
      const report = ((state || {}).messages || []).find(m => m.id === msg.task_report_id
        && m.room_id === msg.room_id && !m.deleted_at);
      const kind = (report?.task_question || {}).kind;
      const stopped = !report || Boolean(kind) || common.isStoppedStatus(report.status) || report.status === "error"
        || Boolean(report.exhaustion || report.execution_error);
      const heading = common.createNode(null, "div", null, "task-report-heading");
      common.createNode(heading, "div", stopped ? TEXTS.relayIncomplete : TEXTS.relayDone,
        "task-report-outcome " + (stopped ? "is-stopped" : "is-ok"));
      return heading;
    }
    if (!msg.plan_result && !msg.task_cost && !plan.isTaskCompletionReport(msg) && !Object.hasOwn(msg, "report_collapsed")
        && !["task", "task_report", "task_relay"].includes(msg.purpose)) return null;
    const stopped = common.isStoppedStatus(msg.status) || msg.status === "error"
      || Boolean(msg.exhaustion || msg.execution_error);
    const checks = (msg.evidence || {}).checks || [];
    const verified = checks.length > 0 && checks.every(check => check.passed === true)
      && !((msg.evidence || {}).unverified || []).length;
    const heading = common.createNode(null, "div", null, "task-report-heading");
    const brief = msg.has_raw_text || msg.report_collapsed === true ? chat._withoutSessionMark(msg.summary)
      .split(/\r?\n/).map(part => part.trim()).filter(Boolean).join("\n") : null;
    const label = (stopped ? "✕ " : "✓ ") + (brief || (stopped ? TEXTS.stopped : verified ? TEXTS.verified : TEXTS.reported));
    const line = common.createNode(msg.task_question ? null : heading, "div", label,
      "task-report-outcome " + (stopped ? "is-stopped" : "is-ok"));
    const proposal = msg.plan_result
      && ((state || {}).proposals || []).find(item => item.id === msg.plan_result.proposal_id);
    if (proposal && (proposal.plan_lifecycle || {}).state === "completed" && msg.run_id && msg.run_id === proposal.run_id) {
      common.createNode(line, "span", TEXTS.planDone, "task-report-plan-done");
    }
    if (plan.relayRunning(msg, state)) {
      const progress = common.createNode(heading, "p", TEXTS.relayChecking, "task-question-progress");
      progress.setAttribute("role", "status");
    }
    if (msg.purpose === "task_board") {
      line.textContent = stopped ? TEXTS.boardFailed : TEXTS.boardDone;
      return heading;
    }
    if (plan.isTaskCompletionReport(msg)) {
      const gallery = chat.createImageGallery((msg.evidence || {}).changed_files || []);
      if (gallery) heading.appendChild(gallery);
      return heading;
    }
    const evidence = msg.evidence || {};
    const audit = TEXTS.mapAudit;
    const status = (stopped ? TEXTS.stopped : TEXTS.implemented)
      + (evidence.commit_error ? TEXTS.commitFailed : evidence.commit ? TEXTS.commitDone : TEXTS.commitNone)
      + (msg.relay_error ? TEXTS.relayFailed : msg.relay_stopped ? TEXTS.relayStopped
        : msg.relay_request_id ? TEXTS.relayCompleted : "")
      + TEXTS.openIssuesCount(((msg.details || {}).open_issues || []).length)
      + (msg.map_audit ? ["new_files", "stale_rows", "misplaced_rows", "unchanged_rows"]
        .map(key => " · " + TEXTS.count(audit[key], (msg.map_audit[key] || []).length)).join("") : "");
    common.createNode(heading, "div", status, "task-report-status");
    const commitReport = plan.createCommitReport(msg);
    if (commitReport) heading.appendChild(commitReport);
    if (msg.board_warning) {
      const warning = common.createNoticeBox("warning", "", msg.board_warning);
      warning.classList.add("task-report-board-warning");
      heading.appendChild(warning);
    }
    const mapAudit = msg.map_audit || {};
    for (const key of ["new_files", "stale_rows"]) {
      const paths = mapAudit[key] || [];
      if (!paths.length) continue;
      const warning = common.createNoticeBox("warning", TEXTS.count(TEXTS.mapAudit[key], paths.length), paths);
      warning.classList.add("task-report-map-warning");
      warning.setAttribute("role", "status");
      heading.appendChild(warning);
    }
    return heading;
  };

  function changedFileRows(msg) {
    const notes = new Map(((msg.details || {}).files || []).filter(item => item && item.path).map(item => [item.path, item.summary]));
    return ((msg.evidence || {}).changed_files || []).map(path => notes.get(path) ? path + ": " + notes.get(path) : path);
  }

  const rawTexts = new Map();
  let rawTextsRoot = "";
  function rawTextCache() {
    const root = common.projectRoot();
    if (rawTextsRoot !== root) { rawTexts.clear(); rawTextsRoot = root; }
    return rawTexts;
  }

  function fillRawText(raw, text, messageId) {
    const state = raw.getAttribute("data-raw-state");
    if (state === "loaded" || state === "loading") return;
    const cache = rawTextCache();
    if (cache.has(messageId)) {
      text.textContent = cache.get(messageId);
      raw.setAttribute("data-raw-state", "loaded");
      return;
    }
    const root = rawTextsRoot;
    raw.setAttribute("data-raw-state", "loading");
    text.textContent = TEXTS.rawTextLoading;
    common.invokeBridge("get_message_raw_text", messageId).then(function (result) {
      const rawText = (result && result.raw_text) || "";
      if (common.projectRoot() === root) rawTextCache().set(messageId, rawText);
      text.textContent = rawText;
      raw.setAttribute("data-raw-state", "loaded");
    }, function (error) {
      text.textContent = TEXTS.rawTextFailed + ((error && error.message) || error);
      raw.removeAttribute("data-raw-state");
    });
  }

  function createReportSection(key, label, items) {
    return common.createCardSection(key, TEXTS.count(label, items.length), common.createCardList(items));
  }

  function createTaskReportOriginal(msg) {
    const original = document.createElement("div");
    original.className = "task-report-sections";
    if (msg.details) {
      const details = document.createElement("div");
      details.className = "task-report-details";
      for (const [key, label] of Object.entries(TEXTS.details)) {
        const items = key === "files" ? changedFileRows(msg) : msg.details[key] || [];
        if (items.length) details.appendChild(createReportSection(key, label, items));
      }
      const checks = ((msg.evidence || {}).checks || [])
        .filter(check => check.passed === true || !plan.usesResultWarnings(msg));
      if (checks.length) details.appendChild(createReportSection("checks", TEXTS.checks, checks.map(check =>
        (check.passed === true ? "✓ " : "✕ ") + check.name
        + (check.detail && check.detail !== check.name ? ": " + check.detail : ""))));
      if (details.children.length) original.appendChild(details);
    }
    if (msg.map_audit) {
      const audit = document.createElement("section");
      audit.className = "task-report-map-audit";
      for (const [key, label] of Object.entries(TEXTS.mapAudit)) {
        const files = Array.isArray(msg.map_audit[key]) ? msg.map_audit[key] : [];
        if (!files.length) continue;
        const paths = files.map(item => key === "unchanged_rows"
          ? item.path + " (+" + item.added + "/-" + item.deleted + ")" : key === "misplaced_rows"
            ? item.path + " (## " + item.section + ")" : item);
        audit.appendChild(createReportSection(key, label, paths));
      }
      if (audit.children.length) original.appendChild(audit);
    }
    if (msg.has_raw_text && !msg.details) {
      const text = document.createElement("pre");
      const raw = common.createCardSection("raw", TEXTS.rawText, text, { className: "task-report-raw" });
      raw.addEventListener("toggle", function () { if (raw.open) fillRawText(raw, text, msg.id); });
      if (raw.open) fillRawText(raw, text, msg.id);
      original.appendChild(raw);
    }
    return original;
  }

  function createCommitError(text) {
    const box = common.createNoticeBox("error", TEXTS.commitErrorTitle, text);
    box.classList.add("message-commit-error", "message-unverified-box");
    if (/identity unknown|unable to auto-detect email|empty ident|user\.name|user\.email/i.test(text)) {
      const hint = document.createElement("div");
      hint.textContent = TEXTS.gitIdentityHint;
      box.appendChild(hint);
    }
    return box;
  }

  chat._createCommitError = createCommitError;

  chat.createAssertionWarning = function (evidence) {
    evidence = evidence || {};
    const items = evidence.assertion_changes || [];
    const omitted = evidence.assertion_changes_truncated || 0;
    if (!items.length && !omitted && !evidence.assertion_check_error) return null;
    const title = items.length || omitted ? TEXTS.assertionChanges(items.length + omitted)
      : TEXTS.assertionCheckNeeded;
    const rows = items.map(item => item.sign + " " + item.path + ":" + item.line + " " + item.text
      + (item.pre_existing ? TEXTS.assertionPreExisting : ""));
    if (omitted) rows.push(TEXTS.assertionOmitted(omitted));
    if (evidence.assertion_check_error) rows.push(TEXTS.assertionCheckFailed + evidence.assertion_check_error);
    return common.createCardSection("assertion_changes", title, common.createCardList(rows),
      { tone: "warning", className: "message-assertion-warning" });
  };

  function createTaskCost(cost, relayCost, relayExpected) {
    const rows = ((cost || {}).rows || []).map(r => ({ ...r,
      role: r.role === "delegate" || LEGACY_DELEGATE_ROLES.includes(r.role) ? "delegate" : "implement" }))
      .concat(((relayCost || {}).rows || []).map(r => ({ ...r, role: "relay" })));
    const unknownRelay = relayExpected && !((relayCost || {}).rows || []).length;
    cost = { rows, total: { usd: rows.reduce((sum, r) => sum + (r.usd || 0), 0), unpriced: rows.filter(r => r.usd == null).length } };
    const heading = common.createNode(null, "span", null, "task-cost-heading");
    common.createNode(heading, "span", COST.title);
    const total = !rows.length && unknownRelay ? COST.unknown : COST.total + cost.total.usd.toFixed(5) +
      (cost.total.unpriced ? COST.unpriced(cost.total.unpriced) : "") + (unknownRelay ? " · " + COST.partlyUnknown : "");
    common.createNode(heading, "span", total, "task-cost-total");
    const details = common.createNode(null, "div", null, "task-cost-details");
    cost.rows.forEach(function (row) {
      const line = common.createNode(details, "div", null, "task-cost-row");
      const name = common.createNode(line, "span", null, "task-cost-model");
      common.createNode(name, "span", COST.roles[row.role] + " · " + (common.shortModelName(row.model) || row.model) + (row.effort ? " " + row.effort : ""));
      const flags = (row.flags || []).map(flag => flag === "장문 적용" ? "long_context" : flag);
      if (flags.includes("long_context")) {
        common.createNode(name, "small", COST.longContext, "task-cost-long-context");
      }
      const amount = COST.cache + common.formatTokensK(row.cache_read) + " · " + COST.input + common.formatTokensK(row.input)
        + " · " + COST.output + common.formatTokensK(row.output) + " · " + (row.usd == null ? COST.noPrice : "$" + row.usd.toFixed(2));
      common.createNode(line, "span", amount, "task-cost-amount");
    });
    return common.createCardSection("cost", heading, details, { className: "message-task-cost" });
  }

  chat._createTaskCost = createTaskCost;
  chat._createTaskReportOriginal = createTaskReportOriginal;
})();
