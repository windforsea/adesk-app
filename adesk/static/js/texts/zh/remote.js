(function () {
  "use strict";

  const { texts } = window.ADesk;

  texts.remote = {
    cliLoginNotice: "登录窗口将在对方电脑上打开。",
    disconnected: "与电脑的连接已断开。正在重新连接。",
    revoked: "此设备已取消注册。请在电脑上重新注册。",
    requestFailed: "未能向电脑发送请求。",
    sendMenu: "发送菜单",
    openHere: "在此设备打开",
    folders: {
      title: "选择文件夹",
      path: "文件夹路径",
      go: "前往",
      up: "上级文件夹",
      empty: "没有子文件夹。",
      choose: "选择此文件夹",
      cancel: "取消"
    },
    settings: {
      disconnectWarning: "此操作可能会断开当前连接。",
      tab: "远程",
      access: "远程访问",
      enable: "开启远程访问",
      warning: "已注册的设备可让此电脑上的 AI 执行任务。",
      awake: "开启期间，此电脑不会进入睡眠状态。",
      status: "状态",
      off: "已关闭",
      opening: "正在打开",
      ready: "可连接",
      error: "错误",
      pairing: "设备注册",
      pairingHint: "注册码仅可使用一次。请在手机应用中扫描二维码，或粘贴复制的字符串。",
      newCode: "生成注册码",
      copy: "复制",
      copied: "已复制",
      copyFailed: "复制失败。",
      qr: "注册二维码",
      qrMissing: "无法生成二维码。请使用复制按钮。",
      remaining: function (text) { return "剩余时间 " + text; },
      pcKey: "电脑密钥",
      pcKeyHint: "用于外出时稍后在另一台电脑上注册的密钥。7 天内可使用一次，重启应用后仍保留。重新生成或关闭远程访问后，旧密钥将失效。",
      pcKeyWarning: "持有此密钥的人可完全管理此电脑。",
      pcKeyCopyHint: "仅可在生成后立即复制。关闭设置窗口后请重新生成。",
      pcKeyRegistered: "已注册的电脑无需再次使用密钥。",
      newPcKey: "生成密钥",
      cancelPcKey: "取消密钥",
      duration: function (days, hours, minutes) {
        return days ? days + "天 " + hours + "小时" : hours ? hours + "小时 " + minutes + "分钟" : minutes + "分钟";
      },
      devices: "已注册设备",
      empty: "暂无已注册设备。",
      phone: "手机",
      pc: "电脑",
      connected: "已连接",
      offline: "未连接",
      lastSeen: function (text) { return "上次连接 " + text; },
      revoke: "取消注册",
      revokeAll: "取消所有设备注册",
      revokeAllConfirm: "将取消所有设备注册并重新生成远程地址。所有设备都需要重新注册。从此电脑主动连接的电脑将保留在列表中。",
      regionConfirm: "切换中继区域将重新生成远程地址。所有已注册设备都需要重新注册。",
      client: "连接到其他 ADesk",
      clientName: "此设备名称",
      clientNameHint: "其他设备将看到此名称。",
      invite: "注册字符串",
      clientHint: "请粘贴从对方电脑「远程」选项卡中复制的字符串。一次仅可连接一台电脑。",
      connectNew: "注册并连接",
      connecting: "正在连接。",
      open: "连接",
      targetRevoked: "对方电脑已取消注册"
    }
  };
})();
