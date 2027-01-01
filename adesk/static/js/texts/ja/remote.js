(function () {
  "use strict";

  const { texts } = window.ADesk;

  texts.remote = {
    cliLoginNotice: "ログイン画面は相手のPCで開きます。",
    disconnected: "PCとの接続が切れました。再接続しています。",
    revoked: "このデバイスの登録が解除されました。PCで再登録してください。",
    requestFailed: "PCにリクエストを送信できませんでした。",
    sendMenu: "送信メニュー",
    openHere: "このデバイスで開く",
    folders: {
      title: "フォルダーを選択",
      path: "フォルダーのパス",
      go: "移動",
      up: "親フォルダー",
      empty: "サブフォルダーがありません。",
      choose: "このフォルダーを選択",
      cancel: "キャンセル"
    },
    settings: {
      disconnectWarning: "この操作で現在の接続が切れることがあります。",
      tab: "リモート",
      access: "リモート接続",
      enable: "リモート接続を有効にする",
      warning: "登録したデバイスからこのPCのAIに作業を依頼できます。",
      awake: "有効にしている間、PCはスリープ状態になりません。",
      status: "状態",
      off: "オフ",
      opening: "起動中",
      ready: "接続可能",
      error: "エラー",
      pairing: "デバイス登録",
      pairingHint: "登録コードは一度だけ使えます。スマートフォンのアプリでQRコードを読み取るか、コピーした文字列を貼り付けてください。",
      newCode: "登録コードを作成",
      copy: "コピー",
      copied: "コピーしました。",
      copyFailed: "コピーできませんでした。",
      qr: "登録用QRコード",
      qrMissing: "QRコードを作成できません。コピーボタンを使ってください。",
      remaining: function (text) { return "残り時間 " + text; },
      pcKey: "PC用キー",
      pcKeyHint: "持ち出したPCから後で登録するためのキーです。7日以内に一度だけ使えます。アプリを再起動しても有効です。新しいキーを作成するか、リモート接続を無効にすると、以前のキーは使えなくなります。",
      pcKeyWarning: "このキーを持っている人は、このPCを全面的に管理できます。",
      pcKeyCopyHint: "コピーできるのは作成直後だけです。設定画面を閉じた後は新しいキーを作成してください。",
      pcKeyRegistered: "登録済みのPCでは、再度キーを入力する必要はありません。",
      newPcKey: "キーを作成",
      cancelPcKey: "キーを取り消す",
      duration: function (days, hours, minutes) {
        return days ? days + "日 " + hours + "時間" : hours ? hours + "時間 " + minutes + "分" : minutes + "分";
      },
      devices: "登録済みのデバイス",
      empty: "登録済みのデバイスはありません。",
      phone: "スマートフォン",
      pc: "PC",
      connected: "接続中",
      offline: "未接続",
      lastSeen: function (text) { return "最終接続 " + text; },
      revoke: "登録解除",
      revokeAll: "すべてのデバイスの登録を解除",
      revokeAllConfirm: "すべてのデバイスの登録を解除し、リモートアドレスを新しく作成します。すべてのデバイスを再登録する必要があります。このPCから接続する相手のPCは一覧に残ります。",
      regionConfirm: "中継リージョンを変更すると、リモートアドレスを新しく作成します。登録済みのデバイスをすべて再登録する必要があります。",
      client: "別のADeskに接続",
      clientName: "このデバイスの名前",
      clientNameHint: "他のデバイスにはこの名前で表示されます。",
      invite: "登録文字列",
      clientHint: "相手のPCの「リモート」タブでコピーした文字列を貼り付けてください。同時に接続できるPCは1台だけです。",
      connectNew: "登録して接続",
      connecting: "接続しています。",
      open: "接続",
      targetRevoked: "相手のPCで登録解除済み"
    }
  };
})();
