(function () {
  "use strict";

  const { texts } = window.ADesk;

  texts.statusBar = {
    phases: { cleanup: "Cleaning up", command_wait: "Background wait", answering: "Answering" },
    interrupting: "Stopping",
    stopWaiting: "Paused · waiting for instruction",
    thinking: "Thinking",
    noteTools: ["Reading", "Search", "Finding", "Web search", "Web read"],
    api: "API",
    stop: "Stop",
    stepCancel: "Cancel step",
    roles: { chat: "Chat", relay: "Relay", task: "Implement", delegate: "Delegate" },
    delegationQueued: "Queued",
    delegationEnded: "Ended · waiting for result",
    wait: function (name, more) { return "Waiting " + name + (more ? " +" + more + " more" : ""); },
    stopCurrent: " · Stop only the current task",
    stopIcon: "×",
    stopTarget: function (role, name, action) { return [role, name, action].filter(Boolean).join(" "); },
    foldMore: function (count) { return "+" + count; },
    foldToggle: function (count, expanded) { return expanded ? "Collapse status rows" : "Expand " + count + " collapsed status rows"; },
    elapsed: function (seconds) { return Math.floor(seconds / 60) + " min " + seconds % 60 + " s"; }
  };

  texts.resumeBar = {
    status: { failed: "Failed", interrupted: "App restarted", cancelled: "Cancelled" },
    stopped: "Stopped",
    runStopped: "Run stopped",
    turns: function (turn, max) { return "(" + turn + "/" + max + " turns)"; },
    resume: "Resume"
  };

  texts.cleanupBar = {
    label: "Process cleanup check",
    button: "Check cleanup",
    firstCause: "First cause: ",
    recentCause: " · Latest: ",
    cause: "Cause: "
  };

  texts.delivery = {
    listLabel: "Delivery status by recipient",
    calls: { queued: "Queued", running: "Running", completed: "Completed", failed: "Failed",
      cancelled: "Cancelled", interrupted: "Interrupted" },
    scheduled: "Scheduled · ",
    sameTurn: "Delivered",
    nextTurn: "Handle next",
    queued: "Waiting to send",
    queuedFailed: "Delivery failed · waiting to send",
    reasons: { unsupported: "Input during a run is not supported", turn_boundary: "Turn is changing",
      no_active_turn: "No active turn", interrupt_pending: "Interrupt in progress", stopped_by_user: "Stopped by user",
      task_ended: "Task ended", stdin_closed: "Live input closed", process_ended: "Run ended" }
  };

  texts.control = {
    status: { ignored: "Instruction ignored", stopped: "Implementation stopped", format_error: "Instruction format error",
      processing: "Processing instruction", held: "Deliver at start", cancelled: "Held instruction cancelled", expired: "Not delivered" },
    cancel: "Cancel delivery"
  };

  texts.session = {
    reasons: { none: "No existing chat session", prompt_policy: "Chat prompt policy changed", pc: "Session from another PC",
      boundary: "Chat context reset", model: "Model changed", cwd: "Working folder changed",
      cursor: "No earlier chat position", discussion: "Discussion synthesis started", discussion_draft: "Discussion draft started", resume_failed: "Session resume failed",
      implementation_session_busy: "Implementation session in use" },
    newSession: "New session",
    newPrefix: "New session · ",
    estimated: "About "
  };

  texts.badges = {
    applicant: "Request: "
  };

  texts.messageActions = {
    selectHint: "Includes the selected messages as reference in the next send.",
    liveProgressNoQuote: "Progress reports of a running task are not saved, so you cannot quote them.",
    delete: "Delete message",
    copy: "Copy message",
    copyCode: "Copy code"
  };

  texts.planReference = {
    titlePrefix: "Plan: ",
    viewSource: "View plan"
  };

  texts.messageBoxes = {
    delegationClasses: { done: "Ended", boundary_violation: "Scope violation", run_error: "Run error",
      skipped: "Skipped", cancelled: "Cancelled", not_run: "Not run" },
    attempt: " · attempt ",
    processingErrors: "Processing errors:",
    executionError: "Run error:",
    markerValues: { "재개": "Resume instruction", "구현지시": "Implementation instruction", "구현중지": "Stop implementation", "위임중지": "Stop delegation", "허브전송": "Sent to shared room" },
    hubForwardPending: "Sends when connected",
    unverified: "Unverified items:",
    userChecks: "User checks",
    gitCheck: "Check Git"
  };

  texts.feed = {
    noRoomTitle: "No chat room selected",
    selectRoom: "Select a chat room.",
    roomFallback: "Chat room",
    emptyGuide: {
      title: "How to use",
      openCards: "Click the model name in the input box, or an empty spot on the AI bar below, to open the AI cards. Pick a model and thinking level on a card to save it.",
      pickAi: "Click an AI name on the AI bar to change which AI receives your message. When you send, the saved model answers.",
      mentions: "In a chat, you can call an AI with a mention:",
      mentionMany: "Mention several AIs in one message to call them at the same time.",
      mentionExamples: { Claude: ["claude", "clo"], Codex: ["codex", "cdx", "gpt"], Antigravity: ["agy", "antigravity"], Grok: ["grok"] }
    },
    startTitle: "Where do you want to start?",
    startCards: {
      openProject: { label: "Open a project folder", hint: "Choose a folder to work on with AI." },
      askComputer: { label: "Ask on this computer", hint: "Ask about your whole computer without a project." },
      connectAi: { label: "Connect an AI", hint: "Install and sign in to an AI CLI in Settings." }
    },
    startSettingsTip: "We recommend a quick look at Settings (the gear above the left list). It shows what ADesk can do. If the list is hidden, click the ADesk button at the top left.",
    starterPrompts: [
      "Explain in plain words what this project does.",
      "Tell me how to run this project.",
      "I will tell you what I want to build. Ask me what you need first."
    ],
    loadOlder: "Show earlier messages",
    loadingOlder: "Loading earlier messages...",
    archiveDivider: function (fileName) { return "Earlier file: " + fileName; },
    apiCredit: "API credit"
  };

  texts.notices = {
    delegationDone: function (count) { return count + " requested delegation(s) ended."; }
  };

  texts.progress = {
    deskLookups: function (count) { return "Desk lookups " + count; },
    denied: function (count) { return "Denied " + count; },
    deskPrefix: "Desk ",
    memoryWrites: function (count) { return "Memory writes " + count; }
  };

  texts.taskReport = {
    relayIncomplete: "✕ Incomplete result · relay answer",
    relayDone: "✓ Completion report · relay answer",
    stopped: "Run stopped",
    verified: "Done · verification passed",
    reported: "Completion report",
    relayChecking: "The relay AI is checking the result",
    boardFailed: "✕ Work board setup failed",
    boardDone: "✓ Work board ready",
    implemented: "Implementation done",
    commitFailed: " · commit failed",
    commitDone: " · committed",
    commitNone: " · no commit",
    relayFailed: " · relay failed",
    relayCompleted: " · relay done",
    relayStopped: " · relay stopped by user",
    openIssuesCount: function (count) { return " · " + count + " open issue(s)"; },
    count: function (label, count) { return label + " " + count; },
    mapAudit: { new_files: "New files without map rows", stale_rows: "Rows left for deleted files",
      unchanged_rows: "Rows possibly not updated", misplaced_rows: "Rows in the wrong section" },
    committedFiles: "Committed files",
    preexistingChanges: "Changes existed before start",
    planDone: "Plan done",
    checks: "Checks",
    noStartBlob: " — no start blob · cannot show differences",
    diffSinceStart: " — changes since start: git diff ",
    startContent: " — content at start: git show ",
    noCommit: " · no commit",
    details: { files: "Changed files and reasons", deviations: "Details that differ from the plan", open_issues: "Open issues" },
    rawText: "Full report text",
    rawTextLoading: "Loading the original text.",
    rawTextFailed: "Could not load the original text: ",
    commitErrorTitle: "Task done · commit failed",
    gitIdentityHint: 'In the project folder, set git config --local user.name "Name" and git config --local user.email "Email".',
    assertionChanges: function (count) { return "Existing test changes: " + count + " line(s)"; },
    assertionCheckNeeded: "Check test changes",
    assertionPreExisting: " · includes changes made before the task",
    assertionOmitted: function (count) { return count + " more line(s) omitted (check with git diff)"; },
    assertionCheckFailed: "Could not read test changes: "
  };

  texts.taskCost = {
    roles: { implement: "Implement", relay: "Relay", delegate: "Sub-delegation" },
    title: "Cost",
    total: "Total about $",
    unpriced: function (count) { return " + " + count + " without price"; },
    partlyUnknown: "Partly unknown",
    unknown: "Unknown",
    longContext: " · long context rate",
    cache: "Cache ",
    input: "Input ",
    output: "Output ",
    noPrice: "No price"
  };

  texts.sessionRecommendation = {
    discussionPrefix: "The discussion ended. The discussion added a lot of context. ",
    taskPrefix: "The task ended. ",
    ownerSuffix: ": ",
    autoReset: "Started a new session (automatic)",
    started: "Started a new session",
    button: "New session",
    suffix: " is recommended"
  };

  texts.chatJump = {
    label: "Go to latest message",
    labelNew: "New messages. Go to latest message"
  };

  texts.copyMenu = {
    failed: "Could not copy. Drag to select the text, then press Ctrl+C.",
    selection: "Copy selection",
    message: "Copy this message",
    quoteAdd: "Add to quotes",
    quoteRemove: "Remove from quotes"
  };

  texts.composer = {
    autoTips: { on: "Selects the run AI automatically and runs the next step when the usage conditions are met after a step ends.",
      off: "You decide the run AI and when to go to the next step. The app waits when the current step ends." },
    mentionPrefix: "This message: ",
    recipientTooltip: "Click to open or close the usage and model panel for each AI.",
    noAgent: "No AI",
    noAgentTooltip: "No AI is available.",
    planFallback: "Plan",
    quoteChip: function (total, other) { return "Checked quotes " + total + (other ? " · other rooms " + other : ""); },
    currentRoom: "This room",
    roomCount: function (title, count) { return title + " " + count; },
    sendModes: { perTarget: "Send per recipient", sameTurn: "Deliver now", nextTurn: "Handle next", afterRun: "Send after task", send: "Send" }
  };

  texts.quote = {
    deletedRoom: "Deleted room",
    projectPrefix: " · project: ",
    roomPrefix: " · room: ",
    header: "Selected earlier messages:"
  };

  texts.attachments = {
    preview: function (name) { return "View " + name; },
    openFile: function (name) { return "Open attached file " + name; },
    resized: " · resized",
    deleted: " (deleted)",
    receiving: " · receiving",
    failed: " · not received",
    remove: function (name) { return "Remove attachment " + name; },
    readFailed: "Could not read the attachment.",
    imageUnreadable: "Cannot read the image.",
    imageTooLarge: "The resized image is larger than 5 MB.",
    thumbTooLarge: "The thumbnail is larger than the size limit.",
    fileTooLarge: "Files must be 20 MB or smaller.",
    tooMany: "You can attach up to 10 files per message.",
    projectChanged: "The project changed. Select the attachments again.",
    uploading: "Uploading the image",
    uploadFailed: "Could not send the image."
  };

  texts.discussion = {
    noTopic: "Enter a discussion topic.",
    notEnoughAgents: "A discussion needs at least 2 installed and enabled AIs.",
    contextChanged: "The room or project changed. Open the discussion window again.",
    summary: function (count, calls) { return count + " participant(s) · " + calls + " call(s) in total"; },
    quoted: function (count) { return " · includes " + count + " checked message(s)"; },
    needTwo: " · select 2 or more",
    startFailed: "Could not start the discussion: "
  };

  texts.contextBudget = {
    chipLabel: function (agent, tokens) { return agent + " context " + tokens + " tokens"; },
    resetFailed: "Could not reset the context: ",
    total: function (agent, tokens) { return agent + " context total: " + tokens + " tokens"; },
    fields: { input_tokens: "Input", cache_read_tokens: "Cache read", output_tokens: "Output" },
    tokens: " tokens",
    notProvided: "Not provided",
    cacheWrite: "Cache write: ",
    clickToReset: "Click to reset",
    confirmReset: function (agent) { return "Reset the context of " + agent + "?"; }
  };

  texts.imageViewer = {
    label: function (name) { return "View image " + name; },
    close: "Close",
    expired: "The original expired · showing the thumbnail."
  };

  texts.gallery = {
    open: function (name) { return "View artifact " + name; },
    readFailed: "Read failed",
    more: function (count) { return "+" + count + " more"; },
    view: function (count) { return "Open viewer · " + count + (count === 1 ? " artifact" : " artifacts"); }
  };
})();
