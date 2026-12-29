(function () {
  "use strict";

  const { chat } = window.ADesk;
  function feedItemKey(item) {
    if (item.type === "archive_divider") return "a:" + item.data.file;
    return (item.type === "proposal" ? "p:" : "m:") + item.data.id;
  }
  function alwaysVisible(item) {
    return item.type === "live_progress" || (item.type === "message"
      && item.group.some(m => (m.task_question || {}).state === "waiting"
        || (m.status ? m.status === "progress" || m.status === "running" : m.progress === true)));
  }
  function proposalAfterStart(proposal, feedWindow) {
    if (!feedWindow || !(feedWindow.before > 0) || !feedWindow.start_at) return true;
    if (!proposal.created_at) return false;
    const pTime = Date.parse(proposal.created_at);
    const sTime = Date.parse(feedWindow.start_at);
    if (Number.isFinite(pTime) && Number.isFinite(sTime)) return pTime >= sTime;
    return String(proposal.created_at) >= String(feedWindow.start_at);
  }
  function byTime(a, b) {
    return a.time - b.time;
  }
  function updateFeedOrder(cache, roomMessages, roomProposals, liveProgress, room) {
    const entries = new Map();
    const items = [];
    function append(records, type) {
      records.forEach(function (data) {
        const key = JSON.stringify([type, data.id]);
        const occurrences = entries.get(key) || [];
        const old = cache.entries.get(key)?.[occurrences.length];
        const seq = room?.hub && type === "message" && !data.hub_unsent ? data.hub_seq : null;
        const lane = room?.hub && type === "message" && data.hub_unsent ? "unsent" : seq ? "shared" : "timed";
        const date = data.created_at || 0;
        const item = old && old.date === date && old.seq === seq && old.lane === lane
          ? old : { type, date, time: new Date(date), seq, lane };
        item.data = data;
        occurrences.push(item);
        entries.set(key, occurrences);
        items.push(item);
      });
    }
    append(roomMessages, "message");
    append(roomProposals, "proposal");
    append(liveProgress, "live_progress");
    cache.entries = entries;
    if (items.length === cache.input.length && items.every((item, i) => item === cache.input[i])) {
      return cache.ordered;
    }
    cache.input = items;
    const timed = items.filter(item => item.lane === "timed").sort(byTime);
    if (!room?.hub) return (cache.ordered = timed);
    const shared = items.filter(item => item.lane === "shared").sort((a, b) => a.seq - b.seq);
    const base = shared.concat(items.filter(item => item.lane === "unsent"));
    const after = Array.from({ length: base.length + 1 }, () => []);
    const suffixTimes = [];
    let earliest = Infinity;
    for (let i = base.length - 1; i >= 0; i--) {
      const time = +base[i].time;
      earliest = Math.min(earliest, Number.isFinite(time) ? time : -Infinity);
      suffixTimes[i] = earliest;
    }
    timed.forEach(function (item) {
      let position = 0;
      let right = base.length;
      while (position < right) {
        const middle = Math.floor((position + right) / 2);
        if (suffixTimes[middle] > item.time) right = middle;
        else position = middle + 1;
      }
      after[position].push(item);
    });
    cache.ordered = after[0];
    base.forEach(function (item, index) {
      cache.ordered.push(item);
      after[index + 1].forEach(extra => cache.ordered.push(extra));
    });
    return cache.ordered;
  }

  function updateFeedGroups(ordered, worker, state, requests) {
    const settings = state.settings || {};
    const context = JSON.stringify([worker, settings.operator_name, settings.worker]);
    ordered.forEach(function (item) {
      if (item.type === "proposal") return;
      const msg = item.data;
      if (msg.status ? msg.status !== "progress" : msg.progress !== true) {
        item.groupInput = null;
        item.progressKey = null;
        return;
      }
      const request = requests.get(msg.request_id);
      const input = JSON.stringify([context, msg.system_notice, Array.isArray(msg.desk_requests),
        msg.status, msg.progress, msg.sender, msg.name, Boolean(msg.remote), msg.remote?.kind, msg.request_id,
        msg.run_id, msg.model, msg.call?.model, msg.effort, msg.call?.effort, request?.model, request?.effort,
        msg.delegation_item]);
      if (item.groupInput !== input) {
        item.groupInput = input;
        item.progressKey = chat._progressGroupKey(msg, worker, state);
      }
    });
    const grouped = [];
    for (let start = 0; start < ordered.length;) {
      const first = ordered[start];
      const key = first.progressKey || null;
      let end = start + 1;
      while (key && end < ordered.length && ordered[end].type === first.type && ordered[end].progressKey === key) end++;
      grouped.push({
        type: first.type, data: first.data, progressKey: key,
        group: first.type === "proposal" ? null : ordered.slice(start, end).map(item => item.data)
      });
      start = end;
    }
    return grouped;
  }

  chat._feedOrder = {
    feedItemKey, alwaysVisible, proposalAfterStart, updateFeedOrder, updateFeedGroups
  };
})();
