(function () {
  "use strict";

  const { texts } = window.ADesk;

  texts.cliPanel = {
    stopRelayConfirm: "Closing the relay CLI also closes its child CLIs. Close it?",
    stopFailed: "Could not stop the CLI.",
    waveTitle: function (steps) { return "Steps " + steps.join("·") + " together"; },
    wavePhases: { delegate: "Delegating", verify: "Verifying", report: "Reporting" },
    waveStop: "Stop all steps"
  };

  texts.cliTree = {
    statuses: { running: "Running", command_wait: "Background wait", queued: "Preparing", relaying: "Waiting", cleanup: "Cleaning up", ended: "Cleaning up" }
  };

  texts.managedPrograms = {
    role: "Program",
    statuses: {
      starting: "Starting",
      running: "Running",
      stopping: "Stopping",
      exited: "Exited",
      failed: "Start failed",
      stop_failed: "Stop failed"
    },
    stop: "Stop",
    stopping: "Stopping",
    stopIcon: "×",
    stopTarget: function (name, action) { return ["Program", name, action].filter(Boolean).join(" "); },
    stopFailed: "Could not stop the program.",
    otherProject: function (project, room) { return [project, room].filter(Boolean).join(" · "); },
    requestKinds: {
      response_save_failed: "Response save failed",
      rejected: "Request rejected",
      duplicate: "Duplicate request",
      failed: "Start failed",
      invalid: "Invalid request",
      expired: "Request expired",
      cancelled: "Request cancelled"
    },
    reusedLabel: "Already running",
    responseSaveFailedSuffix: "Response save failed",
    dismiss: "Dismiss",
    dismissLabel: function (kind, name) { return [kind, name, "dismiss"].filter(Boolean).join(" "); },
    foldMore: function (count) { return "+" + count; },
    foldToggle: function (count, expanded) { return expanded ? "Collapse program rows" : "Expand " + count + " collapsed program rows"; },
    tooltip: {
      origin: "Origin",
      purpose: "Purpose",
      executable: "Executable",
      args: "Args",
      cwd: "Working folder",
      pid: "PID",
      error: "Error",
      responseError: "Response save error"
    }
  };
})();
