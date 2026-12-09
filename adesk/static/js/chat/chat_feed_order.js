(function () {
  "use strict";

  const { chat } = window.ADesk;
  function feedItemKey(item) {
    if (item.type === "archive_divider") return "a:" + item.data.file;
    return (item.type === "proposal" ? "p:" : "m:") + item.data.id;
  }
  function groupFeedItems(items, worker, state) {
    const grouped = [];
    items.forEach(function (item) {
      const isMsgOrLive = item.type === "message" || item.type === "live_progress";
      const pKey = isMsgOrLive ? chat._progressGroupKey(item.data, worker, state) : null;
      const last = grouped[grouped.length - 1];
      if (pKey && last && last.type === item.type && last.progressKey === pKey) {
        last.group.push(item.data);
      } else {
        grouped.push({ type: item.type, data: item.data, group: isMsgOrLive ? [item.data] : null, progressKey: pKey });
      }
    });
    return grouped;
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
  function orderFeedItems(items, room) {
    if (!(room && room.hub)) return items.sort(byTime);
    const isUnsent = item => item.type === "message" && Boolean(item.data.hub_unsent);
    const isShared = item => item.type === "message" && !item.data.hub_unsent && Boolean(item.data.hub_seq);
    const base = items.filter(isShared).sort((a, b) => a.data.hub_seq - b.data.hub_seq)
      .concat(items.filter(isUnsent));
    const head = [];
    const after = base.map(() => []);
    items.filter(item => !isShared(item) && !isUnsent(item)).sort(byTime).forEach(function (item) {
      let index = base.length - 1;
      while (index >= 0 && base[index].time > item.time) index -= 1;
      (index < 0 ? head : after[index]).push(item);
    });
    return head.concat(...base.map((item, index) => [item, ...after[index]]));
  }
  function mergeSortedItems(items, previous, compare, positions) {
    const stableOrder = (a, b) => compare(a, b) || positions.get(a) - positions.get(b);
    const members = new Set(items);
    const retained = previous.filter(item => members.has(item));
    const retainedSet = new Set(retained);
    if (retained.some((item, index) => index > 0 && stableOrder(retained[index - 1], item) > 0)) {
      return items.sort(stableOrder);
    }
    const changed = items.filter(item => !retainedSet.has(item)).sort(stableOrder);
    const result = [];
    let index = 0;
    retained.forEach(function (item) {
      while (index < changed.length && stableOrder(changed[index], item) < 0) result.push(changed[index++]);
      result.push(item);
    });
    return result.concat(changed.slice(index));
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
    const positions = new Map(items.map((item, index) => [item, index]));
    const timed = items.filter(item => item.lane === "timed");
    cache.timed = timed.some(item => !Number.isFinite(+item.time))
      ? timed.sort(byTime) : mergeSortedItems(timed, cache.timed, byTime, positions);
    if (!room?.hub) return (cache.ordered = cache.timed);
    const shared = items.filter(item => item.lane === "shared");
    const bySequence = (a, b) => a.seq - b.seq;
    cache.shared = shared.some(item => !Number.isFinite(Number(item.seq)))
      ? shared.sort(bySequence) : mergeSortedItems(shared, cache.shared, bySequence, positions);
    const base = cache.shared.concat(items.filter(item => item.lane === "unsent"));
    const sameBase = cache.base && base.length === cache.base.length
      && base.every((item, index) => item === cache.base[index]);
    const after = Array.from({ length: base.length + 1 }, () => []);
    if (!sameBase) {
      cache.suffixTimes = [];
      let earliest = Infinity;
      for (let i = base.length - 1; i >= 0; i--) {
        const time = +base[i].time;
        earliest = Math.min(earliest, Number.isFinite(time) ? time : -Infinity);
        cache.suffixTimes[i] = earliest;
      }
    }
    const placements = new Map();
    cache.timed.forEach(function (item) {
      let position = sameBase ? cache.placements.get(item) : undefined;
      if (position === undefined) {
        position = 0;
        let right = base.length;
        while (position < right) {
          const middle = Math.floor((position + right) / 2);
          if (cache.suffixTimes[middle] > item.time) right = middle;
          else position = middle + 1;
        }
      }
      placements.set(item, position);
      after[position].push(item);
    });
    cache.base = base;
    cache.placements = placements;
    cache.ordered = after[0];
    base.forEach(function (item, index) {
      cache.ordered.push(item);
      after[index + 1].forEach(extra => cache.ordered.push(extra));
    });
    return cache.ordered;
  }

  function updateFeedGroups(cache, ordered, worker, state, requests) {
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
    const groups = new Map();
    const grouped = [];
    for (let start = 0; start < ordered.length;) {
      const first = ordered[start];
      const key = first.progressKey || null;
      let end = start + 1;
      while (key && end < ordered.length && ordered[end].type === first.type && ordered[end].progressKey === key) end++;
      let cached = cache.groups.get(first);
      if (!cached || cached.entry.progressKey !== key || cached.members.length !== end - start
        || cached.members.some((item, index) => item !== ordered[start + index])) {
        const members = ordered.slice(start, end);
        cached = { members, entry: {
          type: first.type, data: first.data, progressKey: key,
          group: first.type === "proposal" ? null : members.map(item => item.data)
        } };
      } else {
        cached.entry.data = first.data;
        if (cached.entry.group) {
          cached.members.forEach((item, index) => { cached.entry.group[index] = item.data; });
        }
      }
      groups.set(first, cached);
      grouped.push(cached.entry);
      start = end;
    }
    cache.groups = groups;
    return grouped;
  }

  chat._feedOrder = {
    feedItemKey, groupFeedItems, alwaysVisible, proposalAfterStart, orderFeedItems, updateFeedOrder, updateFeedGroups
  };
})();
