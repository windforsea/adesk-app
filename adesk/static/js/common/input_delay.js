(function () {
  "use strict";

  const { common } = window.ADesk;
  const SEND_METHOD = "record_input_delays";
  const INPUT_TYPES = new Set(["keydown", "input", "compositionupdate", "pointerdown", "click"]);
  const THRESHOLD_MS = 104;
  const SEND_INTERVAL_MS = 5000;
  const SETTLE_MS = 500;
  const SAME_PAINT_MS = 16;
  const RECENT_MS = 10000;
  const RECENT_LIMIT = 10;
  const HISTORY_LIMIT = 100;
  const BATCH_LIMIT = 20;

  const activities = [];
  const longTasks = [];
  const focusTimes = [];
  let pending = [];
  let requested = false;
  let active = false;
  let sendTimer = null;
  let lastSent = -SEND_INTERVAL_MS;

  function remember(list, value) {
    list.push(value);
    if (list.length > HISTORY_LIMIT) list.shift();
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
    return function () {
      const entry = { kind: "event", name: event.type, start, end: performance.now() };
      if (event.type === "STATE_CHANGED" && event.parts) {
        entry.parts = Object.keys(event.parts).concat(event.message_delta ? ["messages"] : []);
      }
      remember(activities, entry);
    };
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

  function describe(entry) {
    const start = entry.startTime;
    const end = start + entry.duration;
    const wait = entry.processingStart - start;
    const processing = entry.processingEnd - entry.processingStart;
    const row = {
      event: entry.name,
      duration_ms: entry.duration,
      input_delay_ms: wait,
      processing_ms: processing,
      presentation_ms: Math.max(0, entry.duration - wait - processing),
      since_focus_ms: null,
      recent: recentActivities(start, end)
    };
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
    pending = [];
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
      const index = pending.findIndex(other => Math.abs(other.startTime + other.duration - end) < SAME_PAINT_MS);
      if (index < 0) pending.push(entry);
      else if (entry.duration > pending[index].duration) pending[index] = entry;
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
    new window.PerformanceObserver(list => collect(list.getEntries()))
      .observe({ type: "event", durationThreshold: THRESHOLD_MS });
    window.addEventListener("focus", event => remember(focusTimes, event.timeStamp));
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

  common.inputDelay = { start: startWatch, trackCall, trackEvent };
})();
