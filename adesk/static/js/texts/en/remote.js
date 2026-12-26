(function () {
  "use strict";

  const { texts } = window.ADesk;

  texts.remote = {
    disconnected: "Lost the connection to the PC. Reconnecting.",
    revoked: "This device is no longer registered. Register it again on the PC.",
    requestFailed: "Could not send the request to the PC.",
    settings: {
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
      devices: "Registered devices",
      empty: "No registered devices.",
      name: "Device name",
      phone: "Phone",
      pc: "PC",
      connected: "Connected",
      offline: "Not connected",
      lastSeen: function (text) { return "Last connected " + text; },
      revoke: "Remove",
      revokeAll: "Remove all devices",
      revokeAllConfirm: "This removes every device and creates a new remote address. You must register every device again.",
      regionConfirm: "Changing the relay region creates a new remote address. You must register every device again.",
      client: "Connect to another ADesk",
      clientName: "My name",
      invite: "Registration text",
      clientHint: "Paste the text copied from the Remote tab on the other PC. You can connect to one PC at a time.",
      connectNew: "Register and connect",
      connecting: "Connecting.",
      open: "Connect",
      remove: "Delete",
      targetRevoked: "Registration removed"
    }
  };
})();
