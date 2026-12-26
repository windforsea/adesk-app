(function () {
  "use strict";

  const { common, usage } = window.ADesk;

  function identityOf(element) {
    return element.getAttribute("data-identity");
  }

  function shownOrder(list) {
    return Array.from(new Set(Array.from(list.children).map(identityOf).filter(Boolean)));
  }

  function groupOf(list, identity) {
    return Array.from(list.children).filter(element => identityOf(element) === identity);
  }

  async function saveOrder(list, identity, target, after, applyOrder) {
    const shown = shownOrder(list);
    const next = shown.filter(value => value !== identity);
    const index = next.indexOf(target);
    if (index < 0 || !shown.includes(identity)) return;
    next.splice(index + (after ? 1 : 0), 0, identity);
    if (next.join("\n") === shown.join("\n")) return;
    const previous = common.getCurrentState()?.settings?.agent_card_order || [];
    const order = next.concat(previous.filter(value => !next.includes(value)));
    applyOrder(order);
    try {
      await common.invokeBridge("save_agent_card_order", order);
    } catch (err) {
      applyOrder(previous);
      common.showInputError(err);
    }
  }

  function bindCardReorder({ bar, lists, hold, release, applyOrder, hideTooltip }) {
    let drag = common.createDragGesture();

    bar.addEventListener("pointerdown", function () {
      if (!drag.current()) drag = common.createDragGesture();
    }, true);
    bar.addEventListener("click", function (event) {
      if (drag.consumeClick(event)) {
        event.preventDefault();
        event.stopImmediatePropagation();
      }
    }, true);

    function start(event, list, selector) {
      if (drag.current() || common.isRemoteScreen() || event.pointerType === "touch") return;
      if (event.button !== undefined && event.button !== 0) return;
      if (event.target.closest(".usage-card-controls")) return;
      const card = event.target.closest(selector);
      const identity = card && identityOf(card);
      if (!identity) return;
      const startX = event.clientX;
      let lastX = startX;
      let ghost = null;
      let frame = null;
      let marked = null;

      function locate() {
        for (const value of shownOrder(list)) {
          const group = groupOf(list, value);
          const left = group[0].getBoundingClientRect().left;
          const right = group[group.length - 1].getBoundingClientRect().right;
          if (lastX < left || lastX > right) continue;
          if (value === identity) return null;
          return { target: value, after: lastX >= (left + right) / 2 };
        }
        return null;
      }
      function mark(drop) {
        const group = drop ? groupOf(list, drop.target) : [];
        const element = drop ? group[drop.after ? group.length - 1 : 0] : null;
        const name = drop && drop.after ? "usage-drop-after" : "usage-drop-before";
        if (marked && marked.element === element && marked.name === name) return;
        if (marked) marked.element.classList.remove(marked.name);
        marked = element ? { element, name } : null;
        if (marked) element.classList.add(name);
      }
      function schedule() {
        if (frame !== null) return;
        frame = common.raf(function () {
          frame = null;
          mark(locate());
        });
      }
      function scrolled() {
        if (!ghost) return;
        hideTooltip();
        schedule();
      }
      function move(e) {
        if (!drag.matches(e) || !drag.passThreshold(e.clientX - startX)) return;
        lastX = e.clientX;
        if (!ghost) {
          ghost = common.createDragGhost(card, event);
          groupOf(list, identity).forEach(element => element.classList.add("drag-source"));
        }
        hideTooltip();
        ghost.move(e);
        schedule();
        e.preventDefault();
      }
      function finish(e) {
        if (!drag.matches(e)) return;
        unbind();
        list.removeEventListener("scroll", scrolled);
        const dropped = e.type === "pointerup";
        if (e.clientX !== undefined && dropped) lastX = e.clientX;
        const drop = dropped && ghost ? locate() : null;
        if (frame !== null) common.cancelRaf(frame);
        mark(null);
        if (ghost) {
          ghost.remove();
          groupOf(list, identity).forEach(element => element.classList.remove("drag-source"));
        }
        if (!dropped) {
          drag.cancel();
          release();
          return;
        }
        drag.end(e);
        window.setTimeout(function () {
          if (drop) saveOrder(list, identity, drop.target, drop.after, applyOrder);
          release();
        }, 0);
      }

      hold();
      drag.start(event, null);
      list.addEventListener("scroll", scrolled);
      const unbind = common.bindDragWindow({ move: move, up: finish, cancel: finish });
    }

    lists.forEach(function ({ element, selector }) {
      element.addEventListener("pointerdown", function (event) { start(event, element, selector); });
    });
  }

  usage._bindCardReorder = bindCardReorder;
})();
