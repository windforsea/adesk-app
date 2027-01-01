(function () {
  "use strict";

  const { texts } = window.ADesk;

  texts.donate = {
    button: "赞助开发者",
    tooltip: (hours, minutes) => "已工作 " + [hours && hours + "小时", (minutes || !hours) && minutes + "分钟"]
      .filter(Boolean).join(" ") + "\n赞助开发者",
    title: "赞助开发者",
    close: "关闭",
    links: { ko_fi: "通过 Ko-fi 赞助" },
    message: "您的赞助将用于改进本应用。",
    reminder: hours => "您已工作 " + hours + " 小时\n请喝杯咖啡休息一下"
  };
})();
