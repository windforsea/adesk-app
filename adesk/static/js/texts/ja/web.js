(function () {
  "use strict";

  const { texts } = window.ADesk;

  texts.artifacts = {
    statuses: { missing: "ファイルが削除されたか、まだ作成されていません。",
      preview_missing: "原本と同じフォルダーに必要なプレビューファイルがありません。",
      preview_stale: "プレビューが原本より古いため、内容が一致するかどうかは未確認です。",
      directory: "フォルダーはプレビューできません。", error: "ファイルを読み込めません。" },
    loading: "読み込み中",
    original: "原本: ",
    compare: "比較",
    compareOnTooltip: "比較を終了し、選択した画像を1枚表示します。",
    compareOffTooltip: "メイン画面で選択した画像を比較一覧に追加するモードです。",
    compareEmpty: "メイン画面の画像リンクをクリックして比較一覧に追加してください。",
    zoomIn: "画像を拡大",
    zoomOut: "画像を縮小",
    zoomInTooltip: "拡大（マウスホイールを上に回す）\nドラッグで移動 · ダブルクリックで画面に合わせる",
    zoomOutTooltip: "縮小（マウスホイールを下に回す）\nドラッグで移動 · ダブルクリックで画面に合わせる",
    removeCompare: "比較から除外",
    addressUnsupported: "この形式はアドレスバーで表示できません。",
    compareLimit: "比較できる画像は64枚までです。"
  };

  texts.remoteViewer = {
    button: "成果物を表示",
    title: "成果物",
    list: "成果物一覧",
    zoomIn: "拡大",
    zoomOut: "縮小",
    retry: "再試行",
    empty: "このチャットで表示できる成果物はありません。",
    unsupported: "この形式はリモート画面で開けません。"
  };

  texts.webWorkspace = {
    layoutFailed: "Web画面の配置に失敗しました。",
    geminiButton: "Gemini"
  };
})();
