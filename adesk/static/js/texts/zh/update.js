(function () {
  "use strict";

  const { texts } = window.ADesk;

  texts.updatePrompt = {
    waiting: "正在等待关闭应用并更新。",
    waitingClose: "点击关闭将取消更新并关闭应用。",
    offer: function (version, current) { return "有新版本 " + version + " 可用。当前版本 " + current + "。"; },
    downloading: function (version, percent) { return "正在下载新版本 " + version + "。" + percent + "%"; },
    failed: "更新失败。",
    failedHint: "请重试或稍后更新。仍可继续使用应用。",
    installHint: "关闭应用并在终端中运行以下命令即可安装新版本。设置和记录会保留。",
    copyCommand: "复制命令",
    copied: "已复制",
    copyFailed: "复制命令失败。",
    retry: "重试",
    start: "更新",
    later: "稍后",
    close: "关闭"
  };
})();
