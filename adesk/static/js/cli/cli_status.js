(function () {
  "use strict";

  const { texts, cli } = window.ADesk;


  function normalizeStatus(rawStatus, rawClass) {
    if (rawStatus === "relaying" || rawStatus === "queued" || rawStatus === "running" || rawStatus === "ended") {
      return rawStatus;
    }
    if (rawClass === "pending") return "queued";
    return "running";
  }

  function processPhaseLabel(phase) {
    const phases = texts.statusBar.phases;
    return Object.prototype.hasOwnProperty.call(phases, phase) ? phases[phase] : "";
  }

  function formatStatusLabel(status) {
    const statuses = texts.cliTree.statuses;
    return Object.prototype.hasOwnProperty.call(statuses, status) ? statuses[status] : statuses.running;
  }

  function resolveDisplayState(input) {
    const data = input && typeof input === "object" ? input : { status: input };
    const status = normalizeStatus(data.status, data.rawClass || data.class);
    const phase = String(data.processPhase || data.process_phase || "");
    const cleanupStatus = String(data.cleanupStatus || data.cleanup_status || "");
    const phaseLabel = processPhaseLabel(phase);

    let state;
    if (phase === "cleanup" || cleanupStatus === "unverified" || cleanupStatus === "unresolved" || status === "ended") {
      state = "cleanup";
    } else if (phase === "command_wait") {
      state = "command_wait";
    } else if (phase === "answering") {
      state = "running";
    } else if (status === "queued") {
      state = "queued";
    } else if (status === "relaying") {
      state = "relaying";
    } else {
      state = "running";
    }

    const dotClass = "status-" + state.replace(/_/g, "-");
    const label = formatStatusLabel(state);
    const statusText = phaseLabel || label;
    const isGreen = state === "running" || state === "command_wait";
    return {
      status: status,
      processPhase: phaseLabel ? phase : "",
      cleanupStatus: cleanupStatus,
      state: state,
      dotClass: dotClass,
      label: label,
      statusText: statusText,
      isGreen: isGreen
    };
  }

  function formatTooltip(name, input) {
    const display = (input && typeof input === "object" && input.dotClass && input.statusText)
      ? input
      : resolveDisplayState(input);
    const cleanName = String(name || "").trim();
    return cleanName ? (cleanName + " · " + display.statusText) : display.statusText;
  }

  function updateStatusDot(dot, entry) {
    const display = resolveDisplayState(entry);
    const name = entry && typeof entry === "object" ? (entry.label || entry.name || "") : "";
    const tooltip = formatTooltip(name, display);
    dot.className = "cli-status-dot " + display.dotClass;
    dot.setAttribute("data-status", display.status);
    dot.setAttribute("data-display-status", display.state);
    dot.setAttribute("data-tooltip", tooltip);
    dot.setAttribute("aria-label", tooltip);
    return dot;
  }

  function createStatusDot(entry) {
    return updateStatusDot(document.createElement("span"), entry);
  }

  cli.cliStatus = {
    normalizeStatus: normalizeStatus,
    processPhaseLabel: processPhaseLabel,
    formatStatusLabel: formatStatusLabel,
    resolveDisplayState: resolveDisplayState,
    formatTooltip: formatTooltip,
    updateStatusDot: updateStatusDot,
    createStatusDot: createStatusDot
  };
})();
