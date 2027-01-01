(function () {
  "use strict";

  const { texts } = window.ADesk;

  texts.cliPanel = {
    stopRelayConfirm: "中継CLIを閉じると、子CLIも閉じます。閉じますか？",
    stopFailed: "CLIの終了に失敗しました。",
    waveTitle: function (steps) { return "ステップ" + steps.join("·") + "を同時実行"; },
    wavePhases: { delegate: "委任中", verify: "検証中", report: "報告中" },
    waveStop: "グループ全体を停止"
  };

  texts.cliTree = {
    statuses: { running: "実行中", command_wait: "バックグラウンドで待機中", queued: "準備中", relaying: "待機中", cleanup: "整理中", ended: "整理中" }
  };

  texts.managedPrograms = {
    role: "プログラム",
    statuses: {
      starting: "起動中",
      running: "実行中",
      stopping: "停止処理中",
      exited: "終了済み",
      failed: "実行失敗",
      stop_failed: "停止失敗"
    },
    stop: "停止",
    stopping: "停止処理中",
    stopIcon: "×",
    stopTarget: function (name, action) { return ["プログラム", name, action].filter(Boolean).join(" "); },
    stopFailed: "プログラムの停止に失敗しました。",
    otherProject: function (project, room) { return [project, room].filter(Boolean).join(" · "); },
    requestKinds: {
      response_save_failed: "応答の保存に失敗",
      rejected: "リクエスト拒否",
      duplicate: "重複したリクエスト",
      failed: "実行失敗",
      invalid: "リクエストの形式エラー",
      expired: "リクエストの期限切れ",
      cancelled: "リクエストのキャンセル"
    },
    reusedLabel: "すでに実行中",
    responseSaveFailedSuffix: "応答の保存に失敗",
    dismiss: "閉じる",
    dismissLabel: function (kind, name) { return [kind, name, "閉じる"].filter(Boolean).join(" "); },
    foldMore: function (count) { return "+" + count; },
    foldToggle: function (count, expanded) { return expanded ? "プログラムの行を折りたたむ" : "折りたたんだプログラムの行を" + count + "件展開"; },
    tooltip: {
      origin: "呼び出し元",
      purpose: "用途",
      executable: "実行ファイル",
      args: "引数",
      cwd: "作業フォルダー",
      pid: "PID",
      error: "エラー",
      responseError: "応答の保存エラー"
    }
  };
})();
