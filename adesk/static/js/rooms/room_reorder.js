(function () {
  "use strict";

  const { common, rooms } = window.ADesk;

  function bindReorder(handle, element, entries, id, root) {
    if (entries.some(function (entry) { return entry.id === id && entry.pinned; })) return;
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
      const startY = event.clientY;
      let target = null;
      let after = false;
      drag.start(event, null);
      function clear() {
        entries.forEach(function (entry) { entry.element.classList.remove("reorder-before", "reorder-after"); });
      }
      function move(e) {
        if (!drag.matches(e) || !drag.passThreshold(e.clientY - startY)) return;
        clear();
        target = entries.find(function (entry) {
          const rect = entry.element.getBoundingClientRect();
          return e.clientY >= rect.top && e.clientY <= rect.bottom;
        });
        if (!target || target.id === id) { target = null; return; }
        const rect = target.element.getBoundingClientRect();
        after = target.pinned || e.clientY >= (rect.top + rect.bottom) / 2;
        target.element.classList.add(after ? "reorder-after" : "reorder-before");
        e.preventDefault();
      }
      async function finish(e) {
        if (!drag.matches(e)) return;
        unbind();
        clear();
        if (e.type === "pointerup") drag.end(e);
        else drag.cancel();
        if (!target || e.type !== "pointerup") return;
        const order = entries.map(function (entry) { return entry.id; }).filter(function (value) { return value !== id; });
        order.splice(order.indexOf(target.id) + (after ? 1 : 0), 0, id);
        try {
          if (root === null) await common.invokeBridge("reorder_projects", rooms._fullProjectReorderList(order));
          else await common.invokeBridge("reorder_rooms", root, order.concat(entries.hiddenIds || []));
          const state = await common.invokeBridge("get_state");
          common.renderUI(state);
          await rooms.refreshProjectChats();
        } catch (err) {
          common.showInputError(err);
          await rooms.refreshProjectChats();
        }
      }
      function cancel(e) { target = null; finish(e); }
      const unbind = common.bindDragWindow({ move: move, up: finish, cancel: cancel });
    });
    element.classList.add("reorder-item");
  }

  rooms._bindReorder = bindReorder;
})();
