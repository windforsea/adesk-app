(function () {
  "use strict";

  const { texts } = window.ADesk;

  texts.remote = {
    disconnected: "PC와 연결이 끊겼습니다. 다시 연결하는 중입니다.",
    revoked: "이 기기의 등록이 해제됐습니다. PC에서 다시 등록하세요.",
    requestFailed: "PC에 요청을 보내지 못했습니다.",
    settings: {
      tab: "원격",
      access: "원격 접속",
      enable: "원격 접속 켜기",
      warning: "등록한 기기는 이 PC의 AI에게 작업을 시킬 수 있습니다.",
      awake: "켜 두는 동안 PC가 절전으로 들어가지 않습니다.",
      status: "상태",
      off: "꺼짐",
      opening: "여는 중",
      ready: "연결 가능",
      error: "오류",
      pairing: "기기 등록",
      pairingHint: "등록 코드는 한 번만 쓸 수 있습니다. 휴대폰 앱에서 QR을 읽거나 복사한 문자열을 붙여 넣으세요.",
      newCode: "등록 코드 만들기",
      copy: "복사",
      copied: "복사했습니다",
      copyFailed: "복사하지 못했습니다.",
      qr: "등록 QR",
      qrMissing: "QR을 만들 수 없습니다. 복사 버튼을 쓰세요.",
      remaining: function (text) { return "남은 시간 " + text; },
      devices: "등록된 기기",
      empty: "등록된 기기가 없습니다.",
      name: "기기 이름",
      phone: "휴대폰",
      pc: "PC",
      connected: "접속 중",
      offline: "접속 안 함",
      lastSeen: function (text) { return "마지막 접속 " + text; },
      revoke: "해제",
      revokeAll: "모든 기기 해제",
      revokeAllConfirm: "모든 기기를 해제하고 원격 주소를 새로 만듭니다. 모든 기기를 다시 등록해야 합니다.",
      regionConfirm: "중계 리전을 바꾸면 원격 주소를 새로 만듭니다. 등록한 기기를 모두 다시 등록해야 합니다.",
      client: "다른 ADesk에 접속",
      clientName: "내 이름",
      invite: "등록 문자열",
      clientHint: "상대 PC의 「원격」 탭에서 복사한 문자열을 붙여 넣으세요. 한 번에 한 PC에 접속합니다.",
      connectNew: "등록하고 접속",
      connecting: "접속하는 중입니다.",
      open: "접속",
      remove: "지우기",
      targetRevoked: "등록 해제됨"
    }
  };
})();
