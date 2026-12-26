(function () {
  "use strict";

  const { chat, common } = window.ADesk;
  let pending = Promise.resolve();
  let generation = 0;

  function setAnchor(state, reading) {
    if (!window.pywebview?.api?.set_feed_anchor) return;
    const first = (state.messages || []).find(m => m.room_id === state.active_room_id &&
      !m.deleted_at && !m.feed_hidden && !m.feed_progress);
    if (reading && !first) return;
    const payload = { project_root: common.projectRoot(state), room_id: state.active_room_id,
      start_id: reading ? first.id : null };
    pending = pending.then(() => common.invokeBridge("set_feed_anchor", payload))
      .catch(err => {
        if (err.result && !err.result.error) return;
        if (common.showInputError) common.showInputError(err);
      });
  }

  function capture(feed) {
    const top = feed.getBoundingClientRect().top;
    const nodes = Array.from(feed.children).filter(n => n.getAttribute("data-render-key"));
    const index = nodes.findIndex(n => n.getBoundingClientRect().bottom > top);
    if (index < 0) return {};
    return { anchor: nodes.slice(index).map(n => n.getAttribute("data-render-key")),
      before: nodes[index].getBoundingClientRect().top };
  }

  function restore(feed, roomId, anchor, before) {
    if (!anchor) return;
    const byKey = new Map(Array.from(feed.children, n => [n.getAttribute("data-render-key"), n]));
    const node = byKey.get(anchor.find(key => byKey.has(key)));
    const token = ++generation;
    let lastTop = feed.scrollTop;
    function adjust() {
      if (common.getCurrentState()?.active_room_id !== roomId || token !== generation || !node || node.parentElement !== feed || feed.scrollTop !== lastTop) return;
      feed.scrollTop += node.getBoundingClientRect().top - before;
      lastTop = feed.scrollTop;
    }
    adjust();
    if (window.requestAnimationFrame) window.requestAnimationFrame(function () {
      adjust();
      window.requestAnimationFrame(adjust);
    });
  }

  chat._feedScroll = { capture, restore, setAnchor, ready: () => pending };
})();
