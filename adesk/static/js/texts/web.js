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
    zoomInTooltip: "확대 (마우스 휠 위로)\n끌어서 이동 · 더블 클릭으로 화면 맞춤",
    zoomOutTooltip: "축소 (마우스 휠 아래로)\n끌어서 이동 · 더블 클릭으로 화면 맞춤",
    removeCompare: "비교에서 빼기",
    addressUnsupported: "이 형식은 주소창에서 표시할 수 없습니다.",
    compareLimit: "이미지 비교는 64개까지 지원합니다."
  };

  texts.remoteViewer = {
    button: "결과물 보기",
    title: "결과물",
    list: "결과물 목록",
    zoomIn: "확대",
    zoomOut: "축소",
    retry: "다시 시도",
    empty: "이 대화에서 볼 수 있는 결과물이 없습니다.",
    unsupported: "이 형식은 원격 화면에서 열 수 없습니다."
  };

  texts.webWorkspace = {
    layoutFailed: "웹 화면 배치 실패",
    geminiButton: "Gemini"
  };
})();
