(function () {
  "use strict";

  const { texts } = window.ADesk;

  texts.updatePrompt = {
    waiting: "앱을 닫고 업데이트하려고 기다리는 중입니다.",
    waitingClose: "닫기를 누르면 업데이트를 취소하고 앱을 닫습니다.",
    offer: function (version, current) { return "새 버전 " + version + "을(를) 쓸 수 있습니다. 현재 버전 " + current + "."; },
    downloading: function (version, percent) { return "새 버전 " + version + "을(를) 내려받는 중입니다. " + percent + "%"; },
    failed: "업데이트하지 못했습니다.",
    failedHint: "다시 시도하거나 나중에 업데이트하세요. 앱은 계속 쓸 수 있습니다.",
    installHint: "앱을 닫고 터미널에서 아래 명령을 실행하면 새 버전이 설치됩니다. 설정과 기록은 그대로 남습니다.",
    copyCommand: "명령 복사",
    copied: "복사함",
    copyFailed: "명령을 복사하지 못했습니다.",
    retry: "다시 시도",
    start: "업데이트",
    later: "나중에",
    close: "닫기"
  };
})();
