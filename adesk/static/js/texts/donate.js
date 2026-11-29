(function () {
  "use strict";

  const { texts } = window.ADesk;

  texts.donate = {
    button: "개발자 후원하기.",
    tooltip: (hours, minutes) => [hours && hours + "시간", (minutes || !hours) && minutes + "분"]
      .filter(Boolean).join(" ") + "째 작업 중\n개발자 후원하기",
    title: "개발자 후원하기",
    close: "닫기",
    links: { ko_fi: "Ko-fi로 후원하기" },
    message: "후원해 주신 마음은 앱 발전을 위해 쓰입니다.",
    reminder: hours => hours + "시간째 작업 중입니다\n커피 한 잔 하며 쉬어 가세요"
  };
})();
