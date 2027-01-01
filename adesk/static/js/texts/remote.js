(function () {
  "use strict";

  const { texts } = window.ADesk;

  texts.remote = {
    cliLoginNotice: "로그인 창은 상대 PC에서 열립니다.",
    disconnected: "PC와 연결이 끊겼습니다. 다시 연결하는 중입니다.",
    revoked: "이 기기의 등록이 해제됐습니다. PC에서 다시 등록하세요.",
    requestFailed: "PC에 요청을 보내지 못했습니다.",
    sendMenu: "전송 메뉴",
    openHere: "이 기기에서 열기",
    folders: {
      title: "폴더 고르기",
      path: "폴더 경로",
      go: "이동",
      up: "위 폴더",
      empty: "하위 폴더가 없습니다.",
      choose: "이 폴더 선택",
      cancel: "취소"
    },
    settings: {
      disconnectWarning: "이 작업을 하면 지금 접속이 끊길 수 있습니다.",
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
      pcKey: "PC용 키",
      pcKeyHint: "들고 나간 PC에서 나중에 등록하는 키입니다. 7일 안에 한 번 쓸 수 있고 앱을 다시 켜도 유지됩니다. 새로 만들거나 원격 접속을 끄면 이전 키는 쓸 수 없습니다.",
      pcKeyWarning: "이 키를 가진 사람은 이 PC를 전체 관리할 수 있습니다.",
      pcKeyCopyHint: "만든 직후에만 복사할 수 있습니다. 설정 창을 닫은 뒤에는 새로 만드세요.",
      pcKeyRegistered: "이미 등록한 PC는 키가 다시 필요하지 않습니다.",
      newPcKey: "키 만들기",
      cancelPcKey: "키 취소",
      duration: function (days, hours, minutes) {
        return days ? days + "일 " + hours + "시간" : hours ? hours + "시간 " + minutes + "분" : minutes + "분";
      },
      devices: "등록된 기기",
      empty: "등록된 기기가 없습니다.",
      phone: "휴대폰",
      pc: "PC",
      connected: "접속 중",
      offline: "접속 안 함",
      lastSeen: function (text) { return "마지막 접속 " + text; },
      revoke: "해제",
      revokeAll: "모든 기기 해제",
      revokeAllConfirm: "모든 기기를 해제하고 원격 주소를 새로 만듭니다. 모든 기기를 다시 등록해야 합니다. 이 PC에서 접속하는 PC는 목록에 남습니다.",
      regionConfirm: "중계 리전을 바꾸면 원격 주소를 새로 만듭니다. 등록한 기기를 모두 다시 등록해야 합니다.",
      client: "다른 ADesk에 접속",
      clientName: "이 기기 이름",
      clientNameHint: "다른 기기에는 이 이름으로 보입니다.",
      invite: "등록 문자열",
      clientHint: "상대 PC의 「원격」 탭에서 복사한 문자열을 붙여 넣으세요. 한 번에 한 PC에 접속합니다.",
      connectNew: "등록하고 접속",
      connecting: "접속하는 중입니다.",
      open: "접속",
      targetRevoked: "상대 PC에서 해제됨"
    }
  };
})();
