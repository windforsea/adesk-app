(function () {
  "use strict";

  const { common, texts, cli, rooms } = window.ADesk;


  const cliStatus = cli.cliStatus;

  const TEXTS = texts.cliPanel;
  const MAX_COLLAPSED_DOTS = 5;

  function fillCollapsedStatusDots(wrap, entries) {
    const list = Array.isArray(entries) ? entries : [];
    wrap.replaceChildren();
    wrap.className = "cli-collapsed-dots";
    wrap.setAttribute("data-count", String(list.length));
    wrap.hidden = list.length === 0;
    list.slice(0, MAX_COLLAPSED_DOTS).forEach(function (entry) {
      wrap.appendChild(cliStatus.createStatusDot(entry));
    });
    if (list.length > MAX_COLLAPSED_DOTS) {
      const more = document.createElement("span");
      more.className = "cli-collapsed-more";
      more.textContent = "+" + (list.length - MAX_COLLAPSED_DOTS);
      wrap.appendChild(more);
    }
    return wrap;
  }

  async function handleStopCli(requestId, itemId, hasChildren) {
    if (!itemId && hasChildren) {
      const confirmed = window.confirm(TEXTS.stopRelayConfirm);
      if (!confirmed) return false;
    }
    try {
      const res = itemId
        ? await common.invokeBridge("stop_cli", requestId, itemId)
        : await common.invokeBridge("stop_cli", requestId);
      if (res && res.ok === false) {
        common.showInputError(res.error || TEXTS.stopFailed);
        return false;
      }
      return true;
    } catch (err) {
      common.showInputError((err && err.message) ? err.message : String(err));
      return false;
    }
  }

  function applyCliRuns(runs) {
    const state = common.getCurrentState();
    if (state) {
      state.cli_runs = runs;
      rooms.renderRoomList(state);
    }
  }

  cli.stopCli = handleStopCli;
  cli.fillCollapsedStatusDots = fillCollapsedStatusDots;
  cli.applyCliRuns = applyCliRuns;
})();
