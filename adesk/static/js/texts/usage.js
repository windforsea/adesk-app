(function () {
  "use strict";

  const { texts } = window.ADesk;

  texts.usageDock = {
    notUsed: "사용 전",
    resetUnknown: "초기화 시각 미제공",
    resetPassed: "초기화 시각 경과",
    afterSuffix: " 후",
    afterDays: function (days, hours) { return days + "일 " + hours + "시간 후"; },
    afterHours: function (hours, mins) { return hours + "시간 " + mins + "분 후"; },
    afterMinutes: function (mins) { return mins + "분 후"; },
    underOnePercent: "1% 미만 남음",
    remainingPercent: function (percent) { return percent + "% 남음"; },
    expiryDate: function (month, day, time) { return month + "월 " + day + "일 " + time; },
    monthDay: function (month, day) { return month + "월 " + day + "일"; },
    fiveHour: "5시간",
    weekly: "주간",
    ambiguous: "후보 다수 (중립)",
    stale: "경과됨 (Stale)",
    unmeasured: "미측정",
    providerLabel: function (provider) { return provider + " 사용량 현황"; },
    resetCredits: function (count) { return "초기화 " + count + "장"; },
    resetExpiry: function (expiry) { return expiry + " 만료"; },
    earliestExpiry: function (expiry) { return "가장 빠른 만료 " + expiry; },
    noInstalledAi: "설치된 AI가 없습니다.",
    modelLabel: function (name) { return name + " 모델"; },
    currentModel: function (model) { return model + " (현재 설정)"; },
    effortLabel: function (name) { return name + " 사고레벨"; },
    partialErrors: "일부 공급자 주의: ",
    limitRow: function (label) { return label + " 한도"; },
    defaultWindow: "창",
    fetchError: "사용량 조회 실패",
    fetchFailed: "사용량 조회 실패: ",
    manualCheckButton: "조회",
    manualCheckLoading: "조회 중",
    manualCheckAria: function (provider) { return provider + " 사용량 조회"; },
    lastCheckedAt: function (time) { return "조회 " + time; },
    neverChecked: "이력 없음"
  };
})();
