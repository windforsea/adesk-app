(function () {
  "use strict";

  const { texts } = window.ADesk;

  texts.updatePrompt = {
    waiting: "Waiting to close the app and update.",
    waitingClose: "If you click Close, the update is cancelled and the app closes.",
    offer: function (version, current) { return "New version " + version + " is available. Current version " + current + "."; },
    downloading: function (version, percent) { return "Downloading new version " + version + ". " + percent + "%"; },
    failed: "Could not update.",
    failedHint: "Try again or update later. You can continue to use the app.",
    installHint: "Close the app and run the command below in a terminal to install the new version. Your settings and records are kept.",
    copyCommand: "Copy command",
    copied: "Copied",
    copyFailed: "Could not copy the command.",
    retry: "Try again",
    start: "Update",
    later: "Later",
    close: "Close"
  };
})();
