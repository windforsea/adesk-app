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
})();
