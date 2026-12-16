(function () {
  "use strict";

  const { texts } = window.ADesk;

  texts.usageDock = {
    notUsed: "Not used yet",
    resetUnknown: "Reset time not provided",
    resetPassed: "Reset time passed",
    afterDays: function (days, hours) { return "in " + days + "d " + hours + "h"; },
    afterHours: function (hours, mins) { return "in " + hours + "h " + mins + "m"; },
    afterMinutes: function (mins) { return "in " + mins + "m"; },
    remainingPercent: function (percent) { return percent + "% left"; },
    expiryDate: function (month, day, time) { return month + "/" + day + " " + time; },
    fiveHour: "5h",
    weekly: "Weekly",
    ambiguous: "Several candidates (neutral)",
    stale: "Stale",
    unmeasured: "Not measured",
    providerLabel: function (provider) { return provider + " usage"; },
    resetCredits: function (count) { return count + " reset credit(s)"; },
    resetExpiry: function (expiry) { return "Expires " + expiry; },
    earliestExpiry: function (expiry) { return "Earliest expiry " + expiry; },
    noInstalledAi: "No AI is installed.",
    modelLabel: function (name) { return name + " model"; },
    currentModel: function (model) { return model + " (current setting)"; },
    effortLabel: function (name) { return name + " thinking level"; },
    partialErrors: "Some providers need attention: ",
    limitRow: function (label) { return label + " limit"; },
    defaultWindow: "Window",
    fetchError: "Usage check failed",
    fetchTimeout: "The usage check timed out after 45 seconds. It will retry at the next interval.",
    fetchFailed: "Usage check failed: "
  };
})();
