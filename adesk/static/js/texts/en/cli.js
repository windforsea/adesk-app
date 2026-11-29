(function () {
  "use strict";

  const { texts } = window.ADesk;

  texts.cliPanel = {
    stopRelayConfirm: "Closing the relay CLI also closes its child CLIs. Close it?",
    stopFailed: "Could not stop the CLI."
  };

  texts.cliTree = {
    statuses: { running: "Running", command_wait: "Background wait", queued: "Preparing", relaying: "Waiting", cleanup: "Cleaning up", ended: "Cleaning up" }
  };
})();
