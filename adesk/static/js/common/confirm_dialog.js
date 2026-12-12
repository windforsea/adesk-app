(function () {
  "use strict";

  const { common } = window.ADesk;
  let queue = Promise.resolve();
  let wired = false;

  function ensureWired(dialog) {
    if (wired) return;
    wired = true;
    dialog.addEventListener("keydown", function (event) {
      if (event.key === "Escape") event.stopPropagation();
    });
  }

  function openDialog(message) {
    const dialog = document.getElementById("confirm-dialog");
    const body = document.getElementById("confirm-dialog-message");
    const okButton = document.getElementById("confirm-dialog-ok");
    if (!dialog || !body) return Promise.resolve(false);
    ensureWired(dialog);
    return new Promise(function (resolve) {
      let settled = false;
      function finish(result) {
        if (settled) return;
        settled = true;
        dialog.removeEventListener("close", onClose);
        dialog.returnValue = "";
        resolve(result);
      }
      function onClose() {
        finish(dialog.returnValue === "ok");
      }
      dialog.returnValue = "";
      body.textContent = String(message ?? "");
      dialog.addEventListener("close", onClose);
      dialog.showModal();
      if (okButton) okButton.focus();
    });
  }

  function confirmDialog(message) {
    const next = queue.then(function () { return openDialog(message); });
    queue = next.catch(function () {});
    return next;
  }

  common.confirmDialog = confirmDialog;
})();
