(function () {
  "use strict";

  const { texts } = window.ADesk;

  texts.updatePrompt = {
    waiting: "アプリを閉じて更新するために待機しています。",
    waitingClose: "「閉じる」を押すと更新をキャンセルしてアプリを閉じます。",
    offer: function (version, current) { return "新しいバージョン " + version + " が利用できます。現在のバージョンは " + current + " です。"; },
    downloading: function (version, percent) { return "新しいバージョン " + version + " をダウンロードしています。 " + percent + "%"; },
    failed: "更新できませんでした。",
    failedHint: "再試行するか、後で更新してください。アプリは引き続き使えます。",
    installHint: "アプリを閉じてターミナルで次のコマンドを実行すると、新しいバージョンがインストールされます。設定と記録はそのまま残ります。",
    copyCommand: "コマンドをコピー",
    copied: "コピー済み",
    copyFailed: "コマンドをコピーできませんでした。",
    retry: "再試行",
    start: "更新",
    later: "後で",
    close: "閉じる"
  };
})();
