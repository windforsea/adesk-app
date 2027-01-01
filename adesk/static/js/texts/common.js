(function () {
  "use strict";

  const { texts } = window.ADesk;

  texts.confirm = {
    title: "확인",
    ok: "확인",
    cancel: "취소",
    deleteRoom: "이 방의 대화, 첨부, 신청, 실행·위임 기록과 임시 파일을 모두 삭제합니다. 복구할 수 없습니다. 삭제할까요?",
    deleteProject: "목록에서 프로젝트를 제거하고 모든 방의 대화 기록과 첨부, 실행 기록(adk/chat)을 삭제합니다. 복구할 수 없습니다.",
    deleteAll: "ADesk 자료 모두 삭제(adk 폴더 전체)",
    deleteAllWarning: "이 폴더의 계획서, 모듈 맵, 작업 목록과 직접 넣은 파일까지 모두 삭제합니다. 복구할 수 없습니다. 폴더 전체를 삭제할까요?"
  };

  texts.validation = {
    urlWhitespace: "공백이나 제어 문자가 포함될 수 없습니다.",
    urlFormat: "유효한 URL 형식이 아닙니다.",
    urlProtocol: "HTTP 또는 HTTPS 주소만 허용됩니다.",
    urlHost: "호스트 이름이 필요합니다.",
    urlPort: "포트 번호가 올바르지 않습니다."
  };

  texts.cardParts = {
    sectionSaveFailed: "펼침 설정 저장 실패: "
  };

  texts.defaults = {
    worker: "작업자"
  };

  texts.input = {
    newChatTitle: "새 대화",
    noRoom: "대화방이 선택되지 않았습니다.",
    noRecipient: "받는 AI를 선택하거나 @멘션을 지정하세요."
  };

  texts.markdown = {
    openProjectFile: "프로젝트 파일 열기: "
  };

  texts.executorPick = {
    first: "1순위",
    second: "2순위",
    custom: "직접 지정",
    company: "회사",
    model: "모델",
    effort: "레벨",
    newModel: "새 모델",
    cancel: "취소"
  };

  texts.bridge = {
    notReady: "백엔드 연결 준비 후 다시 요청하세요.",
    missingMethod: function (method) { return "해당 기능의 백엔드가 아직 연결되지 않았습니다: " + method; },
    requestFailed: function (method) { return "요청을 처리하지 못했습니다: " + method; },
    connected: "백엔드 연결됨",
    connecting: "연결 대기 중...",
    connectFailedStatus: "연결 실패 (재시도)",
    retry: "재시도",
    connectFailed: "백엔드 연결 실패: ",
    renderFailed: "화면을 표시하지 못했습니다: "
  };

  texts.layout = {
    restore: "복원",
    maximize: "최대화"
  };

  texts.app = {
    recoveryLabel: "손상된 프로젝트 상태 복구",
    recoveryText: "손상된 기록을 대화방 단위로 분리하지 못했습니다. 새 상태로 열면 원본 상태 파일을 adk/chat/runtime/backups/state.damaged-<시각>.bak.json으로 백업합니다. 기존 대화방 폴더와 첨부 폴더는 지우지 않고 adk/chat/runtime/backups/reset-<시각>/의 rooms/와 attachments/로 옮겨 보존합니다. 백업을 adk/chat/state.json으로 복사하고 rooms/ 안의 폴더를 adk/chat/로, attachments/ 안의 폴더를 adk/chat/attachments/로 옮기면 원래 기록으로 되돌릴 수 있습니다. 백업과 보존 폴더는 「실행 기록 보관 일수」가 지나면 지워집니다.",
    recoveryOpen: "대화방 보존 후 새 상태로 열기",
    cancel: "취소",
    olderStateLabel: "옛 상태 파일이 감지됨",
    olderStateText: function (project, answers) {
      return (project ? "프로젝트: " + project + ". " : "")
        + "옛 상태 파일이 감지됨: 현재 내용 유지 / 디스크 내용 사용. 현재 내용을 유지하면 디스크 파일을 백업합니다. 디스크 내용을 사용하면 대화가 이전 상태로 바뀝니다."
        + (answers > 0 ? " 아직 저장하지 못한 답변 " + answers + "개도 사라집니다." : "");
    },
    keepCurrent: "현재 내용 유지",
    useDisk: "디스크 내용 사용",
    storageStopped: "저장이 멈춰 대화와 변경이 잠시 막혔습니다. 디스크 공간을 확인한 뒤 상태를 다시 읽을 수 있습니다. 자세한 내용은 앱 데이터 폴더의 storage_error.log에 있습니다.",
    storageReload: "상태 다시 읽기",
    closeFailed: "종료하지 못했습니다.",
    forceClose: "\n\n그래도 종료할까요? 아직 저장하지 못한 정보는 사라집니다.",
    quarantine: function (message, backupPath, quarantinePath) {
      return message + "\n원본 백업: " + backupPath + "\n격리 자료: " + quarantinePath + "\n백업을 state.json으로 복사하면 되돌릴 수 있습니다.";
    },
    webUnsupported: "웹 작업공간이 지원되지 않는 환경입니다.",
    webUnsupportedSlot: "웹 작업공간 미지원 환경",
    webLoading: "로딩 중..."
  };

  texts.page = {
    viewLabel: "View",
    viewWorkspace: "View Workspace",
    planLabel: "Plan",
    badges: { Auto: "Auto", Reset: "Reset", Hub: "Hub", Keep: "Keep" },
    devVersion: "개발판",
    toggleLeft: "좌측 패널 토글",
    toggleLeftTip: "대화 목록을 접거나 펼칩니다.",
    roomTitleEdit: "대화 이름 변경",
    webControls: "웹 조작",
    planControls: "계획서 조작",
    planButton: "계획서",
    mockPreview: "Mock 미리보기",
    windowControls: "창 제어",
    minimize: "최소화",
    close: "닫기",
    webWorkspace: "웹 워크스페이스",
    artifactToolbar: "결과물 탐색",
    reload: "새로고침",
    home: "홈",
    back: "뒤로",
    forward: "앞으로",
    artifactAddress: "주소 또는 프로젝트 파일 경로",
    artifactReveal: "위치 열기",
    artifactExternal: "외부 브라우저로 열기",
    artifactDock: "이미지 시안 탐색",
    artifactPrev: "이전 파일",
    artifactNext: "다음 파일",
    leftPanel: "대화방 탐색",
    computerToggle: "이 컴퓨터",
    computerToggleTip: "프로젝트 없이 내 컴퓨터 전체를 다룹니다. (주의: 작업 범위 제한이 없습니다)",
    sidebarTitle: "대화 목록",
    addProjectTip: "프로젝트 폴더를 대화 목록에 추가합니다.",
    addProject: "새 프로젝트",
    settingsTip: "앱 환경과 AI 실행 설정을 관리합니다.",
    settings: "설정",
    newChatPlaceholder: "대화 제목 입력 (Enter)",
    cancel: "취소",
    create: "생성",
    roomList: "대화방 목록",
    chatPanel: "대화 본문",
    actions: "할 일",
    actionsResizer: "할 일 칸 높이 조절",
    actionsResizerTip: "끌어서 할 일 칸 높이를 바꿉니다. 아래 끝까지 끌면 카드를 모두 보입니다.",
    planReference: "참조 계획:",
    clearPlanReference: "계획서 참조 해제",
    clearQuote: "체크 인용 선택 해제",
    attachments: "대기 첨부",
    composerLabel: "대화 입력창",
    composerPlaceholder: "@코덱, @클로, @안티, @그록으로 AI를 부르세요",
    attachInput: "첨부 파일 선택",
    attachTip: "파일을 대화에 첨부합니다. (20MB)",
    attach: "파일 첨부",
    recipient: "받는 AI",
    resetTip: "작업·토의가 끝나면 세션을 자동으로 초기화합니다.",
    send: "전송",
    discussion: "다중 AI 토의",
    storageError: "저장이 멈춰 대화와 변경이 잠시 막혔습니다. 디스크 공간을 확인하거나 앱을 다시 시작하세요. 자세한 내용은 앱 데이터 폴더의 storage_error.log에 있습니다.",
    blackboardStrip: "블랙보드 표시와 패널 너비를 조절합니다.",
    blackboard: "블랙보드",
    planClose: "계획 닫기",
    projectTree: "프로젝트 구조",
    usageBar: "AI 사용량 현황",
    discussionTitle: "참여 AI 선택",
    synthesizer: "종합 담당 (4단계)",
    startDiscussion: "토의 시작"
  };
})();
