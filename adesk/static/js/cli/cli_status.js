(function () {
  "use strict";

  const { texts, cli } = window.ADesk;

  const DISPLAY_STATUS = Object.freeze({
    QUEUED: "queued",
    RUNNING: "running",
    ENDED: "ended",
    RELAYING: "relaying"
  });
  const DISPLAY_STATUS_VALUES = Object.freeze(Object.values(DISPLAY_STATUS));


  function normalizeStatus(rawStatus, rawClass) {
    if (DISPLAY_STATUS_VALUES.includes(rawStatus)) {
      return rawStatus;
    }
    if (rawClass === "pending") return DISPLAY_STATUS.QUEUED;
    return DISPLAY_STATUS.RUNNING;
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
    if (phase === "cleanup" || cleanupStatus === "unverified" || cleanupStatus === "unresolved" || status === DISPLAY_STATUS.ENDED) {
      state = "cleanup";
    } else if (phase === "command_wait") {
      state = "command_wait";
    } else if (phase === "answering") {
      state = DISPLAY_STATUS.RUNNING;
    } else if (status === DISPLAY_STATUS.QUEUED) {
      state = DISPLAY_STATUS.QUEUED;
    } else if (status === DISPLAY_STATUS.RELAYING) {
      state = DISPLAY_STATUS.RELAYING;
    } else {
      state = DISPLAY_STATUS.RUNNING;
    }

    const dotClass = "status-" + state.replace(/_/g, "-");
    const label = formatStatusLabel(state);
    const statusText = phaseLabel || label;
    const isGreen = state === DISPLAY_STATUS.RUNNING || state === "command_wait";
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
    STATUS: DISPLAY_STATUS,
    normalizeStatus: normalizeStatus,
    processPhaseLabel: processPhaseLabel,
    formatStatusLabel: formatStatusLabel,
    resolveDisplayState: resolveDisplayState,
    formatTooltip: formatTooltip,
    updateStatusDot: updateStatusDot,
    createStatusDot: createStatusDot
  };
})();
