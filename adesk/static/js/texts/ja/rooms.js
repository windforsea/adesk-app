(function () {
  "use strict";

  const { texts } = window.ADesk;

  texts.projectTree = {
    readFailed: "構成を読み込めませんでした。",
    noProject: "先にプロジェクトを選択してください。",
    noMap: "mapping.adesk.mdがありません。すべてのファイルを未記載として表示します。",
    truncated: "ファイルが多いため、一部だけ表示します。",
    warnings: function (count) { return "マッピング形式の警告 " + count + "件"; }
  };

  texts.rooms = {
    noProject: "プロジェクト未選択",
    defaultProject: "既定のプロジェクト",
    defaultRoom: "ルーム",
    runningBlocked: "実行中のチャットに関連する項目は削除できません。",
    processUnknown: "関連プロセスの所有権または終了状態を確認できないため、削除できません。",
    refreshFailed: "プロジェクト一覧の更新に失敗しました: ",
    gitInitFailed: "Gitの初期化に失敗しました: ",
    empty: "ルームがありません。",
    archivedCount: function (count) { return "アーカイブ済みのチャット " + count + "件"; },
    titleLabel: "チャット名",
    selectFailed: "ルームを選択できませんでした。"
  };

  texts.roomTree = {
    failureRooms: function (count) { return "停止して確認が必要なチャット " + count + "件"; },
    decisionRooms: function (count) { return "決定待ちのチャット " + count + "件"; },
    unreadRooms: function (count) { return "新着メッセージがあるチャット " + count + "件"; },
    signalFailure: "実行が停止しました。確認が必要です。",
    signalQuestion: "質問への回答待ち",
    signalBoundary: "次のステップの選択待ち",
    signalPlan: "承認待ち",
    gitInitLabel: function (name) { return name + " プロジェクトのGitを初期化"; },
    gitInitBlocked: "プロジェクトの実行中または初期化中はGitリポジトリを作成できません。",
    gitInitHint: "このプロジェクトフォルダーにGitリポジトリを作成します。",
    addChatComputer: "このPCに新しいチャットを追加",
    addChatProject: "このプロジェクトに新しいチャットを追加",
    addChatComputerTip: "このPCで新しいルームを開きます。",
    addChatProjectTip: "このプロジェクトに新しいルームを開きます。",
    testBadgeTip: "テストが有効です。AIが作業を終える前にテストで検証します。",
    projectMenu: "プロジェクトメニュー",
    testToggle: "テスト",
    testToggleTip: "有効にすると、AIが変更した動作のテストを作成して実行します。次の修正でその動作に問題が生じると、テストの失敗でわかります。",
    archiveList: "アーカイブ一覧",
    delete: "削除",
    roomsToggle: function (name, expanded) { return name + (expanded ? "のチャット一覧を折りたたむ" : "のチャット一覧を展開"); },
    roomMenu: "ルームメニュー",
    archive: "アーカイブ",
    unarchive: "アーカイブを解除",
    quoteCount: function (count) { return "選択した引用 " + count + "件"; },
    autoHint: "ステップが完了するたびに使用量と実行AIを再評価し、自動で進めます。実装中の質問は中継AIが承認範囲内で判断し、作業を進めてから報告します。無効にすると推奨回答を表示し、続けるかどうかを確認します。",
    archivedHint: "アーカイブ済みのチャットです。",
    splitDamagedHint: "分割中に破損を検出しました。このルームをアーカイブして、新しいルームを開いてください。",
    branchTip: function (name) { return "ブランチ: " + name; },
    deleteRunning: "実行中の作業を中断して削除しますか？",
    deletePending: function (count) { return "待機中の申請" + count + "件を却下して削除しますか？"; }
  };
})();
