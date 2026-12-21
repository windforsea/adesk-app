(function () {
  "use strict";

  const { common, rooms } = window.ADesk;

  function bindReorder(handle, element, entries, id, root) {
    const drag = common.createDragGesture();
    handle.addEventListener("click", function (event) {
      if (drag.consumeClick(event)) {
        event.preventDefault();
        event.stopImmediatePropagation();
      }
    }, true);
    handle.addEventListener("pointerdown", function (event) {
      if (event.button !== undefined && event.button !== 0) return;
      if (event.target.closest("button, input") && !event.target.closest(".project-collapse-toggle")) return;
      if (entries.some(function (entry) { return entry.id === id && entry.pinned; })) return;
      const startY = event.clientY;
      let target = null;
      let after = false;
      drag.start(event, null);
      let frame = null;
      let lastY;
      function showTarget(next, nextAfter) {
        if (target && next && target.element === next.element && after === nextAfter) return;
        if (target) target.element.classList.remove(after ? "reorder-after" : "reorder-before");
        target = next;
        after = nextAfter;
        if (target) target.element.classList.add(after ? "reorder-after" : "reorder-before");
      }
      function locateTarget() {
        for (const entry of entries) {
          const rect = entry.element.getBoundingClientRect();
          if (lastY < rect.top || lastY > rect.bottom) continue;
          if (entry.id === id) break;
          return { entry: entry, after: Boolean(entry.pinned || lastY >= (rect.top + rect.bottom) / 2) };
        }
        return { entry: null, after: false };
      }
      function updateTarget() {
        frame = null;
        const next = locateTarget();
        showTarget(next.entry, next.after);
      }
      function move(e) {
        if (!drag.matches(e) || !drag.passThreshold(e.clientY - startY)) return;
        lastY = e.clientY;
        if (frame === null) frame = common.raf(updateTarget);
        e.preventDefault();
      }
      async function finish(e) {
        if (!drag.matches(e)) return;
        unbind();
        if (frame !== null) common.cancelRaf(frame);
        const dropped = e.type === "pointerup";
        const drop = dropped && frame !== null ? locateTarget() : { entry: target, after: after };
        showTarget(null, false);
        if (dropped) drag.end(e);
        else drag.cancel();
        if (!dropped || !drop.entry ||
            !entries.some(entry => entry.id === id && entry.element === element && !entry.pinned)) return;
        const destination = entries.find(entry => entry.id === drop.entry.id && entry.element === drop.entry.element);
        if (!destination) return;
        const order = entries.map(function (entry) { return entry.id; }).filter(function (value) { return value !== id; });
        order.splice(order.indexOf(destination.id) + (drop.after || destination.pinned ? 1 : 0), 0, id);
        try {
          if (root === null) {
            await common.invokeBridge("reorder_projects", rooms._fullProjectReorderList(order));
          } else {
            await common.invokeBridge("reorder_rooms", root, order.concat(entries.hiddenIds || []));
            const state = await common.invokeBridge("get_state");
            common.renderUI(state);
          }
          await rooms.refreshProjectChats();
        } catch (err) {
          common.showInputError(err);
          await rooms.refreshProjectChats();
        }
      }
      const unbind = common.bindDragWindow({ move: move, up: finish, cancel: finish });
    });
  }

  rooms._bindReorder = bindReorder;
})();
