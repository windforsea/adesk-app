(function () {
  "use strict";

  const { common, texts, chat, cli } = window.ADesk;
  const stopPending = new Set();
  const cliStatus = cli.cliStatus;

  function validTime(value) {
    const t = Date.parse(value);
    return Number.isFinite(t) && t <= Date.now() ? t : null;
  }

  function lineStart(line) {
    return validTime(line.startedAt);
  }

  function lineWait(state, line) {
    const view = line.request ? chat._requestView(state, line.detailId) : {};
    const names = line.data.processPhase === "command_wait" && Array.isArray(view.processes) ? view.processes.filter(Boolean) : [];
    return names.length ? { text: texts.statusBar.wait(names[0], names.length - 1),
      title: (Array.isArray(view.commands) ? view.commands : []).join("\n") } : null;
  }

  function stopAction(line) {
    const t = texts.statusBar;
    if (line.run.live_input_interrupting) return t.interrupting;
    if (line.role === "task" && line.run.task_stop_waiting) return t.stepCancel;
    return line.wave ? texts.cliPanel.waveStop : t.stop;
  }

  function stopDisabled(line) {
    return !!line.run.live_input_interrupting || stopPending.has(line.key) || common.isBackendWaiting();
  }

  function lineDotInput(line) {
    return Object.assign({ label: line.name }, line.data);
  }

  function fillLine(state, row, line, withRole) {
    const label = row.querySelector(".working-label");
    const parts = chat._statusLineLabel(state, line, withRole);
    const text = parts.head + parts.name + parts.rest;
    const presentation = parts.badge ? [parts.head, parts.badge.className, parts.name, parts.rest] : [text];
    if (!label._workingPresentation || presentation.length !== label._workingPresentation.length
      || presentation.some((value, index) => value !== label._workingPresentation[index])) {
      label._workingPresentation = presentation;
      label.textContent = parts.badge ? "" : text;
      if (parts.badge) {
        if (parts.head) label.appendChild(document.createTextNode(parts.head));
        label.appendChild(parts.badge);
        if (parts.rest) label.appendChild(document.createTextNode(parts.rest));
      }
    }
    label.setAttribute("data-overflow-tooltip", line.summary ? text + "\n" + line.summary : text);
    const wait = row.querySelector(".working-wait");
    const waiting = lineWait(state, line);
    wait.textContent = waiting ? waiting.text : "";
    wait.hidden = !waiting;
    if (waiting && waiting.title) wait.setAttribute("title", waiting.title); else wait.removeAttribute("title");
    const elapsed = row.querySelector(".working-elapsed");
    const start = lineStart(line);
    elapsed.textContent = start === null ? "" : texts.statusBar.elapsed(Math.floor((Date.now() - start) / 1000));
    elapsed.hidden = !elapsed.textContent;
    const dot = row.querySelector(".cli-status-dot");
    if (dot) cliStatus.updateStatusDot(dot, lineDotInput(line));
  }

  function createStopButton(state, line) {
    const t = texts.statusBar;
    const stop = document.createElement("button");
    stop.type = "button";
    stop.className = "btn btn-icon btn-xs working-stop";
    stop.textContent = t.stopIcon;
    const pending = line.role === "chat" && (state.messages || []).some(message =>
      !message.deleted_at && (message.deliveries || []).some(item =>
        item.run_id === line.runId && item.kind === "live" && !item.reply_request_id));
    const target = t.stopTarget(line.wave ? "" : t.roles[line.role], line.name, stopAction(line)) + (pending ? t.stopCurrent : "");
    stop.setAttribute("aria-label", target);
    stop.setAttribute("data-tooltip", target);
    stop.setAttribute("data-request-id", line.requestId);
    if (line.itemId) stop.setAttribute("data-item-id", line.itemId);
    stop.disabled = stopDisabled(line);
    stop.addEventListener("click", function () {
      if (stopPending.has(line.key)) return;
      stopPending.add(line.key);
      stop.disabled = true;
      cli.stopCli(line.requestId, line.itemId, line.hasChildren).then(function (ok) {
        stopPending.delete(line.key);
        if (ok === false) stop.disabled = stopDisabled(line);
      });
    });
    return stop;
  }

  function createLine(state, line, withRole) {
    const row = document.createElement("div");
    row.className = "working-line";
    row.setAttribute("data-line-key", line.key);
    row.setAttribute("data-role", line.role);
    const dot = cliStatus.createStatusDot(lineDotInput(line));
    const label = document.createElement("span");
    label.className = "working-label";
    const side = document.createElement("span");
    side.className = "working-side";
    const wait = document.createElement("span");
    wait.className = "working-wait";
    const elapsed = document.createElement("span");
    elapsed.className = "working-elapsed";
    side.appendChild(wait);
    side.appendChild(elapsed);
    side.appendChild(createStopButton(state, line));
    const main = document.createElement("span");
    main.className = "working-main";
    main.appendChild(dot);
    main.appendChild(label);
    row.appendChild(main);
    row.appendChild(side);
    fillLine(state, row, line, withRole);
    return row;
  }

  function createFold(tabClass, moreText, toggleText) {
    let expanded = false;

    function apply(el, rows, animate) {
      const tab = el.querySelector("." + tabClass);
      rows.forEach(row => {
        if (!animate) {
          common.cancelSizeSlide(row, "height");
          row.hidden = !expanded;
        } else if (expanded) {
          if (row.hidden) row.hidden = false;
          common.slideSize(row, "height", 0, null, { fold: "open" });
        } else {
          if (row.hidden) return;
          common.slideSize(row, "height", null, 0, {
            fold: "close",
            onComplete: function () { row.hidden = true; }
          });
        }
      });
      if (!tab) return;
      tab.setAttribute("aria-expanded", String(expanded));
      tab.setAttribute("aria-label", toggleText(rows.length, expanded));
    }

    function createTab(el, rows, count) {
      const tab = document.createElement("button");
      tab.type = "button";
      tab.className = "btn btn-xs " + tabClass + " collapse-chevron";
      tab.textContent = moreText(count);
      tab.addEventListener("click", function () {
        expanded = !expanded;
        apply(el, rows, true);
      });
      return tab;
    }

    function reset() { expanded = false; }

    return { apply, createTab, reset };
  }

  const workingFold = createFold("working-fold",
    count => texts.statusBar.foldMore(count), (count, open) => texts.statusBar.foldToggle(count, open));

  function appendWorkingRows(el, state, lines) {
    const folded = [];
    const count = lines.filter(line => line.folded).length;
    if (!count) workingFold.reset();
    else el.appendChild(workingFold.createTab(el, folded, count));
    const withRole = lines.length > 1;
    lines.forEach(function (line) {
      const row = createLine(state, line, withRole);
      if (line.folded) folded.push(row);
      el.appendChild(row);
    });
    workingFold.apply(el, folded);
  }

  chat._appendWorkingRows = appendWorkingRows;
  chat._fillWorkingRow = fillLine;
  chat._lineStart = lineStart;
  chat._validTime = validTime;
  chat._createFold = createFold;
})();
