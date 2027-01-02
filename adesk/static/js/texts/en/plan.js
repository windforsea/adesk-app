(function () {
  "use strict";

  const { texts } = window.ADesk;

  texts.resultCards = {
    stepUsagePending: "Checking AI usage. You can choose an executor when the check finishes.",
    resultAction: "Check result",
    planChangedReason: "Plan changed after approval",
    gitWarning: "Git warning: ",
    stoppedStatus: "Run stopped · ",
    checkStates: { passed: "Reported passed", failed: "Reported failed", notRun: "Not run" },
    preexistingWarning: "Existing failure warning: ",
    relayFailed: "Relay failed: ",
    relaySwitch: "Change relay AI",
    relaySwitchTitle: "Change relay AI",
    relaySwitchHint: "Choose the AI, model, and effort level to take over the relay.",
    relaySwitchConfirm: "Switch and relay again",
    relaySwitchEmpty: "No other installed AI candidates are available.",
    relayResetAt: function (time) { return " · Resets at: " + time; },
    relayResetUnknown: " · Reset time unknown",
    stepIncomplete: function (numbers) { return (numbers.length > 1 ? "Steps " : "Step ") + numbers.join("·") + " incomplete · "; },
    stepReportHint: "Check the step report.",
    progressReportError: " · progress report error: ",
    nextStep: function (number) { return "Next step " + number + " · "; },
    nextWave: function (numbers) { return "Next steps " + numbers + " run together"; },
    chooseSteps: "Choose steps to run",
    proceed: "Run next steps",
    chooseExecutor: "Choose executor",
    redo: "Redo",
    forceAccept: "Force accept",
    accept: "Accept plan",
    relayCheckingRejection: "The relay AI is checking the rejection reason",
    relayOrganizing: "The relay AI is reviewing the question",
    commitFailedDone: "Done · commit failed",
    incompleteResult: "Incomplete result",
    answered: "Answer delivered",
    autoProcessing: "Processing automatically",
    relayCheck: " · relay check",
    stoppedWaiting: "Stopped run · waiting to resume",
    questionWaiting: "Waiting for answer",
    previousQuestion: "Previous question",
    rejectionReason: "Rejection reason",
    changedFiles: "Files changed so far: "
  };

  texts.retryDialog = {
    label: "Confirm redo",
    close: "Close",
    escalateResume: "Raise effort and continue",
    escalateNew: "Raise effort and start over",
    escalateLevel: function (level) { return "Recommended one difficulty higher (" + level + ")"; },
    previousSession: "Existing session",
    instructionHint: "Sends the instruction in the input box too. If it is empty, the run uses the previous failure details.",
    instructionLabel: "Redo instruction",
    instructionPlaceholder: "Enter an instruction (empty uses the previous failure details)",
    customRun: "Custom run"
  };

  texts.proposals = {
    benchFailed: "Could not read the bench table",
    confirmDirect: "Confirm (autonomous)",
    confirmFirst: "Confirm (automatic 1st-choice relay)",
    direct: "Autonomous",
    directTooltip: "Lets the AI handle it on its own.",
    customApprove: "Custom approval",
    noCandidate: " · no candidate",
    applicantFallback: "Requesting AI",
    remainingStaging: "These files are already staged. The task commit will be put on hold if they remain staged.",
    otherAttempts: count => `This run overlaps with unfinished changes in ${count} ${count === 1 ? "file" : "files"}. Existing changes will be kept.`,
    planFallback: "Plan",
    awaitingBadge: "Awaiting approval",
    expand: "Expand",
    collapse: "Collapse",
    record: {
      pending: title => "Plan \"" + title + "\" awaiting approval",
      approved: title => "✓ Plan \"" + title + "\" approved",
      rejected: title => "Plan \"" + title + "\" request cancelled",
      superseded: title => "Plan \"" + title + "\" revised",
      cancelled: title => "Plan \"" + title + "\" cancelled"
    },
    targetStep: "Current target step: ",
    stepWork: "What it does",
    stepAcceptance: "When done",
    executor: "Implementation AI: ",
    requestedStep: "Step to work on: ",
    openPlan: "View plan",
    pathCheckTitle: "Files to change need a check · ",
    pathNewTitle: count => "New files to create: " + count,
    pathSources: { git: "Git spelling first", files: "Actual files and folders" },
    pathStates: { new: "New candidate", case_mismatch: "Letter case must be fixed",
      ambiguous: "Several candidates · must be fixed", unknown: "Cannot confirm" },
    pathCandidates: " · actual candidates: ",
    pathBlocked: "A revision with the exact paths and work types is necessary. The app does not change the approved scope automatically."
  };

  texts.taskWait = {
    chatDisabled: function (agent) { return "Chat with the requesting AI (" + agent + ") is off, so the answer cannot be delivered"; },
    unknownAgent: "Unknown",
    replyGuide: function (name, model) {
      return "Recipient: " + name + (model ? " · " + model : "") + ". Select " + (model ? "that card and model" : "that card")
        + " in the chat box below and answer. When you agree, the requesting AI continues with [재개]";
    }
  };

  texts.blackboard = {
    unpushedCount: count => `Unpushed ${count}`,
    toggleTitle: "Click to open or close the progress board. Drag left or right to change the width.",
    steps: { verified: "Done", user_accepted: "User accepted", running: "In progress",
      verification_pending: "Unverified", question: "Waiting for answer", interrupted: "Blocked",
      verification_failed: "Verification failed", pending: "Pending", skipped: "Skipped" },
    closeTitle: "Closes this plan. The plan file and changed files stay as they are.",
    closeLockedTitle: "You cannot close the plan during a run. Stop the run first.",
    lockReason: "Approved task running",
    closeLabel: "Close plan · ",
    emptySection: "Empty for now",
    noAiLayer: "No confirmed AI layer.",
    planFileCleanup: "Plan file cleanup necessary",
    defaultPlan: "Plan",
    retryCleanup: "Retry file cleanup"
  };

  texts.planCards = {
    discardNotEnded: "Stop the run and confirm the lock is released, then close the plan.",
    uncommittedError: "\nCould not check uncommitted changes: ",
    uncommittedFiles: function (count) { return "\n" + count + " file(s) changed by this plan's runs stay uncommitted:\n"; },
    moreFiles: function (count) { return "\n+" + count + " more"; },
    filePrefix: "File: ",
    fileMissing: "Not created",
    closeConfirm: "Closes this plan. The plan file and changed files stay as they are without deletion or revert. You cannot continue a closed plan.",
    planPrefix: "\nPlan: ",
    issuesPrefix: "\nUnresolved items: ",
    none: "None",
    defaultTitle: "Plan",
    step: function (number, title) { return "Step " + number + " · " + title; },
    waveRunning: function (numbers) { return "Steps " + numbers + " running together"; },
    waveChoice: function (numbers) { return "Run steps " + numbers + " together"; },
    waveSelectAll: "Select all",
    waveClearAll: "Clear all",
    waveSelected: function (count, total) { return count + "/" + total + " selected"; },
    waveRunSteps: function (numbers) { return (numbers.includes("·") ? "Steps " : "Step ") + numbers; },
    chooseExecutor: "Select executor",
    required: "Required",
    optional: "Optional",
    customInput: "Write my own",
    customInputLabel: function (question) { return question + " — write my own"; },
    recommended: "Recommended",
    reasonPrefix: "Reason for recommendation: ",
    note: "Additional instructions",
    notePlaceholder: "Write changes to apply during implementation",
    blocked: "A required decision has no recommended option, so you cannot approve. Check the plan.",
    reject: "Cancel",
    rejectConfirm: function (title) { return "Cancel request: " + title + "\nThis closes the request. The file stays, and you can edit it and request again."; },
    approve: "Approve implementation",
    starting: "Preparing to run…"
  };

  texts.planFileTools = {
    loading: "Loading",
    readFailed: "Could not read the plan file information.",
    noFile: "No MD file",
    gitFailed: "Git check failed",
    noGit: "No Git",
    uncommitted: function (changed) { return " · uncommitted changes: " + (changed ? "yes" : "no"); },
    retainBlocked: "You cannot delete a retained plan file.",
    runningBlocked: "You cannot delete a running plan.",
    deleteConfirm: function (path, gitStatus, closesPlan) { return "Delete the plan file?\n" + path + (gitStatus ? "\n" + gitStatus : "") + "\nRetain: off" + (closesPlan ? "\nThe linked plan is also closed and cannot be continued." : "") + "\nDeletes only the plan file and its board file. If the app committed the plan, the deletion is committed to Git. Other changed files are not reverted."; },
    changeFailed: "File change failed",
    changeFailedPrefix: "File change failed: ",
    infoFailed: "Could not read the file information: "
  };

  texts.planWorkspace = {
    backToChat: "Back to chat",
    selectPrompt: "Select a plan.",
    noSelectedDocument: "No plan selected",
    noSelectedPlan: "No plan selected",
    defaultTitle: "Plan",
    hideSaveFailed: "Could not save the hide-completed setting: "
  };

  texts.planQueue = {
    queuedCount: count => `Queued plans: ${count}`,
    next: "Next plans",
    waiting: "Waiting",
    checking: "Checking",
    decision: "Decision needed",
    kept: "Your position is unchanged. Please approve again.",
    cancel: "Cancel the reservation. The plan file will be kept.",
    after: "Start after the previous plan",
    now: "Start now",
    start: "Start",
    enqueue: "Add to queue",
    remove: "Remove from queue"
  };
  texts.planSchedules = {
    title: "Scheduled calls",
    afterPlan: "After plan ends",
    cancel: "Cancel scheduled call",
    count: count => `Scheduled calls: ${count}`
  };
  texts.planPage = {
    workspace: "Plan workspace",
    badge: "Plan",
    refresh: "Reload the plan list and text",
    select: "Select plan",
    prevPage: "Previous list",
    nextPage: "Next list",
    hideClosed: "Hide completed plans",
    close: "Close plan",
    body: "Plan text",
    currentPlan: "Current plan:",
    retain: "Retain",
    delete: "Delete",
    chatReference: "Chat about this plan"
  };

  texts.planSources = {
    untitled: "Untitled",
    incomplete: " · needs completion",
    closed: " · closed",
    sourceIdentity: "Plan source · ",
    closedNote: "Closed plan · original text kept",
    listFailed: "Could not load the plan list.",
    listCursorStuck: "The plan list cursor does not advance.",
    errorSuffix: " (error)",
    noSourceId: "The source has no identifier.",
    listChanged: "The plan list changed. Load it again.",
    hiddenReplaced: "The completed plan is hidden, so another plan opened.",
    deletedReplaced: "The previous plan was deleted, so another plan opened.",
    refreshed: "Plans reloaded",
    sourceUnreadable: "Cannot read the plan source.",
    noPlansGuide: "No plans yet. You can ask the AI to write a plan in chat.",
    onlyClosedPlans: "No active plans. Uncheck \"Hide completed plans\" above to view completed plans.",
    sourceCursorStuck: "The plan source cursor does not advance.",
    notFound: "Cannot find the document in the list.",
    fileUnreadable: function (reason) { return "Cannot read the plan file: " + reason; },
    sourceFailed: function (message) { return "Could not read the source: " + message; }
  };

})();
