(function () {
  "use strict";

  const { texts } = window.ADesk;

  texts.donate = {
    button: "Support the developer",
    tooltip: (hours, minutes) => "Working for " + [hours && hours + " h", (minutes || !hours) && minutes + " min"]
      .filter(Boolean).join(" ") + "\nSupport the developer",
    title: "Support the developer",
    close: "Close",
    links: { ko_fi: "Support on Ko-fi" },
    message: "Your support goes to the development of the app.",
    reminder: hours => "You have been working for " + hours + (hours === 1 ? " hour." : " hours.") + "\nTake a coffee break and rest."
  };
})();
