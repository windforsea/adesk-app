(function () {
  "use strict";

  const { common, texts, cli } = window.ADesk;

  const cliStatus = cli.cliStatus;

  function entryLabel(source, model, name) {
    return source && source.wave ? texts.cliPanel.waveTitle(source.wave.steps) : common.runnerName(model, name);
  }

  function requestEntry(raw, idx) {
    const children = (Array.isArray(raw.children) ? raw.children : []).map(function (c, cIdx) {
      const exec = (c && typeof c.executor === "object" && c.executor) ? c.executor : {};
      const cli = String((c && c.cli) || exec.cli || "CLI");
      const model = String((c && c.model) || exec.model || "");
      const effort = String((c && c.effort) || exec.effort || "");
      const childDisplay = cliStatus.resolveDisplayState({
        status: c && c.status,
        rawClass: c && c.class,
        processPhase: c && c.process_phase,
        cleanupStatus: c && c.cleanup_status
      });
      const itemId = String((c && (c.item_id || c.id)) || ("child-" + cIdx));
      return {
        itemId: itemId,
        requestId: String((c && c.request_id) || ""),
        kind: "delegation",
        cli: cli,
        model: model,
        effort: effort,
        label: entryLabel(c, model, cli),
        status: childDisplay.status,
        displayStatus: childDisplay.state,
        statusLabel: childDisplay.statusText,
        processPhase: childDisplay.processPhase,
        cleanupStatus: childDisplay.cleanupStatus
      };
    });

    const aiName = typeof common.agentDisplayName === "function"
      ? common.agentDisplayName(raw.ai || raw.agent_id || "AI")
      : String(raw.ai || raw.agent_id || "AI");
    const model = String(raw.model || "");
    const display = cliStatus.resolveDisplayState({
      status: raw.status,
      processPhase: raw.process_phase,
      cleanupStatus: raw.cleanup_status
    });
    return {
      requestId: String(raw.request_id || raw.id || ("req-" + idx)),
      runId: String(raw.run_id || ""),
      ai: aiName,
      model: model,
      effort: String(raw.effort || ""),
      label: entryLabel(raw, model, aiName),
      status: display.status,
      displayStatus: display.state,
      statusLabel: display.statusText,
      processPhase: display.processPhase,
      cleanupStatus: display.cleanupStatus,
      children: children
    };
  }

  cli.cliPanelTree = { requestEntry };
})();
