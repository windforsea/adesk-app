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

  function openDialog(message, option) {
    const dialog = document.getElementById("confirm-dialog");
    const body = document.getElementById("confirm-dialog-message");
    const okButton = document.getElementById("confirm-dialog-ok");
    if (!dialog || !body) return Promise.resolve(false);
    ensureWired(dialog);
    return new Promise(function (resolve) {
      body.textContent = String(message ?? "");
      let settled = false;
      let checkbox;
      if (option) {
        const label = document.createElement("label");
        checkbox = document.createElement("input");
        checkbox.type = "checkbox";
        label.append(checkbox, " " + option);
        body.append("\n\n", label);
      }
      function finish(result) {
        if (settled) return;
        settled = true;
        dialog.removeEventListener("close", onClose);
        dialog.returnValue = "";
        resolve(result);
      }
      function onClose() {
        finish(dialog.returnValue === "ok" && (checkbox?.checked ? "all" : true));
      }
      dialog.returnValue = "";
      dialog.addEventListener("close", onClose);
      dialog.showModal();
      const focus = option ? document.getElementById("confirm-dialog-cancel") : okButton;
      if (focus) focus.focus();
    });
  }

  function confirmDialog(message, option) {
    const next = queue.then(function () { return openDialog(message, option); });
    queue = next.catch(function () {});
    return next;
  }

  common.confirmDialog = confirmDialog;
})();
