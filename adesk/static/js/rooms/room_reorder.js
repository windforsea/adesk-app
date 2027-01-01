(function () {
  "use strict";

  const { common, rooms } = window.ADesk;

  function folderOrder(entries, root) {
    return Array.from(new Set(entries.filter(entry => entry.root === root).map(entry => entry.id)));
  }

  function bindReorder(handle, element, entries, id, root) {
    const drag = common.createDragGesture();
    let held = false;
    handle.addEventListener("click", function (event) {
      if (drag.consumeClick(event) || (held && event.detail !== 0)) {
        held = false;
        event.preventDefault();
        event.stopImmediatePropagation();
      }
    }, true);
    handle.addEventListener("pointerdown", function (event) {
      if (!common.isRemotePhone()) begin(event, false);
    });
    handle.addEventListener("touchstart", function (event) {
      if (common.isRemotePhone() && event.touches.length === 1) begin(event, true);
    }, { passive: true });
    function begin(event, phone) {
      held = false;
      if (event.button !== undefined && event.button !== 0) return;
      if (event.target.closest("button, input, .menu") && !event.target.closest(".project-collapse-toggle")) return;
      if (phone && event.target.closest(".collapse-chevron")) return;
      if (!entries.some(entry => entry.element === element && !entry.pinned)) return;
      const start = phone ? event.touches[0] : event;
      const list = document.getElementById("room-list");
      const snapshot = entries.slice();
      function unchanged() {
        return handle.isConnected !== false && snapshot.length === entries.length && snapshot.every((item, i) =>
          item.element === entries[i].element && item.root === entries[i].root && item.pinned === entries[i].pinned);
      }
      let target = null;
      let after = false;
      drag.start(event, null);
      let ghost = null;
      let frame = null;
      let last = start;
      function lift() {
        ghost = common.createDragGhost(handle, start);
        handle.classList.add("drag-source");
        ghost.move(last);
      }
      function showTarget(next, nextAfter) {
        if (target && next && target.element === next.element && after === nextAfter) return;
        if (target) target.element.classList.remove(after ? "reorder-after" : "reorder-before");
        target = next;
        after = nextAfter;
        if (target) target.element.classList.add(after ? "reorder-after" : "reorder-before");
      }
      function locateTarget() {
        const lastY = last.clientY;
        if (phone) {
          const box = list.getBoundingClientRect();
          if (last.clientX < box.left || last.clientX > box.right || lastY < box.top || lastY > box.bottom) return {};
        }
        for (const entry of entries) {
          const rect = entry.element.getBoundingClientRect();
          if (lastY < rect.top || lastY > rect.bottom) continue;
          if (entry.element === element) break;
          return { entry: entry, after: Boolean(entry.pinned || lastY >= (rect.top + rect.bottom) / 2) };
        }
        return { entry: null, after: false };
      }
      function updateTarget() {
        frame = null;
        if (!unchanged()) return finish({});
        if (phone && last !== start) {
          const box = list.getBoundingClientRect();
          if (last.clientX >= box.left && last.clientX <= box.right && last.clientY >= box.top && last.clientY <= box.bottom) {
            if (last.clientY < box.top + 32) list.scrollTop -= 8;
            else if (last.clientY > box.bottom - 32) list.scrollTop += 8;
          }
        }
        const next = locateTarget();
        showTarget(next.entry, next.after);
        if (phone) frame = common.raf(updateTarget);
      }
      function move(e) {
        if (!drag.matches(e) || !drag.passThreshold(e.clientY - start.clientY)) return;
        last = e;
        if (!ghost) lift();
        else ghost.move(e);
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
        const dropped = ghost && unchanged() && (e.type === "pointerup" || e.type === "touchend");
        const drop = dropped && frame !== null ? locateTarget() : { entry: target, after: after };
        showTarget(null, false);
        if (dropped) drag.end(e);
        else drag.cancel();
        if (!dropped || !drop.entry ||
            !entries.some(entry => entry.id === id && entry.element === element && !entry.pinned)) return;
        const destination = entries.find(entry => entry.id === drop.entry.id && entry.element === drop.entry.element);
        if (!destination) return;
        const own = entries.find(entry => entry.id === id && entry.element === element);
        const order = entries.filter(entry => entry !== own);
        order.splice(order.indexOf(destination) + (drop.after || destination.pinned ? 1 : 0), 0, own);
        const shown = root === null ? [] : folderOrder(order, root);
        if (root === null ? order.every((entry, i) => entry === entries[i])
          : shown.join("\n") === folderOrder(entries, root).join("\n")) return;
        try {
          if (root === null) {
            await common.invokeBridge("reorder_projects", rooms._fullProjectReorderList(order.map(entry => entry.id)));
          } else {
            const rest = rooms._folderRoomIds(root).filter(value => !shown.includes(value));
            await common.invokeBridge("reorder_rooms", root, shown.concat(rest));
          }
        } catch (err) {
          common.showInputError(err);
        }
        if (root !== null) {
          try {
            common.renderUI(await common.invokeBridge("get_state"));
          } catch (err) {
            common.showInputError(err);
          }
        }
        await rooms.refreshProjectChats();
      }
      function watchTouch() {
        const timer = window.setTimeout(function () {
          if (!unchanged()) return cancel();
          held = true;
          lift();
          frame = common.raf(updateTarget);
        }, 400);
        function cancel() { finish({}); }
        function checkTouches(e) {
          if (e.touches.length > 1) cancel();
        }
        function block(e) { e.preventDefault(); }
        function leave(e) {
          if (e.target === window) cancel();
        }
        function track(e) {
          if (e.touches.length !== 1 || e.touches[0].identifier !== start.identifier) return cancel();
          last = e.touches[0];
          if (!ghost) {
            if (Math.hypot(last.clientX - start.clientX, last.clientY - start.clientY) >= 8) cancel();
            return;
          }
          e.preventDefault();
          ghost.move(last);
        }
        function release(e) {
          if (ghost) e.preventDefault();
          last = e.changedTouches[0];
          finish(e);
        }
        function back(e) {
          e.preventDefault();
          cancel();
        }
        const listeners = [["touchmove", track], ["touchend", release], ["touchcancel", cancel],
          ["touchstart", checkTouches], ["blur", leave], ["contextmenu", block], ["adesk-reorder-back", back]];
        for (const [type, fn] of listeners) window.addEventListener(type, fn, { capture: true, passive: false });
        return function () {
          window.clearTimeout(timer);
          for (const [type, fn] of listeners) window.removeEventListener(type, fn, true);
        };
      }
      const unbind = phone ? watchTouch() : common.bindDragWindow({ move: move, up: finish, cancel: finish });
    }
  }

  rooms._bindReorder = bindReorder;
})();
