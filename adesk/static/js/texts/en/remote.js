(function () {
  "use strict";

  const { texts } = window.ADesk;

  texts.remote = {
    cliLoginNotice: "The login window opens on the remote PC.",
    disconnected: "Lost the connection to the PC. Reconnecting.",
    revoked: "This device is no longer registered. Register it again on the PC.",
    requestFailed: "Could not send the request to the PC.",
    sendMenu: "Send menu",
    openHere: "Open on this device",
    folders: {
      title: "Choose a folder",
      path: "Folder path",
      go: "Go",
      up: "Up",
      empty: "No subfolders.",
      choose: "Select this folder",
      cancel: "Cancel"
    },
    settings: {
      disconnectWarning: "This can end your current connection.",
      tab: "Remote",
      access: "Remote access",
      enable: "Turn on remote access",
      warning: "A registered device can make the AI on this PC do work.",
      awake: "While this is on, the PC does not go to sleep.",
      status: "Status",
      off: "Off",
      opening: "Opening",
      ready: "Ready to connect",
      error: "Error",
      pairing: "Register a device",
      pairingHint: "A registration code works once. Scan the QR code in the phone app, or paste the copied text.",
      newCode: "Create registration code",
      copy: "Copy",
      copied: "Copied",
      copyFailed: "Could not copy.",
      qr: "Registration QR code",
      qrMissing: "Could not create a QR code. Use the Copy button.",
      remaining: function (text) { return "Time left " + text; },
      pcKey: "PC key",
      pcKeyHint: "A key to register a PC that you take with you. It works once within 7 days and stays after the app restarts. A new key, or turning off remote access, ends the previous key.",
      pcKeyWarning: "Anyone with this key can fully control this PC.",
      pcKeyCopyHint: "You can copy the key only right after you create it. After you close Settings, create a new one.",
      pcKeyRegistered: "A PC that is already registered does not need a key again.",
      newPcKey: "Create key",
      cancelPcKey: "Cancel key",
      duration: function (days, hours, minutes) {
        return days ? days + " d " + hours + " h" : hours ? hours + " h " + minutes + " min" : minutes + " min";
      },
      devices: "Registered devices",
      empty: "No registered devices.",
      phone: "Phone",
      pc: "PC",
      connected: "Connected",
      offline: "Not connected",
      lastSeen: function (text) { return "Last connected " + text; },
      revoke: "Remove",
      revokeAll: "Remove all devices",
      revokeAllConfirm: "This removes every device and creates a new remote address. You must register every device again. PCs you connect to from here will stay on the list.",
      regionConfirm: "Changing the relay region creates a new remote address. You must register every device again.",
      client: "Connect to another ADesk",
      clientName: "This device name",
      clientNameHint: "Other devices see this name.",
      invite: "Registration text",
      clientHint: "Paste the text copied from the Remote tab on the other PC. You can connect to one PC at a time.",
      connectNew: "Register and connect",
      connecting: "Connecting.",
      open: "Connect",
      targetRevoked: "Revoked by the other PC"
    }
  };
})();
