(function () {
  "use strict";

  const { common, texts, remote } = window.ADesk;

  remote.pickFolder = function () {
    const labels = texts.remote.folders;
    const dialog = common.createNode(document.body, "dialog", null, "modal-card confirm-dialog remote-folder-dialog");
    const header = common.createNode(dialog, "header", null, "modal-header");
    const title = common.createNode(header, "h2", labels.title, "modal-title");
    title.id = "remote-folder-title";
    dialog.setAttribute("aria-labelledby", title.id);
    const body = common.createNode(dialog, "div", null, "modal-body");
    const location = common.createNode(body, "div", null, "remote-folder-location");
    const input = common.createNode(location, "input", null, "form-input remote-folder-path");
    input.type = "text";
    input.spellcheck = false;
    input.enterKeyHint = "go";
    input.setAttribute("aria-label", labels.path);
    const button = (parent, text, className) => {
      const node = common.createNode(parent, "button", text, className);
      node.type = "button";
      return node;
    };
    const go = button(location, labels.go, "btn btn-secondary btn-sm remote-folder-go");
    const up = button(location, labels.up, "btn btn-secondary btn-sm remote-folder-up");
    const error = common.createNode(body, "div", null, "input-error-message remote-folder-error");
    error.setAttribute("role", "alert");
    error.hidden = true;
    const list = common.createNode(body, "div", null, "remote-folder-list");
    const footer = common.createNode(body, "div", null, "modal-footer");
    const cancel = button(footer, labels.cancel, "btn btn-secondary remote-folder-cancel");
    const choose = button(footer, labels.choose, "btn btn-primary remote-folder-choose");
    let current = "";
    let parent = null;
    let round = 0;
    let choosing = false;

    function render(folders) {
      list.textContent = "";
      if (!folders.length) common.createNode(list, "span", labels.empty, "settings-row-desc");
      folders.forEach(function (folder) {
        button(list, folder.name, "btn btn-secondary btn-sm remote-folder-item")
          .addEventListener("click", () => load(folder.path));
      });
    }

    async function load(path) {
      const mine = ++round;
      let result;
      try {
        result = await common.invokeBridge("list_folders", path);
      } catch (failure) {
        if (mine === round) {
          error.textContent = failure.message || String(failure);
          error.hidden = false;
        }
        return false;
      }
      if (mine !== round) return false;
      current = result.path;
      parent = result.parent;
      input.value = current;
      up.disabled = parent === null;
      choose.disabled = !current;
      error.hidden = true;
      render(result.folders);
      const first = list.querySelector("button");
      if (first) first.focus();
      return true;
    }

    up.disabled = true;
    choose.disabled = true;
    go.addEventListener("click", () => load(input.value.trim()));
    up.addEventListener("click", () => { if (parent !== null) load(parent); });
    input.addEventListener("input", () => { choose.disabled = !input.value.trim(); });
    input.addEventListener("keydown", function (event) {
      if (event.key !== "Enter") return;
      event.preventDefault();
      load(input.value.trim());
    });
    cancel.addEventListener("click", () => dialog.close(""));
    choose.addEventListener("click", async function () {
      if (choosing) return;
      choosing = true;
      try {
        const typed = input.value.trim();
        if (typed !== current && !await load(typed)) return;
        if (current && dialog.open) dialog.close("ok");
      } finally {
        choosing = false;
      }
    });
    dialog.addEventListener("keydown", function (event) {
      if (event.key === "Escape") event.stopPropagation();
    });

    return new Promise(function (resolve) {
      dialog.addEventListener("close", function () {
        round += 1;
        dialog.remove();
        resolve(dialog.returnValue === "ok" ? { ok: true, path: current } : { ok: false, cancelled: true });
      });
      dialog.showModal();
      load("");
    });
  };
})();
