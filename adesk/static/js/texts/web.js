(function () {
  "use strict";

  const { texts } = window.ADesk;

  texts.artifacts = {
    statuses: { missing: "파일이 삭제되었거나 아직 생성되지 않았습니다.",
      preview_missing: "원본과 같은 폴더에 필요한 미리보기 파일이 없습니다.",
      preview_stale: "미리보기가 원본보다 오래되었습니다. 내용 일치는 확인되지 않았습니다.",
      directory: "폴더는 미리보기로 표시할 수 없습니다.", error: "파일을 읽을 수 없습니다." },
    loading: "로딩 중",
    original: "원본: ",
    compare: "비교",
    compareOnTooltip: "비교를 종료하고 선택한 이미지 하나를 표시합니다.",
    compareOffTooltip: "본창에서 선택한 이미지를 비교 목록에 추가하는 모드입니다.",
    compareEmpty: "본창의 이미지 링크를 눌러 비교에 추가하세요.",
    zoomIn: "이미지 확대",
    zoomOut: "이미지 축소",
    removeCompare: "비교에서 빼기",
    addressUnsupported: "이 형식은 주소창에서 표시할 수 없습니다.",
    compareLimit: "이미지 비교는 64개까지 지원합니다."
  };

  texts.webWorkspace = {
    layoutFailed: "웹 화면 배치 실패",
    geminiButton: "Gemini"
  };

  texts.extensionPanel = {
    fallbackWebInit: "웹페이지 화면을 만들지 못해 확장 기본 화면을 표시합니다.",
    fallbackWebNav: "웹페이지를 열지 못해 확장 기본 화면을 표시합니다.",
    showExtensionView: "확장 화면 보기",
    showWebView: "웹페이지 보기"
  };
})();
