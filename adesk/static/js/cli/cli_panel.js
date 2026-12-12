(function () {
  "use strict";

  const { common, texts, cli, rooms } = window.ADesk;


  const cliStatus = cli.cliStatus;

  const TEXTS = texts.cliPanel;
  const MAX_COLLAPSED_DOTS = 5;

  function fillCollapsedStatusDots(wrap, entries) {
    const list = Array.isArray(entries) ? entries : [];
    if (!wrap.classList.contains("cli-collapsed-dots")) wrap.className = "cli-collapsed-dots";
    const count = String(list.length);
    if (wrap.getAttribute("data-count") !== count) wrap.setAttribute("data-count", count);
    if (wrap.hidden !== (list.length === 0)) wrap.hidden = list.length === 0;
    const visibleCount = Math.min(list.length, MAX_COLLAPSED_DOTS);
    const hasMore = list.length > MAX_COLLAPSED_DOTS;
    const childCount = visibleCount + Number(hasMore);
    while (wrap.children.length > childCount) wrap.children[wrap.children.length - 1].remove();
    for (let index = 0; index < visibleCount; index++) {
      const entry = list[index];
      const dot = wrap.children[index];
      const display = cliStatus.resolveDisplayState(entry);
      const tip = cliStatus.formatTooltip(entry.label || entry.name, display);
      if (!dot || !dot.classList.contains("cli-status-dot")) {
        wrap.insertBefore(cliStatus.createStatusDot(entry), dot || null);
        if (dot) dot.remove();
      } else if (dot.getAttribute("data-status") !== display.status ||
          dot.getAttribute("data-display-status") !== display.state || dot.getAttribute("data-tooltip") !== tip) {
        cliStatus.updateStatusDot(dot, entry);
      }
    }
    if (hasMore) {
      let more = wrap.children[MAX_COLLAPSED_DOTS];
      if (!more) {
        more = document.createElement("span");
        more.className = "cli-collapsed-more";
        wrap.appendChild(more);
      }
      const label = "+" + (list.length - MAX_COLLAPSED_DOTS);
      if (more.textContent !== label) more.textContent = label;
    }
    return wrap;
  }

  async function handleStopCli(requestId, itemId, hasChildren) {
    if (!itemId && hasChildren) {
      const confirmed = await common.confirmDialog(TEXTS.stopRelayConfirm);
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
