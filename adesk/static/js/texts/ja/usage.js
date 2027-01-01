(function () {
  "use strict";

  const { texts } = window.ADesk;

  texts.usageDock = {
    notUsed: "未使用",
    resetUnknown: "リセット時刻の情報なし",
    resetPassed: "リセット時刻を経過",
    afterDays: function (days, hours) { return days + "日 " + hours + "時間後"; },
    afterHours: function (hours, mins) { return hours + "時間 " + mins + "分後"; },
    afterMinutes: function (mins) { return mins + "分後"; },
    remainingPercent: function (percent) { return percent + "%残っています"; },
    expiryDate: function (month, day, time) { return month + "月" + day + "日 " + time; },
    fiveHour: "5時間",
    weekly: "週間",
    ambiguous: "候補が複数（中立）",
    stale: "経過済み",
    unmeasured: "未測定",
    providerLabel: function (provider) { return provider + "の使用量"; },
    resetCredits: function (count) { return "リセット " + count + "枚"; },
    resetExpiry: function (expiry) { return expiry + "に失効"; },
    earliestExpiry: function (expiry) { return "最も早い有効期限 " + expiry; },
    noInstalledAi: "利用できるAIがありません。設定でインストールとログインの状態を確認してください。",
    modelLabel: function (name) { return name + "のモデル"; },
    currentModel: function (model) { return model + "（現在の設定）"; },
    effortLabel: function (name) { return name + "の思考レベル"; },
    limitRow: function (label) { return label + "の上限"; },
    defaultWindow: "時間枠",
    limitNotice: {
      failed: "上限を取得できませんでした。",
      not_provided: "上限の情報を確認できません。"
    }
  };
})();
