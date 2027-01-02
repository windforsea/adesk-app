(function () {
  "use strict";

  const { texts } = window.ADesk;

  texts.resultCards = {
    stepUsagePending: "AI 사용량을 확인하고 있습니다. 확인이 끝나면 실행자를 선택할 수 있습니다.",
    resultAction: "결과 확인",
    planChangedReason: "승인 뒤 계획서 변경",
    gitWarning: "Git 경고: ",
    stoppedStatus: "실행 중단 · ",
    checkStates: { passed: "통과 보고", failed: "실패 보고", notRun: "미실행" },
    preexistingWarning: "기존 실패 경고: ",
    relayFailed: "중계 실패: ",
    relaySwitch: "중계 AI 바꾸기",
    relaySwitchTitle: "중계 AI 바꾸기",
    relaySwitchHint: "새로 중계를 맡길 AI와 모델, 사고 수준을 고르세요.",
    relaySwitchConfirm: "바꾸고 다시 중계",
    relaySwitchEmpty: "바꿀 수 있는 설치된 AI 후보가 없습니다.",
    relayResetAt: function (time) { return " · 재설정: " + time; },
    relayResetUnknown: " · 재설정 시각 미확인",
    stepIncomplete: function (numbers) { return "단계 " + numbers.join("·") + " 미완료 · "; },
    stepReportHint: "단계 보고를 확인하세요.",
    progressReportError: " · 진행 보고 오류: ",
    nextStep: function (number) { return "다음 단계 " + number + " · "; },
    nextWave: function (numbers) { return "다음 단계 " + numbers + " 함께 실행"; },
    chooseSteps: "실행할 단계를 고르세요",
    proceed: "다음 단계 실행",
    chooseExecutor: "실행 선택",
    redo: "다시 하기",
    forceAccept: "강제 수락",
    accept: "계획 수락",
    relayCheckingRejection: "중계 AI가 거부 사유를 확인하는 중",
    relayOrganizing: "중계 AI가 질문을 확인하는 중",
    commitFailedDone: "완료 · 커밋 실패",
    incompleteResult: "완료되지 않은 결과",
    answered: "답변 전달됨",
    autoProcessing: "자동 처리 중",
    relayCheck: " · 중계 확인",
    stoppedWaiting: "중단한 실행 · 재개 대기",
    questionWaiting: "질문 대기",
    previousQuestion: "이전 질문",
    rejectionReason: "거부 사유",
    changedFiles: "지금까지 바꾼 파일: "
  };

  texts.retryDialog = {
    label: "다시 하기 확인",
    close: "닫기",
    escalateResume: "effort 올려 이어하기",
    escalateNew: "effort 올려 새로 시작",
    escalateLevel: function (level) { return "한 단계 위 난이도 추천 (" + level + ")"; },
    previousSession: "기존 세션",
    instructionHint: "입력창의 지시를 함께 보냅니다. 비워 두면 이전 실패 내용으로 다시 합니다.",
    instructionLabel: "다시 하기 지시",
    instructionPlaceholder: "지시 입력 (비워 두면 이전 실패 내용 사용)",
    customRun: "지정 실행"
  };

  texts.proposals = {
    benchFailed: "벤치 표 읽기 실패",
    confirmDirect: "확인 (자율)",
    confirmFirst: "확인 (자동 1순위 중계)",
    direct: "자율",
    directTooltip: "AI에게 자율적으로 맡깁니다.",
    customApprove: "지정 승인",
    noCandidate: " · 후보 없음",
    applicantFallback: "신청 AI",
    remainingStaging: "이미 스테이징한 파일이 있습니다. 이 파일이 스테이징에 남아 있으면 작업 커밋을 보류합니다.",
    otherAttempts: count => `다른 계획의 미완료 변경과 겹치는 파일이 ${count}개 있습니다. 기존 변경은 유지합니다.`,
    planFallback: "계획",
    awaitingBadge: "승인 대기",
    expand: "펼치기",
    collapse: "접기",
    record: {
      pending: title => "계획 「" + title + "」 승인 대기",
      approved: title => "✓ 계획 「" + title + "」 승인됨",
      rejected: title => "계획 「" + title + "」 신청 취소",
      superseded: title => "계획 「" + title + "」 개정됨",
      cancelled: title => "계획 「" + title + "」 취소"
    },
    targetStep: "현재 대상 단계: ",
    stepWork: "하는 일",
    stepAcceptance: "끝나면",
    executor: "구현 AI: ",
    requestedStep: "작업할 단계: ",
    openPlan: "계획서 보기",
    pathCheckTitle: "고칠 파일 확인 필요 · ",
    pathNewTitle: count => "새로 만들 파일 " + count + "개",
    pathSources: { git: "Git 표기 우선", files: "실제 파일·폴더" },
    pathStates: { new: "신규 후보", case_mismatch: "대소문자 수정 필요",
      ambiguous: "후보 여러 개 · 수정 필요", unknown: "확인 불가" },
    pathCandidates: " · 실제 후보: ",
    pathBlocked: "정확한 경로·작업 종류를 반영한 수정안이 필요합니다. 승인 범위는 자동으로 바꾸지 않습니다."
  };

  texts.taskWait = {
    chatDisabled: function (agent) { return "신청 AI(" + agent + ")의 대화가 꺼져 있어 답을 전달할 수 없습니다"; },
    unknownAgent: "알 수 없음",
    replyGuide: function (name, model) {
      return "받는 AI: " + name + (model ? " · " + model : "") + ". 아래 대화창에서 " + (model ? "그 카드와 모델을" : "그 카드를")
        + " 고르고 답하세요. 합의하면 신청 AI의 [재개]로 이어 갑니다";
    }
  };

  texts.blackboard = {
    unpushedCount: count => `미푸시 ${count}`,
    toggleTitle: "클릭하면 진행 보드를 여닫고, 좌우로 끌면 너비를 조절합니다.",
    steps: { verified: "완료", user_accepted: "사용자 수락", running: "진행 중",
      verification_pending: "미확인", question: "질문 대기", interrupted: "막힘",
      verification_failed: "검증 실패", pending: "대기", skipped: "건너뜀" },
    closeTitle: "이 계획을 닫습니다. 계획서와 바뀐 파일은 그대로 남습니다.",
    closeLockedTitle: "실행 중에는 계획을 닫을 수 없습니다. 실행을 중단한 뒤 닫을 수 있습니다.",
    lockReason: "승인 작업 실행 중",
    closeLabel: "계획 닫기 · ",
    emptySection: "아직 비어 있습니다",
    noAiLayer: "확정된 AI 층이 없습니다.",
    planFileCleanup: "계획 파일 정리 필요",
    defaultPlan: "계획",
    retryCleanup: "파일 정리 재시도"
  };

  texts.planCards = {
    discardNotEnded: "실행을 중단하고 락 해제를 확인한 뒤 계획을 닫으세요.",
    uncommittedError: "\n미커밋 변경 확인 실패: ",
    uncommittedFiles: function (count) { return "\n이 계획의 실행이 바꾼 파일 " + count + "개가 커밋되지 않은 채 그대로 남습니다:\n"; },
    moreFiles: function (count) { return "\n외 " + count + "개"; },
    filePrefix: "파일: ",
    fileMissing: "생성되지 않음",
    closeConfirm: "이 계획을 닫습니다. 계획서와 바뀐 파일은 지우거나 되돌리지 않고 그대로 남으며, 닫은 계획은 다시 이어 갈 수 없습니다.",
    planPrefix: "\n계획: ",
    issuesPrefix: "\n미해결 항목: ",
    none: "없음",
    defaultTitle: "계획",
    step: function (number, title) { return "단계 " + number + " · " + title; },
    waveRunning: function (numbers) { return "단계 " + numbers + " 함께 실행 중"; },
    waveChoice: function (numbers) { return "단계 " + numbers + " 함께 실행"; },
    waveSelectAll: "전체 선택",
    waveClearAll: "전체 해제",
    waveSelected: function (count, total) { return count + "/" + total + " 선택"; },
    waveRunSteps: function (numbers) { return "단계 " + numbers; },
    chooseExecutor: "실행자 선택",
    required: "필수",
    optional: "선택",
    customInput: "직접 작성",
    customInputLabel: function (question) { return question + " 직접 작성"; },
    recommended: "권장",
    reasonPrefix: "권장 이유: ",
    note: "추가 지시사항",
    notePlaceholder: "구현에 반영할 수정 사항을 적으세요",
    blocked: "필수 결정의 권장안이 없어 승인할 수 없습니다. 계획서를 확인하세요.",
    reject: "취소",
    rejectConfirm: function (title) { return "신청 취소: " + title + "\n신청을 닫습니다. 파일은 남고 수정하여 다시 신청할 수 있습니다."; },
    approve: "구현 승인",
    starting: "실행 준비 중…"
  };

  texts.planFileTools = {
    loading: "조회 중",
    readFailed: "계획 파일 정보를 읽지 못했습니다.",
    noFile: "MD 없음",
    gitFailed: "Git 조회 실패",
    noGit: "Git 미사용",
    uncommitted: function (changed) { return " · 미커밋 변경 " + (changed ? "있음" : "없음"); },
    retainBlocked: "보존 중인 계획 파일은 삭제할 수 없습니다.",
    runningBlocked: "실행 중인 계획은 삭제할 수 없습니다.",
    deleteConfirm: function (path, gitStatus, closesPlan) { return "계획 파일을 삭제할까요?\n" + path + (gitStatus ? "\n" + gitStatus : "") + "\n보존: 해제됨" + (closesPlan ? "\n연결된 계획도 닫히며 다시 이어 갈 수 없습니다." : "") + "\n계획서와 연결된 보드 파일만 삭제합니다. 앱이 커밋한 계획서는 삭제도 Git에 반영합니다. 다른 변경 파일은 되돌리지 않습니다."; },
    changeFailed: "파일 변경 실패",
    changeFailedPrefix: "파일 변경 실패: ",
    infoFailed: "파일 정보 조회 실패: "
  };

  texts.planWorkspace = {
    backToChat: "대화로 돌아가기",
    selectPrompt: "계획서를 선택해 주세요.",
    noSelectedDocument: "선택된 계획서 없음",
    noSelectedPlan: "선택된 계획 없음",
    defaultTitle: "계획서",
    hideSaveFailed: "완료 숨김 저장 실패: "
  };

  texts.planQueue = {
    queuedCount: count => `대기 중 계획서 ${count}`,
    next: "다음 계획",
    waiting: "대기",
    checking: "점검 중",
    decision: "결정 필요",
    kept: "순번을 유지합니다. 다시 승인해 주세요.",
    cancel: "예약을 취소합니다. 계획서는 지우지 않습니다.",
    after: "앞 계획 뒤에 시작",
    now: "지금 시작",
    start: "바로 시작",
    enqueue: "대기열 넣기",
    remove: "대기열에서 빼기"
  };
  texts.planSchedules = {
    title: "예약 호출",
    afterPlan: "계획 완료 후",
    cancel: "예약 취소",
    count: count => `대기 예약 ${count}`
  };
  texts.planPage = {
    workspace: "계획서 워크스페이스",
    badge: "계획서",
    refresh: "계획서 목록과 본문 새로고침",
    select: "계획서 선택",
    prevPage: "이전 목록",
    nextPage: "다음 목록",
    hideClosed: "완료된 계획 숨김",
    close: "계획서 닫기",
    body: "계획서 본문",
    currentPlan: "현재 계획:",
    retain: "보존",
    delete: "삭제",
    chatReference: "이 계획으로 대화"
  };

  texts.planSources = {
    untitled: "무제",
    incomplete: " · 보완 필요",
    closed: " · 종료",
    sourceIdentity: "계획 원본 · ",
    closedNote: "종료한 계획 · 원문 보존",
    listFailed: "계획서 목록을 불러오지 못했습니다.",
    listCursorStuck: "계획서 목록 커서가 진행하지 않습니다.",
    errorSuffix: " (오류)",
    noSourceId: "원문 식별자가 없습니다.",
    listChanged: "계획서 목록이 변경되었습니다. 다시 조회하세요.",
    hiddenReplaced: "완료된 계획이 숨겨져 다른 계획을 열었습니다.",
    deletedReplaced: "이전 계획이 삭제되어 다른 계획을 열었습니다.",
    refreshed: "계획서 갱신 완료",
    sourceUnreadable: "계획 원문을 읽을 수 없습니다.",
    noPlansGuide: "아직 계획서가 없습니다. 대화에서 AI에게 계획서 작성을 요청할 수 있습니다.",
    onlyClosedPlans: "진행 중인 계획서가 없습니다. 상단의 「완료된 계획 숨김」을 해제하면 완료된 계획을 볼 수 있습니다.",
    sourceCursorStuck: "계획 원문 조회 커서가 진행하지 않습니다.",
    notFound: "목록에서 해당 문서를 찾을 수 없습니다.",
    fileUnreadable: function (reason) { return "계획 파일을 읽을 수 없습니다: " + reason; },
    sourceFailed: function (message) { return "원문 조회 실패: " + message; }
  };

})();
