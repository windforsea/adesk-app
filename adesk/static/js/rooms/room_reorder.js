(function () {
  "use strict";

  const { common, rooms } = window.ADesk;

  function folderOrder(entries, root) {
    return Array.from(new Set(entries.filter(entry => entry.root === root).map(entry => entry.id)));
  }

  function bindReorder(handle, element, entries, id, root) {
    const drag = common.createDragGesture();
    handle.addEventListener("click", function (event) {
      if (drag.consumeClick(event)) {
        event.preventDefault();
        event.stopImmediatePropagation();
      }
    }, true);
    handle.addEventListener("pointerdown", function (event) {
      if (common.isRemoteScreen()) return;
      if (event.button !== undefined && event.button !== 0) return;
      if (event.target.closest("button, input") && !event.target.closest(".project-collapse-toggle")) return;
      if (entries.some(function (entry) { return entry.id === id && entry.pinned; })) return;
      const startY = event.clientY;
      let target = null;
      let after = false;
      drag.start(event, null);
      let ghost = null;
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
        if (!ghost) {
          ghost = common.createDragGhost(handle, event);
          handle.classList.add("drag-source");
        }
        ghost.move(e);
        if (frame === null) frame = common.raf(updateTarget);
        e.preventDefault();
      }
      async function finish(e) {
        if (!drag.matches(e)) return;
        unbind();
        if (ghost) {
          ghost.remove();
          handle.classList.remove("drag-source");
        }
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
        const own = entries.find(entry => entry.id === id && entry.element === element);
        const order = entries.filter(entry => entry.id !== id);
        order.splice(order.indexOf(destination) + (drop.after || destination.pinned ? 1 : 0), 0, own);
        const shown = root === null ? [] : folderOrder(order, root);
        if (root !== null && destination.root !== root && shown.join("\n") === folderOrder(entries, root).join("\n")) return;
        try {
          if (root === null) {
            await common.invokeBridge("reorder_projects", rooms._fullProjectReorderList(order.map(entry => entry.id)));
          } else {
            const rest = rooms._folderRoomIds(root).filter(value => !shown.includes(value));
            await common.invokeBridge("reorder_rooms", root, shown.concat(rest));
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
