(function () {
  "use strict";

  const { texts } = window.ADesk;

  texts.usageDock = {
    notUsed: "未使用",
    resetUnknown: "未提供重置时间",
    resetPassed: "重置时间已过",
    afterDays: function (days, hours) { return days + "天 " + hours + "小时后"; },
    afterHours: function (hours, mins) { return hours + "小时 " + mins + "分钟后"; },
    afterMinutes: function (mins) { return mins + "分钟后"; },
    remainingPercent: function (percent) { return "剩余 " + percent + "%"; },
    expiryDate: function (month, day, time) { return month + "月" + day + "日 " + time; },
    fiveHour: "5小时",
    weekly: "每周",
    ambiguous: "多个候选（中立）",
    stale: "已过期",
    unmeasured: "未测量",
    providerLabel: function (provider) { return provider + " 用量概览"; },
    resetCredits: function (count) { return "重置额度 " + count + " 次"; },
    resetExpiry: function (expiry) { return expiry + " 过期"; },
    earliestExpiry: function (expiry) { return "最早过期 " + expiry; },
    noInstalledAi: "没有可用的 AI。请在设置中检查安装和登录状态。",
    modelLabel: function (name) { return name + " 模型"; },
    currentModel: function (model) { return model + "（当前设置）"; },
    effortLabel: function (name) { return name + " 思考等级"; },
    limitRow: function (label) { return label + " 限额"; },
    defaultWindow: "窗口",
    limitNotice: {
      failed: "未能查询限额。",
      not_provided: "无法确认限额信息。"
    }
  };
})();
