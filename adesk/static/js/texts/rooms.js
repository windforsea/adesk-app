(function () {
  "use strict";

  const { texts } = window.ADesk;

  texts.projectTree = {
    readFailed: "구조를 읽지 못했습니다",
    noProject: "프로젝트를 먼저 선택하세요",
    noMap: "mapping.adesk.md가 없습니다. 모든 파일이 미기재로 보입니다.",
    truncated: "파일이 많아 일부만 표시합니다.",
    warnings: function (count) { return "매핑 형식 경고 " + count + "건"; }
  };

  texts.rooms = {
    noProject: "프로젝트 미선택",
    defaultProject: "기본 프로젝트",
    defaultRoom: "대화방",
    runningBlocked: "실행 중인 대화와 관련된 항목은 삭제할 수 없습니다.",
    processUnknown: "관련 프로세스의 소유권 또는 종료 상태가 확인되지 않아 삭제할 수 없습니다.",
    refreshFailed: "프로젝트 목록 갱신 실패: ",
    gitInitFailed: "Git 초기화 실패: ",
    empty: "대화방이 없습니다.",
    archivedCount: function (count) { return "보관된 대화 " + count + "개"; },
    titleLabel: "대화 이름",
    selectFailed: "방을 선택하지 못했습니다."
  };

  texts.roomTree = {
    failureRooms: function (count) { return "멈춰서 확인이 필요한 대화 " + count + "개"; },
    decisionRooms: function (count) { return "결정을 기다리는 대화 " + count + "개"; },
    unreadRooms: function (count) { return "새 메시지가 온 대화 " + count + "개"; },
    signalFailure: "실행이 멈춰 확인이 필요합니다",
    signalQuestion: "질문 응답 대기",
    signalBoundary: "다음 단계 선택 대기",
    signalPlan: "승인 대기",
    gitInitLabel: function (name) { return name + " 프로젝트 Git 초기화"; },
    gitInitBlocked: "프로젝트 실행 또는 초기화 중에는 Git 저장소를 만들 수 없습니다.",
    gitInitHint: "이 프로젝트 폴더에 Git 저장소를 만듭니다.",
    addChatComputer: "이 컴퓨터에 새 대화 추가",
    addChatProject: "이 프로젝트에 새 대화 추가",
    addChatComputerTip: "이 컴퓨터에서 새 대화방을 엽니다.",
    addChatProjectTip: "이 프로젝트에 새 대화방을 엽니다.",
    testBadgeTip: "테스트 옵션이 켜져 있습니다. AI가 작업을 마치기 전에 테스트로 검증합니다.",
    judgeBadgeTip: "판정 옵션이 켜져 있습니다. 실행 AI가 기존 테스트를 고치면 판정 AI가 그 수정이 맞는지 가립니다.",
    projectMenu: "프로젝트 메뉴",
    testToggle: "테스트",
    judgeToggle: "판정",
    archiveList: "보관 목록",
    delete: "삭제",
    roomsToggle: function (name, expanded) { return name + (expanded ? " 대화목록 접기" : " 대화목록 펼치기"); },
    roomMenu: "채팅방 메뉴",
    archive: "보관",
    unarchive: "보관 해제",
    quoteCount: function (count) { return "체크 인용 " + count + "개"; },
    autoHint: "단계 완료 후 사용량·실행 AI를 다시 판정해 자동 진행합니다. 구현 AI의 질문에 계획서 근거가 있으면 중계 AI가 답하고 바로 재개합니다. 끄면 권장 답을 보이고 진행할지 묻습니다.",
    archivedHint: "보관된 대화입니다.",
    splitDamagedHint: "분할 중 손상이 감지되었습니다. 이 방을 보관 처리한 뒤 새 대화방을 열어 주세요.",
    branchTip: function (name) { return "브랜치: " + name; },
    deleteRunning: "실행 중인 작업을 중단하고 삭제할까요?",
    deletePending: function (count) { return "대기 신청 " + count + "개를 거절하고 삭제할까요?"; }
  };
})();
