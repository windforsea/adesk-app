(function () {
  "use strict";

  const { texts } = window.ADesk;

  texts.cliPanel = {
    stopRelayConfirm: "중계 CLI를 닫으면 하위 CLI도 닫힙니다. 닫으시겠습니까?",
    stopFailed: "CLI 종료에 실패했습니다."
  };

  texts.cliTree = {
    statuses: { running: "실행 중", command_wait: "백그라운드 대기", queued: "준비 중", relaying: "대기 중", cleanup: "정리 중", ended: "정리 중" }
  };
})();
