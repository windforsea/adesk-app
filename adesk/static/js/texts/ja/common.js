(function () {
  "use strict";

  const { texts } = window.ADesk;

  texts.confirm = {
    title: "確認",
    ok: "OK",
    cancel: "キャンセル",
    deleteRoom: "このルームのチャット、添付、申請、実行・委任記録と一時ファイルをすべて削除します。復元できません。削除しますか？",
    deleteProject: "一覧からプロジェクトを削除し、すべてのルームのチャット記録、添付、実行記録（adk/chat）を削除します。復元できません。",
    deleteAll: "ADeskデータをすべて削除（adkフォルダー全体）",
    deleteAllWarning: "このフォルダーの計画書、モジュールマップ、作業一覧と手動で追加したファイルまですべて削除します。復元できません。フォルダー全体を削除しますか？"
  };

  texts.validation = {
    urlWhitespace: "空白や制御文字を含めることはできません。",
    urlFormat: "有効なURL形式ではありません。",
    urlProtocol: "HTTPまたはHTTPSアドレスのみ許可されています。",
    urlHost: "ホスト名が必要です。",
    urlPort: "ポート番号が正しくありません。"
  };

  texts.cardParts = {
    sectionSaveFailed: "展開設定の保存失敗: "
  };

  texts.defaults = {
    worker: "作業者"
  };

  texts.input = {
    newChatTitle: "新しいチャット",
    noRoom: "ルームが選択されていません。",
    noRecipient: "宛先AIを選択するか、@メンションを指定してください。"
  };

  texts.markdown = {
    openProjectFile: "プロジェクトファイルを開く: "
  };

  texts.executorPick = {
    first: "第1候補",
    second: "第2候補",
    custom: "直接指定",
    company: "提供元",
    model: "モデル",
    effort: "レベル",
    newModel: "新モデル",
    cancel: "キャンセル"
  };

  texts.bridge = {
    notReady: "バックエンド接続の準備完了後に再リクエストしてください。",
    missingMethod: function (method) { return "該当機能のバックエンドはまだ接続されていません: " + method; },
    requestFailed: function (method) { return "リクエストを処理できませんでした: " + method; },
    connected: "バックエンド接続済み",
    connecting: "接続待機中...",
    connectFailedStatus: "接続失敗（再試行）",
    retry: "再試行",
    connectFailed: "バックエンド接続失敗: ",
    renderFailed: "画面を表示できませんでした: "
  };

  texts.layout = {
    restore: "元のサイズに戻す",
    maximize: "最大化"
  };

  texts.app = {
    recoveryLabel: "破損したプロジェクト状態の復旧",
    recoveryText: "破損した記録をルーム単位で分離できませんでした。新しい状態で開くと、元の状態ファイルを adk/chat/runtime/backups/state.damaged-<時刻>.bak.json にバックアップします。既存のルームフォルダーと添付フォルダーは削除せず、adk/chat/runtime/backups/reset-<時刻>/ の rooms/ と attachments/ に移動して保持します。バックアップを adk/chat/state.json にコピーし、rooms/ 内のフォルダーを adk/chat/ に、attachments/ 内のフォルダーを adk/chat/attachments/ に移動すると元の記録に戻せます。バックアップと保持フォルダーは「実行記録保管日数」を過ぎると削除されます。",
    recoveryOpen: "ルームを保持して新しい状態で開く",
    cancel: "キャンセル",
    olderStateLabel: "古い状態ファイルを検出",
    olderStateText: function (project, answers) {
      return (project ? "プロジェクト: " + project + "。" : "")
        + "古い状態ファイルを検出しました: 現在の内容を維持 / ディスクの内容を使用。現在の内容を維持するとディスクファイルをバックアップします。ディスクの内容を使用するとチャットが以前の状態に戻ります。"
        + (answers > 0 ? " まだ保存されていない回答" + answers + "件も失われます。" : "");
    },
    keepCurrent: "現在の内容を維持",
    useDisk: "ディスクの内容を使用",
    storageStopped: "保存が停止したため、チャットと変更を一時的に止めています。ディスク容量を確認してから状態を再読み込みできます。詳細はアプリデータフォルダーの storage_error.log を確認してください。",
    storageReload: "状態を再読み込み",
    closeFailed: "終了できませんでした。",
    forceClose: "\n\nそれでも終了しますか？まだ保存されていない情報は失われます。",
    quarantine: function (message, backupPath, quarantinePath) {
      return message + "\n元のバックアップ: " + backupPath + "\n隔離データ: " + quarantinePath + "\nバックアップを state.json にコピーすると戻せます。";
    },
    webUnsupported: "Webワークスペースに対応していない環境です。",
    webUnsupportedSlot: "Webワークスペース未対応環境",
    webLoading: "読み込み中..."
  };

  texts.page = {
    viewLabel: "表示",
    viewWorkspace: "Webワークスペース",
    planLabel: "計画書",
    badges: { Auto: "自動", Reset: "初期化", Hub: "共有", Keep: "アーカイブ" },
    devVersion: "開発版",
    toggleLeft: "左パネルを切り替え",
    toggleLeftTip: "チャット一覧を折りたたむか展開します。",
    roomTitleEdit: "チャット名を変更",
    webControls: "Web操作",
    planControls: "計画書操作",
    planButton: "計画書",
    mockPreview: "Mockプレビュー",
    windowControls: "ウィンドウ操作",
    minimize: "最小化",
    close: "閉じる",
    webWorkspace: "Webワークスペース",
    artifactToolbar: "成果物ナビゲーション",
    reload: "再読み込み",
    home: "ホーム",
    back: "戻る",
    forward: "進む",
    artifactAddress: "アドレスまたはプロジェクトファイルパス",
    artifactReveal: "場所を開く",
    artifactExternal: "外部ブラウザーで開く",
    artifactDock: "画像案ナビゲーション",
    artifactPrev: "前のファイル",
    artifactNext: "次のファイル",
    leftPanel: "ルームナビゲーション",
    computerToggle: "このコンピューター",
    computerToggleTip: "プロジェクトなしでこのコンピューター全体を扱います。（注意: 作業範囲の制限はありません）",
    sidebarTitle: "チャット",
    addProjectTip: "プロジェクトフォルダーをチャット一覧に追加します。",
    addProject: "新規追加",
    settingsTip: "アプリ環境とAI実行設定を管理します。",
    settings: "設定",
    newChatPlaceholder: "チャットタイトルを入力 (Enter)",
    cancel: "キャンセル",
    create: "作成",
    roomList: "ルーム一覧",
    chatPanel: "チャット本文",
    actions: "タスク",
    actionsResizer: "タスク欄の高さ調整",
    actionsResizerTip: "ドラッグしてタスク欄の高さを変更します。下端までドラッグするとカードをすべて表示します。",
    planReference: "参照計画:",
    clearPlanReference: "計画書の参照を解除",
    clearQuote: "チェック引用の選択を解除",
    attachments: "待機中の添付",
    composerLabel: "チャット入力欄",
    composerPlaceholder: "@cod, @clo, @agy, @grok でAIを呼び出せます",
    attachInput: "添付ファイルを選択",
    attachTip: "ファイルをチャットに添付します。(20MB)",
    attach: "ファイル添付",
    recipient: "宛先AI",
    resetTip: "作業・議論が終わるとセッションを自動で初期化します。",
    send: "送信",
    discussion: "複数AI議論",
    storageError: "保存が停止したため、チャットと変更を一時的に止めています。ディスク容量を確認するかアプリを再起動してください。詳細はアプリデータフォルダーの storage_error.log を確認してください。",
    blackboardStrip: "ブラックボードの表示とパネル幅を調整します。",
    blackboard: "ブラックボード",
    planClose: "計画を閉じる",
    projectTree: "プロジェクト構成",
    usageBar: "AI使用量",
    discussionTitle: "参加AIを選択",
    synthesizer: "取りまとめ担当（ステップ4）",
    startDiscussion: "議論開始"
  };
})();
