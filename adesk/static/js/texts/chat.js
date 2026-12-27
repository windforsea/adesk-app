(function () {
  "use strict";

  const { texts } = window.ADesk;

  texts.statusBar = {
    phases: { cleanup: "정리 중", command_wait: "백그라운드 대기", answering: "답변 중" },
    interrupting: "중단 중",
    stopWaiting: "일시 중지 · 지시 대기",
    thinking: "생각 중",
    noteTools: ["읽는 중", "검색", "찾는 중", "웹 검색", "웹 읽기"],
    api: "API",
    stop: "중단",
    stepCancel: "단계 취소",
    roles: { chat: "대화", relay: "중계", task: "구현", delegate: "위임" },
    delegationQueued: "대기 중",
    delegationEnded: "끝남 · 결과 대기",
    wait: function (name, more) { return "대기 " + name + (more ? " 외 " + more : ""); },
    stopCurrent: " · 하던 일만 멈춤",
    stopIcon: "×",
    stopTarget: function (role, name, action) { return [role, name, action].filter(Boolean).join(" "); },
    foldMore: function (count) { return "+" + count; },
    foldToggle: function (count, expanded) { return expanded ? "상태 줄 접기" : "접힌 상태 줄 " + count + "개 펼치기"; },
    elapsed: function (seconds) { return Math.floor(seconds / 60) + "분 " + seconds % 60 + "초"; }
  };

  texts.resumeBar = {
    status: { failed: "실패", interrupted: "앱 재시작", cancelled: "취소" },
    stopped: "멈춤",
    runStopped: "실행 멈춤",
    turns: function (turn, max) { return "(" + turn + "/" + max + "턴)"; },
    resume: "재개"
  };

  texts.cleanupBar = {
    label: "프로세스 회수 확인",
    button: "회수 확인",
    firstCause: "처음 원인: ",
    recentCause: " · 최근: ",
    cause: "원인: "
  };

  texts.delivery = {
    listLabel: "대상별 전달 상태",
    calls: { queued: "대기", running: "실행 중", completed: "완료", failed: "실패",
      cancelled: "취소", interrupted: "중단" },
    scheduled: "예약 · ",
    sameTurn: "전달됨",
    nextTurn: "이어서 처리",
    queued: "전송 대기",
    queuedFailed: "전달 실패 · 전송 대기",
    reasons: { unsupported: "실행 중 입력을 지원하지 않음", turn_boundary: "턴이 바뀌는 중",
      no_active_turn: "진행 중인 턴 없음", interrupt_pending: "중단 처리 중", stopped_by_user: "사용자가 멈춤",
      task_ended: "작업이 끝남", stdin_closed: "실행 중 입력이 닫힘", process_ended: "실행이 끝남" }
  };

  texts.control = {
    status: { ignored: "지시 무시", stopped: "구현 중지함", format_error: "지시 형식 오류",
      processing: "지시 처리 중", held: "시작 시 전달", cancelled: "보관 지시 취소", expired: "전달 안 함" },
    cancel: "전달 취소"
  };

  texts.session = {
    reasons: { none: "기존 대화 세션 없음", prompt_policy: "대화 안내 정책 변경", pc: "다른 PC의 세션",
      boundary: "대화 맥락 초기화", model: "모델 변경", cwd: "작업 경로 변경",
      cursor: "이전 대화 위치 없음", discussion: "토의 종합 시작", discussion_draft: "토의 입안 시작", resume_failed: "세션 재개 실패",
      implementation_session_busy: "구현 세션 사용 중" },
    newSession: "새 세션",
    newPrefix: "새 세션 · ",
    estimated: "약 "
  };

  texts.badges = {
    applicant: "신청: "
  };

  texts.messageActions = {
    selectHint: "선택한 메시지를 다음 전송의 참고 내용에 포함합니다.",
    liveProgressNoQuote: "실행 중인 중간보고는 저장되지 않아 인용할 수 없습니다.",
    delete: "메시지 삭제",
    copy: "메시지 복사",
    copyCode: "코드 복사"
  };

  texts.planReference = {
    titlePrefix: "계획서: ",
    viewSource: "계획서 보기"
  };

  texts.messageBoxes = {
    delegationClasses: { done: "끝남", boundary_violation: "범위 위반", run_error: "실행 오류",
      skipped: "건너뜀", cancelled: "취소", not_run: "실행 안 됨" },
    attempt: " · 시도 ",
    processingErrors: "처리 오류:",
    executionError: "실행 오류:",
    markerValues: { "재개": "재개 지시", "구현지시": "구현 지시", "구현중지": "구현 중지", "위임중지": "위임 중지", "허브전송": "공용 방으로 보냄" },
    hubForwardPending: "연결되면 보냄",
    unverified: "미검증 항목:",
    userChecks: "사용자 확인",
    gitCheck: "Git 확인 필요"
  };

  texts.feed = {
    noRoomTitle: "선택된 대화방 없음",
    selectRoom: "대화방을 선택해 주세요.",
    roomFallback: "대화방",
    emptyGuide: {
      title: "이렇게 쓰세요",
      openCards: "입력창 안의 모델 이름이나 아래 AI 줄의 빈 곳을 누르면 AI별 카드가 열립니다. 카드에서 모델과 사고 수준을 고르면 저장됩니다.",
      pickAi: "아래 AI 줄의 AI 이름을 누르면 받는 AI가 바뀝니다. 메시지를 보내면 저장된 모델이 바로 답합니다.",
      mentions: "대화 중에는 멘션으로 AI를 부를 수 있습니다:",
      mentionMany: "한 메시지에 여러 AI를 멘션하면 동시에 부릅니다.",
      mentionExamples: { Claude: ["클로드", "claude"], Codex: ["코덱스", "codex", "gpt"], Antigravity: ["안티", "agy"], Grok: ["그록"] }
    },
    startTitle: "무엇부터 할까요?",
    startCards: {
      openProject: { label: "프로젝트 폴더 열기", hint: "AI와 함께 작업할 폴더를 고릅니다." },
      askComputer: { label: "이 컴퓨터에서 물어보기", hint: "프로젝트 없이 내 컴퓨터 전체에 대해 묻습니다." },
      connectAi: { label: "AI 연결하기", hint: "설정에서 AI CLI를 설치하고 로그인합니다." }
    },
    startSettingsTip: "왼쪽 목록 위의 톱니바퀴(설정)를 한 번 둘러보시기를 추천합니다. 어떤 기능이 있는지 한눈에 볼 수 있습니다. 목록이 안 보이면 좌측 상단 ADesk 버튼을 누르세요.",
    starterPrompts: [
      "이 프로젝트가 무엇을 하는지 쉬운 말로 설명해 줘.",
      "이 프로젝트를 실행하는 방법을 알려 줘.",
      "만들고 싶은 것을 말할게. 먼저 필요한 것을 물어봐 줘."
    ],
    loadOlder: "이전 대화 더 보기",
    loadingOlder: "이전 대화를 불러오는 중...",
    archiveDivider: function (fileName) { return "앞 파일: " + fileName; },
    apiCredit: "API 크레딧"
  };

  texts.notices = {
    delegationDone: function (count) { return "요청한 위임 " + count + "건이 끝났습니다."; }
  };

  texts.progress = {
    deskLookups: function (count) { return "Desk 조회 " + count + "회"; },
    denied: function (count) { return "거부 " + count; },
    deskPrefix: "Desk ",
    memoryWrites: function (count) { return "메모리 기록 " + count + "회"; }
  };

  texts.taskReport = {
    relayIncomplete: "✕ 완료되지 않은 결과 · 중계 답변",
    relayDone: "✓ 완료 보고 · 중계 답변",
    stopped: "실행 중단",
    verified: "완료·검증 통과",
    reported: "완료 보고",
    relayChecking: "중계 AI가 결과를 확인하는 중",
    boardFailed: "✕ 작업 보드 준비 실패",
    boardDone: "✓ 작업 보드 준비 완료",
    implemented: "구현 완료",
    commitFailed: " · 커밋 실패",
    commitDone: " · 커밋 완료",
    commitNone: " · 커밋 없음",
    relayFailed: " · 중계 실패",
    relayCompleted: " · 중계 완료",
    relayStopped: " · 사용자가 중계 중단",
    openIssuesCount: function (count) { return " · 남은 문제 " + count + "개"; },
    count: function (label, count) { return label + " " + count + "개"; },
    mapAudit: { new_files: "맵 행 없는 새 파일", stale_rows: "삭제된 파일의 남은 행",
      unchanged_rows: "행 미갱신 후보", misplaced_rows: "절 위치가 틀린 행" },
    committedFiles: "커밋 파일",
    preexistingChanges: "시작 전 변경 있음",
    planDone: "계획 완료",
    checks: "검사",
    noStartBlob: " — 시작 blob 없음 · 차이 조회 불가",
    diffSinceStart: " — 시작 이후 차이: git diff ",
    startContent: " — 시작 내용: git show ",
    noCommit: " · 커밋 없음",
    details: { files: "변경 파일과 이유", deviations: "계획과 다른 세부", open_issues: "남은 문제" },
    rawText: "보고 원문 전체",
    rawTextLoading: "원문을 불러오는 중입니다.",
    rawTextFailed: "원문을 불러오지 못했습니다: ",
    commitErrorTitle: "작업 완료 · 커밋 실패",
    gitIdentityHint: '프로젝트 폴더에서 git config --local user.name "이름"과 git config --local user.email "이메일"을 설정하세요.',
    assertionChanges: function (count) { return "기존 test 수정 " + count + "줄"; },
    assertionCheckNeeded: "test 수정 확인 필요",
    assertionPreExisting: " · 작업 전 변경 포함",
    assertionOmitted: function (count) { return "외 " + count + "줄 생략 (git diff로 확인)"; },
    assertionCheckFailed: "test 수정 조회 실패: "
  };

  texts.taskCost = {
    roles: { implement: "구현", relay: "중계", delegate: "하위 위임" },
    title: "비용",
    total: "합계 약 $",
    unpriced: function (count) { return " + 단가 없음 " + count + "건"; },
    partlyUnknown: "일부 확인 못 함",
    unknown: "확인 못 함",
    longContext: " · 장문 적용",
    cache: "캐시 ",
    input: "입력 ",
    output: "출력 ",
    noPrice: "단가 없음"
  };

  texts.sessionRecommendation = {
    discussionPrefix: "토의가 끝났습니다. 토의로 컨텍스트가 많습니다. ",
    taskPrefix: "작업이 끝났습니다. ",
    ownerSuffix: "의 ",
    autoReset: "새 세션으로 시작했습니다(자동)",
    started: "새 세션으로 시작했습니다",
    button: "새 세션",
    suffix: "을 추천합니다"
  };

  texts.chatJump = {
    label: "최근 메시지로 이동",
    labelNew: "새 메시지가 있습니다. 최근 메시지로 이동"
  };

  texts.copyMenu = {
    failed: "복사하지 못했습니다. 글자를 드래그한 뒤 Ctrl+C를 사용하세요.",
    selection: "선택 복사",
    message: "이 메시지 복사",
    quoteAdd: "인용에 추가",
    quoteRemove: "인용에서 빼기"
  };

  texts.composer = {
    autoTips: { on: "실행 AI를 자동으로 선택하며, 단계 완료 후 사용량 조건을 충족하면 다음 단계를 실행합니다.",
      off: "실행 AI와 다음 단계 진행을 직접 결정합니다. 현재 단계가 끝나면 대기합니다." },
    mentionPrefix: "이번 메시지: ",
    recipientTooltip: "클릭하면 AI별 사용량·모델 패널을 여닫습니다.",
    noAgent: "AI 없음",
    noAgentTooltip: "사용 가능한 AI가 없습니다.",
    planFallback: "계획서",
    quoteChip: function (total, other) { return "체크 인용 " + total + "개" + (other ? " · 다른 방 " + other + "개" : ""); },
    currentRoom: "현재 방",
    roomCount: function (title, count) { return title + " " + count + "개"; },
    sendModes: { perTarget: "대상별 전송", sameTurn: "바로 전달", nextTurn: "이어서 처리", afterRun: "작업 후 전송", send: "전송" }
  };

  texts.quote = {
    deletedRoom: "삭제된 방",
    projectPrefix: " · 프로젝트: ",
    roomPrefix: " · 방: ",
    header: "선택한 이전 대화:"
  };

  texts.attachments = {
    preview: function (name) { return name + " 크게 보기"; },
    openFile: function (name) { return "첨부 파일 열기 " + name; },
    resized: " · 축소됨",
    deleted: " (삭제됨)",
    receiving: " · 받는 중",
    failed: " · 받지 못함",
    remove: function (name) { return name + " 첨부 삭제"; },
    readFailed: "첨부 파일 읽기에 실패했습니다.",
    imageUnreadable: "이미지를 읽을 수 없습니다.",
    imageTooLarge: "축소한 이미지가 5MB를 초과합니다.",
    thumbTooLarge: "썸네일 크기 한도를 초과했습니다.",
    fileTooLarge: "파일은 20MB 이하여야 합니다.",
    tooMany: "메시지당 첨부는 최대 10개입니다.",
    projectChanged: "프로젝트가 변경되었습니다. 첨부를 다시 선택하세요.",
    uploading: "이미지 올리는 중",
    uploadFailed: "이미지 전송에 실패했습니다."
  };

  texts.discussion = {
    noTopic: "토의 주제를 입력하세요.",
    notEnoughAgents: "토의를 시작하려면 최소 2명 이상의 설치 및 활성화된 AI가 필요합니다.",
    contextChanged: "방이나 프로젝트가 변경되었습니다. 토의 창을 다시 여세요.",
    summary: function (count, calls) { return count + "명 · 총 " + calls + "회 호출"; },
    quoted: function (count) { return " · 체크 메시지 " + count + "개 포함"; },
    needTwo: " · 2명 이상 선택하세요",
    startFailed: "토의 시작 실패: "
  };

  texts.contextBudget = {
    chipLabel: function (agent, tokens) { return agent + " 맥락 " + tokens + " 토큰"; },
    resetFailed: "맥락 초기화 실패: ",
    total: function (agent, tokens) { return agent + " 맥락 합계: " + tokens + " 토큰"; },
    fields: { input_tokens: "입력", cache_read_tokens: "캐시 읽기", output_tokens: "출력" },
    tokens: " 토큰",
    notProvided: "미제공",
    cacheWrite: "캐시 생성: ",
    clickToReset: "클릭 시 초기화",
    confirmReset: function (agent) { return agent + " 맥락을 초기화할까요?"; }
  };

  texts.imageViewer = {
    label: function (name) { return name + " 이미지 보기"; },
    close: "닫기",
    expired: "원본 만료 · 썸네일을 표시합니다."
  };

  texts.gallery = {
    open: function (name) { return name + " 결과물 보기"; },
    readFailed: "읽기 실패",
    more: function (count) { return "외 " + count + "개"; },
    view: function (count) { return "결과물 " + count + "개 · 뷰어 보기"; }
  };
})();
