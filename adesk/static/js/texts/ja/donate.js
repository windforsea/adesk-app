(function () {
  "use strict";

  const { texts } = window.ADesk;

  texts.donate = {
    button: "開発者を支援",
    tooltip: (hours, minutes) => [hours && hours + "時間", (minutes || !hours) && minutes + "分"]
      .filter(Boolean).join(" ") + "作業中\n開発者を支援",
    title: "開発者を支援",
    close: "閉じる",
    links: { ko_fi: "Ko-fiで支援" },
    message: "ご支援はアプリの改善に役立てます。",
    reminder: hours => hours + "時間作業を続けています。\nコーヒーを飲んでひと休みしませんか？"
  };
})();
