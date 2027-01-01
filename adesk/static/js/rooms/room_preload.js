(function () {
  "use strict";

  const { common, rooms } = window.ADesk;
  const MIN_REQUEST_INTERVAL = 5000;
  const requested = new Map();
  let signature = "";
  const attempted = new Set();
  let busy = false;
  let typingUntil = 0;
  let timer;

  function schedule(delay = 0) {
    if (busy) return;
    clearTimeout(timer);
    timer = setTimeout(function () {
      busy = true;
      if (window.requestIdleCallback) window.requestIdleCallback(loadNext);
      else loadNext();
    }, delay);
  }

  async function loadNext() {
    let delay = Infinity;
    try {
      if (rooms.getPendingChatSelection() || Date.now() < typingUntil || !common.isBackendReady()) {
        delay = Math.max(250, typingUntil - Date.now());
        return;
      }
      const cache = rooms.roomViewCache;
      const state = cache.confirmed();
      const root = common.projectRoot(state);
      const recent = cache.preloadRooms();
      const next = JSON.stringify([root, state.active_room_id, recent.map(r => [r.id, r.last_message_at])]);
      if (signature !== next) {
        signature = next;
        attempted.clear();
      }
      for (const [key, until] of requested) if (until <= Date.now()) requested.delete(key);
      for (const room of recent) {
        if (attempted.has(room.id)) continue;
        const accept = cache.preloadTarget(room);
        if (!accept) continue;
        const key = JSON.stringify([root, room.id]);
        const wait = (requested.get(key) || 0) - Date.now();
        if (wait > 0) {
          delay = Math.min(delay, wait);
          continue;
        }
        attempted.add(room.id);
        requested.set(key, Date.now() + MIN_REQUEST_INTERVAL);
        delay = 0;
        const result = await common.invokeBridge("peek_room_view", { project_root: root, room_id: room.id }).catch(() => null);
        if (result?.ok && !rooms.getPendingChatSelection()) accept(result);
        return;
      }
    } finally {
      busy = false;
      if (Number.isFinite(delay)) schedule(delay);
    }
  }

  rooms.scheduleRoomPreload = function () {
    if (!common.isBackendReady() || !window.pywebview?.api?.peek_room_view) return;
    schedule();
  };

  document.addEventListener("keydown", function () { typingUntil = Date.now() + 1000; }, true);
})();
