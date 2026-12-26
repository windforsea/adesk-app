(function () {
  "use strict";

  const { texts } = window.ADesk;

  texts.usageDock = {
    notUsed: "사용 전",
    resetUnknown: "초기화 시각 미제공",
    resetPassed: "초기화 시각 경과",
    afterDays: function (days, hours) { return days + "일 " + hours + "시간 후"; },
    afterHours: function (hours, mins) { return hours + "시간 " + mins + "분 후"; },
    afterMinutes: function (mins) { return mins + "분 후"; },
    remainingPercent: function (percent) { return percent + "% 남음"; },
    expiryDate: function (month, day, time) { return month + "월 " + day + "일 " + time; },
    fiveHour: "5시간",
    weekly: "주간",
    ambiguous: "후보 다수 (중립)",
    stale: "경과됨",
    unmeasured: "미측정",
    providerLabel: function (provider) { return provider + " 사용량 현황"; },
    resetCredits: function (count) { return "초기화 " + count + "장"; },
    resetExpiry: function (expiry) { return expiry + " 만료"; },
    earliestExpiry: function (expiry) { return "가장 빠른 만료 " + expiry; },
    noInstalledAi: "사용할 수 있는 AI가 없습니다. 설정에서 설치와 로그인을 확인하세요.",
    modelLabel: function (name) { return name + " 모델"; },
    currentModel: function (model) { return model + " (현재 설정)"; },
    effortLabel: function (name) { return name + " 사고레벨"; },
    limitRow: function (label) { return label + " 한도"; },
    defaultWindow: "창",
    limitNotice: {
      failed: "한도를 조회하지 못했습니다.",
      not_provided: "한도 정보를 확인할 수 없습니다.",
      exhausted: "한도를 모두 사용했습니다."
    }
  };
})();
