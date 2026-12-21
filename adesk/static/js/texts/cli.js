(function () {
  "use strict";

  const { texts } = window.ADesk;

  texts.cliPanel = {
    stopRelayConfirm: "중계 CLI를 닫으면 하위 CLI도 닫힙니다. 닫으시겠습니까?",
    stopFailed: "CLI 종료에 실패했습니다.",
    waveTitle: function (steps) { return "단계 " + steps.join("·") + " 함께 실행"; },
    wavePhases: { delegate: "위임 중", verify: "검증 중", report: "보고 중" },
    waveStop: "묶음 전체 중지"
  };

  texts.cliTree = {
    statuses: { running: "실행 중", command_wait: "백그라운드 대기", queued: "준비 중", relaying: "대기 중", cleanup: "정리 중", ended: "정리 중" }
  };

  texts.managedPrograms = {
    role: "프로그램",
    statuses: {
      starting: "시작 중",
      running: "실행 중",
      stopping: "중지 중",
      exited: "종료됨",
      failed: "실행 실패",
      stop_failed: "중지 실패"
    },
    stop: "중지",
    stopping: "중지 중",
    stopIcon: "×",
    stopTarget: function (name, action) { return ["프로그램", name, action].filter(Boolean).join(" "); },
    stopFailed: "프로그램 중지에 실패했습니다.",
    otherProject: function (project, room) { return [project, room].filter(Boolean).join(" · "); },
    requestKinds: {
      response_save_failed: "응답 저장 실패",
      rejected: "요청 거부",
      duplicate: "중복 요청",
      failed: "실행 실패",
      invalid: "요청 형식 오류",
      expired: "요청 만료",
      cancelled: "요청 취소"
    },
    reusedLabel: "이미 실행 중",
    responseSaveFailedSuffix: "응답 저장 실패",
    dismiss: "닫기",
    dismissLabel: function (kind, name) { return [kind, name, "닫기"].filter(Boolean).join(" "); },
    foldMore: function (count) { return "+" + count; },
    foldToggle: function (count, expanded) { return expanded ? "프로그램 줄 접기" : "접힌 프로그램 줄 " + count + "개 펼치기"; },
    tooltip: {
      origin: "출처",
      purpose: "용도",
      executable: "실행 파일",
      args: "인수",
      cwd: "작업 폴더",
      pid: "PID",
      error: "오류",
      responseError: "응답 저장 오류"
    }
  };
})();
