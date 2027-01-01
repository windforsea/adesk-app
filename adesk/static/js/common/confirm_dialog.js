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

  function openDialog(message, option, value) {
    const dialog = document.getElementById("confirm-dialog");
    const body = document.getElementById("confirm-dialog-message");
    const okButton = document.getElementById("confirm-dialog-ok");
    if (!dialog || !body) return Promise.resolve(false);
    ensureWired(dialog);
    return new Promise(function (resolve) {
      body.textContent = String(message ?? "");
      let settled = false;
      let checkbox;
      let input;
      function onEnter(event) {
        if (event.key !== "Enter" || event.isComposing || event.keyCode === 229) return;
        event.preventDefault();
        dialog.close("ok");
      }
      if (value !== undefined) {
        input = document.createElement("input");
        input.type = "text";
        input.className = "confirm-dialog-input";
        input.value = value;
        input.maxLength = 80;
        input.setAttribute("aria-label", String(message));
        input.addEventListener("keydown", onEnter);
        body.appendChild(input);
      }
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
        const accepted = dialog.returnValue === "ok";
        finish(input ? accepted && input.value : accepted && (checkbox?.checked ? "all" : true));
      }
      dialog.returnValue = "";
      dialog.addEventListener("close", onClose);
      dialog.showModal();
      const focus = input || (option ? document.getElementById("confirm-dialog-cancel") : okButton);
      if (focus) focus.focus();
    });
  }

  function enqueue(message, option, value) {
    const next = queue.then(function () { return openDialog(message, option, value); });
    queue = next.catch(function () {});
    return next;
  }

  function confirmDialog(message, option) {
    return enqueue(message, option);
  }

  function promptDialog(message, value) {
    return enqueue(message, undefined, value);
  }

  common.confirmDialog = confirmDialog;
  common.promptDialog = promptDialog;
})();
