(function () {
  "use strict";

  const { texts } = window.ADesk;

  texts.usageDock = {
    notUsed: "Not used yet",
    resetUnknown: "Reset time not provided",
    resetPassed: "Reset time passed",
    afterSuffix: " to reset",
    afterDays: function (days, hours) { return days + " d " + hours + " h to reset"; },
    afterHours: function (hours, mins) { return hours + " h " + mins + " min to reset"; },
    afterMinutes: function (mins) { return mins + " min to reset"; },
    underOnePercent: "Under 1% left",
    remainingPercent: function (percent) { return percent + "% left"; },
    expiryDate: function (month, day, time) { return month + "/" + day + " " + time; },
    monthDay: function (month, day) { return month + "/" + day; },
    fiveHour: "5 hours",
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
    fetchFailed: "Usage check failed: ",
    manualCheckButton: "Check",
    manualCheckLoading: "Checking",
    manualCheckAria: function (provider) { return "Check " + provider + " usage"; },
    lastCheckedAt: function (time) { return "Checked " + time; },
    neverChecked: "Not checked"
  };
})();
