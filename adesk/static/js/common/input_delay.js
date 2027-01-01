(function () {
  "use strict";

  const { common } = window.ADesk;
  const SEND_METHOD = "record_input_delays";
  const INPUT_TYPES = new Set(["keydown", "input", "compositionupdate", "pointerdown", "click"]);
  const MODIFIER_KEYS = new Set([
    "Shift", "Control", "Alt", "Meta", "AltGraph",
    "CapsLock", "NumLock", "ScrollLock",
    "HangulMode", "HanjaMode", "KanaMode", "KanjiMode", "ModeChange", "Lang1", "Lang2",
    "Fn", "FnLock", "Symbol", "SymbolLock"
  ]);
  const THRESHOLD_MS = 104;
  const SEND_INTERVAL_MS = 5000;
  const SETTLE_MS = 500;
  const SAME_PAINT_MS = 16;
  const RECENT_MS = 10000;
  const RECENT_LIMIT = 10;
  const HISTORY_LIMIT = 100;
  const BATCH_LIMIT = 20;
  const MATCH_MS = 1;
  const TIMER_INTERVAL_MS = 100;
  const TIMER_GAP_LIMIT_MS = 150;
  const STALL_MS = 300;

  const activities = [];
  const longTasks = [];
  const longFrames = [];
  const focusTimes = [];
  const inputMarks = [];
  const timerRuns = [];
  const timerGaps = [];
  const stateChanges = [];
  let probe = null;
  let frameQueue = [];
  let afterFrameBatches = [];
  let frameRequested = false;
  let frameChannel = null;
  let lastInputTime = null;
  let pulseTimer = null;
  let currentRun = null;
  let lastTick = null;
  let windowFocused = false;
  let windowVisible = true;
  const pending = [];
  let requested = false;
  let active = false;
  let sendTimer = null;
  let lastSent = -SEND_INTERVAL_MS;

  function remember(list, value) {
    list.push(value);
    if (list.length > HISTORY_LIMIT) list.shift();
  }

  function classifyKey(event) {
    if (event.type !== "keydown") return null;
    if (event.isComposing || event.key === "Process") return "composing";
    const key = event.key;
    if (typeof key !== "string") return "control";
    if (MODIFIER_KEYS.has(key)) return "modifier";
    if (Array.from(key).length === 1) return "text";
    return "control";
  }

  function ensureFrameChannel() {
    if (frameChannel || typeof window.MessageChannel !== "function") return frameChannel;
    const channel = new window.MessageChannel();
    channel.port1.onmessage = function () {
      const done = performance.now();
      const batch = afterFrameBatches.shift();
      if (!batch) return;
      batch.forEach(function (mark) {
        mark.frameEnd = done;
      });
    };
    frameChannel = channel;
    return frameChannel;
  }

  function onFrame() {
    const start = performance.now();
    const batch = frameQueue;
    frameQueue = [];
    frameRequested = false;
    batch.forEach(function (mark) {
      mark.frameStart = start;
    });
    const channel = ensureFrameChannel();
    if (channel) {
      afterFrameBatches.push(batch);
      channel.port2.postMessage(null);
    }
  }

  function queueFrame(mark) {
    if (typeof window.requestAnimationFrame !== "function") return;
    frameQueue.push(mark);
    if (frameRequested) return;
    frameRequested = true;
    window.requestAnimationFrame(onFrame);
  }

  function onInput(event) {
    const timeStamp = event.timeStamp;
    const idleBefore = lastInputTime === null ? null : Math.max(0, timeStamp - lastInputTime);
    lastInputTime = timeStamp;
    const mark = {
      type: event.type,
      timeStamp,
      idleBefore,
      keyGroup: classifyKey(event),
      frameStart: null,
      frameEnd: null
    };
    remember(inputMarks, mark);
    queueFrame(mark);
  }

  function recordTimerGap(now) {
    if (lastTick === null) return;
    const duration = now - lastTick;
    if (duration > TIMER_GAP_LIMIT_MS) {
      remember(timerGaps, { start: lastTick, end: now, duration });
    }
  }

  function onTimerTick() {
    const now = performance.now();
    if (!currentRun || document.hidden || !windowFocused) return;
    recordTimerGap(now);
    const expected = lastTick + TIMER_INTERVAL_MS;
    lastTick = now;
    if (now - expected >= STALL_MS) addDelay("timer", expected, now);
    if (probe !== null || typeof window.requestAnimationFrame !== "function") return;
    const run = currentRun;
    const requestedAt = performance.now();
    probe = window.requestAnimationFrame(function () {
      const start = performance.now();
      if (run !== currentRun) return;
      probe = null;
      if (!document.hidden && windowFocused && start - requestedAt >= STALL_MS) {
        addDelay("frame", requestedAt, start);
      }
    });
  }

  function stopTimer() {
    const now = performance.now();
    if (probe !== null) window.cancelAnimationFrame(probe);
    probe = null;
    if (pulseTimer !== null) {
      window.clearInterval(pulseTimer);
      pulseTimer = null;
    }
    if (currentRun) {
      currentRun.end = now;
      currentRun = null;
    }
    lastTick = null;
  }

  function startTimer() {
    stopTimer();
    if (!windowVisible || !windowFocused || document.hidden) return;
    const now = performance.now();
    lastTick = now;
    currentRun = { start: now, end: null };
    remember(timerRuns, currentRun);
    pulseTimer = window.setInterval(onTimerTick, TIMER_INTERVAL_MS);
  }

  function trackCall(method) {
    if (!active || method === SEND_METHOD) return null;
    const start = performance.now();
    return function (result) {
      const entry = { kind: "call", name: method, start, end: performance.now() };
      if (result && result.unchanged !== undefined) entry.unchanged = Boolean(result.unchanged);
      remember(activities, entry);
    };
  }

  function trackEvent(event) {
    if (!active || !event) return null;
    const start = performance.now();
    if (event.type === "STATE_CHANGED") {
      stateChanges.push(start);
      while (stateChanges[0] < start - RECENT_MS) stateChanges.shift();
    }
    return function () {
      const entry = { kind: "event", name: event.type, start, end: performance.now() };
      if (event.type === "STATE_CHANGED" && event.parts) {
        entry.parts = Object.keys(event.parts).concat(event.message_delta ? ["messages"] : []);
      }
      remember(activities, entry);
    };
  }

  function findMark(entry) {
    let matched = null;
    let bestDiff = MATCH_MS;
    inputMarks.forEach(function (mark) {
      if (mark.type !== entry.name) return;
      const diff = Math.abs(mark.timeStamp - entry.startTime);
      if (diff <= bestDiff) {
        bestDiff = diff;
        matched = mark;
      }
    });
    return matched;
  }

  function findTimerGap(start, end, now) {
    let maxGap = 0;
    timerGaps.forEach(function (gap) {
      if (gap.start < end && gap.end > start && gap.duration > maxGap) maxGap = gap.duration;
    });
    if (currentRun && lastTick !== null && lastTick < end && now > start) {
      const activeGap = now - lastTick;
      if (activeGap > TIMER_GAP_LIMIT_MS && activeGap > maxGap) maxGap = activeGap;
    }
    if (maxGap > 0) return Math.max(0, maxGap - TIMER_INTERVAL_MS);
    const covered = timerRuns.some(function (run) {
      return run.start <= start && (run.end === null || run.end >= end);
    });
    return covered ? 0 : null;
  }

  function findLongFrame(start, end) {
    let best = null;
    longFrames.forEach(function (frame) {
      if (frame.start < end && frame.end > start && (!best || frame.ms > best.ms)) best = frame;
    });
    if (!best) return null;
    return { ms: best.ms, render_ms: best.render_ms, blocking_ms: best.blocking_ms };
  }

  function rememberLongFrame(entry) {
    const start = entry.startTime;
    const duration = entry.duration;
    const end = start + duration;
    const renderStart = entry.renderStart;
    const renderMs = typeof renderStart === "number" && renderStart > 0
      ? Math.max(0, end - renderStart)
      : null;
    const blockingMs = typeof entry.blockingDuration === "number" ? entry.blockingDuration : null;
    remember(longFrames, { start, end, ms: duration, render_ms: renderMs, blocking_ms: blockingMs });
  }

  function recentActivities(from, to) {
    return activities
      .filter(item => item.end >= from - RECENT_MS && item.start <= to)
      .slice(-RECENT_LIMIT)
      .map(function (item) {
        const row = { kind: item.kind, name: item.name, ms: item.end - item.start, end_before_input_ms: from - item.end };
        if (item.parts) row.parts = item.parts;
        if (item.unchanged !== undefined) row.unchanged = item.unchanged;
        return row;
      });
  }

  function context(start, end) {
    const previous = inputMarks.filter(mark => mark.timeStamp < start).pop();
    const settings = common.getCurrentState()?.settings;
    return {
      start_ms: performance.timeOrigin + start,
      end_ms: performance.timeOrigin + end,
      has_input: inputMarks.some(mark => mark.timeStamp >= start && mark.timeStamp <= end),
      idle_before_ms: previous ? start - previous.timeStamp : null,
      key_group: previous?.keyGroup ?? null,
      state_changes: stateChanges.filter(at => at >= start - 1000 && at < start).length,
      pet_choice: settings?.pet_choice,
      reduced_motion: window.matchMedia("(prefers-reduced-motion: reduce)").matches
    };
  }

  function addDelay(name, startTime, end) {
    pending.push({ name, startTime, duration: end - startTime, context: context(startTime, end) });
    scheduleSend();
  }

  function describe({ entry, name, startTime: start, duration, context: details, mark }) {
    const now = performance.now();
    const end = start + duration;
    const row = {
      ...details,
      event: name,
      duration_ms: duration,
      since_focus_ms: null,
      frame_start_ms: mark && mark.frameStart !== null ? Math.max(0, mark.frameStart - mark.timeStamp) : null,
      frame_end_ms: mark && mark.frameEnd !== null ? Math.max(0, mark.frameEnd - mark.timeStamp) : null,
      timer_gap_ms: findTimerGap(start, end, now),
      long_frame: findLongFrame(start, end),
      age_ms: Math.max(0, now - start),
      recent: recentActivities(start, end)
    };
    if (entry) {
      row.has_input = true;
      row.idle_before_ms = mark ? mark.idleBefore : null;
      row.key_group = mark ? mark.keyGroup : null;
      row.input_delay_ms = entry.processingStart - start;
      row.processing_ms = entry.processingEnd - entry.processingStart;
      row.presentation_ms = Math.max(0, duration - row.input_delay_ms - row.processing_ms);
    }
    const focused = focusTimes.filter(at => at <= end).pop();
    if (focused !== undefined) row.since_focus_ms = Math.max(0, start - focused);
    const longest = longTasks
      .filter(task => task.startTime < end && task.startTime + task.duration > start)
      .reduce((most, task) => Math.max(most, task.duration), 0);
    if (longest) row.long_task_ms = longest;
    return row;
  }

  async function send() {
    sendTimer = null;
    lastSent = performance.now();
    const batch = pending.splice(0, BATCH_LIMIT);
    scheduleSend();
    try {
      await common.invokeBridge(SEND_METHOD, batch.map(describe));
    } catch (err) {
      console.debug(err);
    }
  }

  function scheduleSend() {
    if (sendTimer !== null || !pending.length) return;
    sendTimer = window.setTimeout(send, Math.max(SETTLE_MS, lastSent + SEND_INTERVAL_MS - performance.now()));
  }

  function collect(entries) {
    entries.forEach(function (entry) {
      if (!INPUT_TYPES.has(entry.name)) return;
      const end = entry.startTime + entry.duration;
      const index = pending.findIndex(other => other.entry && Math.abs(other.startTime + other.duration - end) < SAME_PAINT_MS);
      if (index >= 0 && entry.duration <= pending[index].duration) return;
      const { name, startTime, duration } = entry;
      const item = { entry, name, startTime, duration, context: context(startTime, end), mark: findMark(entry) };
      if (index < 0) pending.push(item);
      else pending[index] = item;
    });
    scheduleSend();
  }

  function observe() {
    const supported = window.PerformanceObserver && window.PerformanceObserver.supportedEntryTypes;
    if (!supported || !supported.includes("event")) return;
    if (supported.includes("longtask")) {
      new window.PerformanceObserver(function (list) {
        list.getEntries().forEach(task => remember(longTasks, task));
      }).observe({ type: "longtask" });
    }
    if (supported.includes("long-animation-frame")) {
      try {
        new window.PerformanceObserver(function (list) {
          list.getEntries().forEach(rememberLongFrame);
        }).observe({ type: "long-animation-frame" });
      } catch (err) {
        console.debug(err);
      }
    }
    INPUT_TYPES.forEach(function (type) {
      window.addEventListener(type, onInput, { capture: true, passive: true });
    });
    new window.PerformanceObserver(list => collect(list.getEntries()))
      .observe({ type: "event", durationThreshold: THRESHOLD_MS });
    window.addEventListener("focus", function (event) {
      remember(focusTimes, event.timeStamp);
      windowFocused = true;
      startTimer();
    });
    window.addEventListener("blur", function () {
      windowFocused = false;
      stopTimer();
    });
    document.addEventListener("visibilitychange", startTimer);
    windowFocused = !document.hasFocus || document.hasFocus();
    startTimer();
    active = true;
  }

  async function startWatch() {
    if (requested || common.isRemoteScreen()) return;
    requested = true;
    try {
      const answer = await common.invokeBridge(SEND_METHOD, []);
      if (answer && answer.enabled) observe();
    } catch (err) {
      console.debug(err);
    }
  }

  function setVisible(visible) {
    windowVisible = visible;
    if (active) startTimer();
  }

  common.inputDelay = { start: startWatch, trackCall, trackEvent, setVisible };
})();
