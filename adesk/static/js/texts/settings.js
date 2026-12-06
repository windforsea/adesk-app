(function () {
  "use strict";

  const { texts } = window.ADesk;

  texts.settings = {
    zoomUnsupported: "이 환경에서는 화면 확대를 지원하지 않습니다.",
    zoomUnavailable: "이 환경에서는 화면 확대를 사용할 수 없습니다. ",
    textScaleSaveError: "글자 크기 저장에 실패했습니다.",
    textScaleSaveFailed: "글자 크기 저장 실패: ",
    rightUrlError: "우측 웹 주소 오류: ",
    retentionInvalid: "AI 작업 로그·첨부 원본 보관 (일)은 0 이상의 정수여야 합니다.",
    contextWarnInvalid: "세션 권고 기준 (토큰)은 0 이상의 정수여야 합니다.",
    delegationMaxRunningInvalid: "동시 위임 수는 1 이상의 정수여야 합니다.",
    saveError: "설정 저장에 실패했습니다.",
    nativeWebApplyError: "설정은 저장되었으나 네이티브 웹 화면 적용에 일시적 오류가 발생했습니다: ",
    saveFailed: "설정 저장 실패: ",
    claudeApiHelp: "1. console.anthropic.com → 키에서 API 키를 만듭니다.\n"
      + "2. 환경 변수 ADESK_ANTHROPIC_API_KEY에 키를 등록합니다. Windows PowerShell: [Environment]::SetEnvironmentVariable('ADESK_ANTHROPIC_API_KEY', '<키>', 'User')\n"
      + "3. 이 스위치를 켭니다. Claude 구독 한도를 다 쓰면 API 크레딧으로 이어서 실행하고, 한도가 돌아오면 다음 실행부터 구독을 씁니다. ADesk를 다시 켤 필요는 없습니다.",
    noRetention: "보관 안 함"
  };

  texts.settingsPage = {
    title: "환경 설정",
    tabs: "설정 분류",
    tabScreen: "화면",
    tabWork: "작업",
    appearance: "모양",
    language: "언어 (Language)",
    languageHint: "저장하면 화면을 새 언어로 다시 엽니다.",
    theme: "테마",
    themeSystem: "시스템 설정 따름",
    themeLight: "주간",
    themeDark: "야간",
    textScale: "글자 크기",
    textScaleHint: "앱 화면 전체의 글자·버튼·여백 크기에 함께 적용합니다.",
    pet: "펫",
    petCream: "위드",
    petWhite: "포피",
    petAi: "AI 캐릭터",
    petNone: "없음",
    webPanel: "우측 웹 패널",
    rightUrl: "우측 웹 주소",
    rightUrlHint: "비워두면 기본값(Gemini / https://gemini.google.com/app)이 적용됩니다.",
    computer: "이 컴퓨터",
    operatorName: "사용자 이름",
    startFolder: "이 컴퓨터 시작 폴더",
    startFolderHint: "이 컴퓨터 대화에서 AI를 실행할 폴더입니다. 존재하는 절대 경로만 저장합니다.",
    attentionFlash: "작업 표시줄 알림",
    attentionFlashHint: "창이 뒤에 있을 때 AI 답변·승인 대기·질문·다음 단계 선택·한도 소진이 오면 작업 표시줄의 ADesk 단추를 깜빡입니다. 창을 앞으로 가져오면 멈춥니다.",
    records: "기록",
    retainPlans: "모든 계획서 보존",
    retainPlansHint: "새 계획의 초기값입니다. 기존 계획의 개별 보존값은 바꾸지 않습니다.",
    retention: "AI 작업 로그·첨부 원본 보관",
    retentionHint: "0이면 보관하지 않습니다.",
    attachmentRetentionHint: "AI 작업 로그·첨부 원본은 보관하지 않습니다. 실행 대기·실행 중 첨부와 썸네일은 유지합니다.",
    days: "일",
    contextWarn: "세션 권고 기준",
    contextWarnHint: "250,000 토큰 = 250K. 기준을 초과하면 경고합니다. 0은 경고만 끄며 맥락 값과 새 세션 버튼은 유지합니다.",
    tokens: "토큰",
    desk: "Desk 동작",
    deskGuide: "Desk 작업 지침 붙이기",
    deskGuideHint: "AI 호출에 공통 작업 지침을 함께 보냅니다.",
    deskMemory: "Desk 메모리 사용",
    deskMemoryHint: "AI가 정해진 폴더의 메모리를 읽고 기록합니다.",
    memoryDir: "메모리 폴더",
    memoryDirPlaceholder: "비우면 데이터 루트의 memory/",
    installedAi: "설치된 AI",
    runRules: "실행 기준",
    claudeApiHelp: "Claude API 사용법",
    claudeApiDescription: "키를 받아서 환경 변수 이름 ADESK_ANTHROPIC_API_KEY로 등록하세요.",
    antigravityAllowed: "Antigravity 허용",
    antigravityAllowedDescription: "Google 약관에서 외부 앱이 Antigravity에 작업을 보내는 사용에 대한 안내가 일관적이지 않습니다. 계정이 정지될 가능성이 있습니다. 끄면 Antigravity는 앱의 자동 선택에서 빠지고 직접 작업합니다.",
    noKey: "키 없음",
    stepContinue: "다음 단계 계속·실행자 제외 기준",
    stepContinueHint: "5시간 사용량의 남은 양이 이보다 적으면 다음 단계를 멈추고 그 실행자를 뺍니다.",
    noOutput: "작업 무출력 알림",
    noOutputHint: "이 시간 동안 출력이 없으면 알립니다. 0이면 끕니다.",
    seconds: "초",
    maxRunning: "동시 위임 수",
    maxRunningHint: "한 대화방에서 동시에 실행하는 위임 수입니다. 높이면 사용량이 빨리 줄고 PC 부하가 커집니다.",
    count: "개",
    reviewInterval: "중개 AI 확인 간격",
    reviewIntervalHint: "0이면 끕니다.",
    save: "저장하기"
  };

  texts.settingsCli = {
    install: "설치",
    login: "로그인",
    installedVersion: function (version) { return "설치 버전 " + version; },
    actionError: "CLI 동작 실행에 실패했습니다.",
    actionFailed: "CLI 동작 오류: "
  };
})();
