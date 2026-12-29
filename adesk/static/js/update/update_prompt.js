(function () {
  "use strict";

  const { common, texts, update } = window.ADesk;

  const TEXTS = texts.updatePrompt;
  let current = { phase: "none", notice: "" };
  let busy = false;
  let copied = false;
  let bound = false;
  let revision = 0;

  function element(id) {
    return document.getElementById(id);
  }

  function percent(update) {
    const total = Number(update.total) || 0;
    if (total <= 0) return 0;
    return Math.min(100, Math.floor((Number(update.received) || 0) * 100 / total));
  }

  function describe(update) {
    const lines = [];
    if (update.phase === "waiting") {
      lines.push(TEXTS.waiting);
      (Array.isArray(update.blockers) ? update.blockers : []).forEach(function (item) {
        lines.push("· " + item);
      });
      lines.push(TEXTS.waitingClose);
      return lines.join("\n");
    }
    if (update.notice) lines.push(update.notice);
    if (update.phase === "offer") {
      lines.push(TEXTS.offer(update.version, update.current));
      if (update.command) lines.push(TEXTS.installHint, update.command);
    } else if (update.phase === "downloading") {
      lines.push(TEXTS.downloading(update.version, percent(update)));
    } else if (update.phase === "failed") {
      lines.push(update.error || TEXTS.failed);
      lines.push(TEXTS.failedHint);
    }
    return lines.join("\n");
  }

  function render(update) {
    if (update) { current = update; copied = false; revision += 1; }
    const bar = element("update-prompt-bar");
    if (!bar) return;
    const text = describe(current);
    const choosing = current.phase === "offer" || current.phase === "failed";
    const start = element("btn-update-start");
    const later = element("btn-update-later");
    const progress = element("update-prompt-progress");
    element("update-prompt-text").textContent = text;
    bar.style.display = text ? "flex" : "none";
    bar.classList.toggle("update-prompt-failed", current.phase === "failed");
    bar.classList.toggle("update-prompt-install", Boolean(current.command));
    if (start) {
      start.style.display = choosing ? "" : "none";
      start.textContent = current.command ? (copied ? TEXTS.copied : TEXTS.copyCommand)
        : current.phase === "failed" ? TEXTS.retry : TEXTS.start;
      start.disabled = busy;
    }
    if (later) {
      later.style.display = choosing || (current.notice && current.phase !== "downloading" && current.phase !== "started" && current.phase !== "waiting") ? "" : "none";
      later.textContent = choosing ? TEXTS.later : TEXTS.close;
      later.disabled = busy;
    }
    if (progress) {
      progress.style.display = current.phase === "downloading" ? "" : "none";
      progress.value = percent(current);
    }
  }

  async function call(method) {
    if (busy) return;
    busy = true;
    revision += 1;
    render();
    try {
      const result = await common.invokeBridge(method);
      busy = false;
      render(result && result.update);
    } catch (err) {
      busy = false;
      render();
      common.showInputError(err);
    }
  }

  async function copyCommand() {
    if (await common.copyText(current.command)) {
      copied = true;
      render();
    } else {
      common.showInputError(TEXTS.copyFailed);
    }
  }

  async function refresh() {
    const adapter = window.pywebview && window.pywebview.api;
    if (!adapter || typeof adapter.update_get_state !== "function") return;
    const seen = revision;
    try {
      const result = await adapter.update_get_state();
      if (seen !== revision || busy) return;
      if (result && result.update) render(result.update);
    } catch (err) {
      return;
    }
  }

  function setupUpdatePrompt() {
    if (bound) return;
    bound = true;
    const start = element("btn-update-start");
    const later = element("btn-update-later");
    if (start) start.addEventListener("click", function () {
      if (current.command) copyCommand();
      else call("update_start");
    });
    if (later) later.addEventListener("click", function () { call("update_later"); });
    window.addEventListener("pywebviewready", refresh);
    render();
    if (window.pywebview && window.pywebview.api) refresh();
  }

  update.renderUpdatePrompt = render;
  update.setupUpdatePrompt = setupUpdatePrompt;
})();
