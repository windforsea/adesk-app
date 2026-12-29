(function () {
  "use strict";

  const { common, rooms } = window.ADesk;

  const views = new Map();
  let projectRoot = "";
  let confirmed = null;
  let confirmedParts = null;
  let latestSeq = -1;

  function isStale(state) {
    return state && typeof state.publish_seq === "number" && state.publish_seq < latestSeq;
  }

  function remember(state) {
    if (!state || isStale(state)) return false;
    if (typeof state.publish_seq === "number") latestSeq = state.publish_seq;
    const root = common.projectRoot(state);
    if (projectRoot !== root) views.clear();
    projectRoot = root;
    confirmed = state;
    confirmedParts = Object.assign({}, state);
    const rooms = new Set((state.rooms || []).filter(r => !r.deleted_at).map(r => r.id));
    for (const id of views.keys()) if (!rooms.has(id)) views.delete(id);
    const id = state.active_room_id;
    if (rooms.has(id)) {
      views.delete(id);
      views.set(id, { messages: state.messages, blackboard: state.blackboard, feed_window: state.feed_window });
      if (views.size > 8) views.delete(views.keys().next().value);
    }
    return true;
  }

  function preview(state, root, id) {
    if (!state || root !== common.projectRoot(state) || root !== projectRoot || !views.has(id)) return null;
    if (!(state.rooms || []).some(r => r.id === id && !r.deleted_at)) return null;
    const view = views.get(id);
    views.delete(id);
    views.set(id, view);
    return Object.assign({}, state, view, {
      active_room_id: id,
      live_progress: [],
      rooms: (state.rooms || []).map(r => r.id === id ? Object.assign({}, r, { unread: 0, failure_unseen: false }) : r)
    });
  }

  function mergeMessages(delta, parts, known, versions) {
    const base = confirmedParts;
    const next = Object.assign({}, base, parts);
    if (delta.project_root !== common.projectRoot(base) || delta.room_id !== base.active_room_id ||
        delta.project_root !== common.projectRoot(next) || delta.room_id !== next.active_room_id ||
        !Number.isInteger(delta.revision) || delta.revision !== base.message_room_revision ||
        !Number.isInteger(next.message_room_revision) || next.message_room_revision < delta.revision ||
        !Number.isInteger(delta.messages) || delta.messages !== known.messages || !(versions.messages > delta.messages) ||
        !Number.isInteger(delta.window) || delta.window !== known.feed_window || !(versions.feed_window >= delta.window) ||
        !Number.isInteger(versions.messages) || !Number.isInteger(versions.feed_window) ||
        !base.feed_window || !next.feed_window || !Array.isArray(base.messages) || "messages" in parts ||
        !Array.isArray(delta.order) || !Array.isArray(delta.changed)) return null;
    const byId = new Map(base.messages.map(m => [m.id, m]));
    const order = new Set(delta.order);
    if (byId.size !== base.messages.length || order.size !== delta.order.length) return null;
    const seen = new Set();
    for (const m of delta.changed) {
      if (!m || typeof m.id !== "string" || !order.has(m.id) || seen.has(m.id)) return null;
      seen.add(m.id);
      byId.set(m.id, m);
    }
    const messages = delta.order.map(id => byId.get(id));
    return messages.every(Boolean) ? messages : null;
  }

  function mergeParts(event) {
    let parts = (event && event.parts) || {};
    if (isStale(parts)) return { stale: true };
    const versions = event.part_versions || {};
    const removed = Array.isArray(event.removed) ? event.removed : [];
    const known = confirmedParts && confirmedParts.part_versions;
    if (!known) return null;
    if (event.message_delta) {
      const messages = mergeMessages(event.message_delta, parts, known, versions);
      if (!messages || removed.some(key => key in versions)) return null;
      parts = Object.assign({}, parts, { messages });
    }
    for (const key of Object.keys(versions)) {
      if (!Object.prototype.hasOwnProperty.call(parts, key) && known[key] !== versions[key]) return null;
    }
    for (const key of Object.keys(known)) {
      if (!Object.prototype.hasOwnProperty.call(versions, key) && removed.indexOf(key) < 0) return null;
    }
    const next = Object.assign({}, confirmedParts, parts);
    removed.forEach(function (key) { delete next[key]; });
    next.part_versions = versions;
    return { state: next, changed: Object.keys(parts).concat(removed) };
  }

  common.configureStateCache({ held: function () { return confirmedParts; }, merge: mergeParts });

  rooms.roomViewCache = {
    remember: remember,
    isStale: isStale,
    mergeParts: mergeParts,
    preview: preview,
    confirmed: function () { return confirmed || common.getCurrentState(); }
  };
})();
