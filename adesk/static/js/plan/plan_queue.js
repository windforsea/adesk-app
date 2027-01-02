(function () {
  "use strict";
  const { common, plan, texts } = window.ADesk;
  const labels = texts.planQueue;

  function open(p) {
    const lifecycle = p.plan_lifecycle?.state;
    return p.plan_path && p.approval_id && !p.deleted_at
      && !["pending", "rejected", "superseded"].includes(p.status)
      && !["completed", "discarded"].includes(lifecycle)
      && (p.status !== "cancelled" || lifecycle === "question");
  }

  function queued(p) {
    return !p.deleted_at && p.status === "pending" && p.queue?.status;
  }

  plan.queueMode = function (state, prop) {
    const proposals = state.proposals || [];
    const key = p => common.pathKey((p.project_root || common.projectRoot(state)) + "/" + p.plan_path);
    const current = key(prop);
    const same = new Set(proposals.filter(p => p.plan_path && key(p) === current).map(p => p.id));
    const others = proposals.filter(p => p.id !== prop.id && !same.has(p.id) && (open(p) || queued(p)));
    if (others.some(p => ["approved", "running"].includes(p.status))) return "busy";
    if (prop.queue?.status === "held") return "held";
    if (others.some(p => queued(p) && same.has(p.queue.after_proposal_id))) return "";
    return others.length || queued(prop) ? "choice" : "";
  };

  plan.queueLabel = function (prop) {
    const status = queued(prop);
    return status ? labels[status] || labels.decision : "";
  };

  function cancel(id) {
    return common.invokeBridge("review_plan", id, "cancel_queue");
  }

  function submit(button, action) {
    if (button.disabled) return;
    button.disabled = true;
    action().catch(common.showInputError).finally(() => { button.disabled = false; });
  }

  plan.renderQueue = function (state) {
    const section = document.getElementById("bb-queue");
    if (!section) return;
    const items = common.activeRoom(state)?.hub ? [] : (state.proposals || []).filter(queued)
      .sort((a, b) => a.queue.order_at.localeCompare(b.queue.order_at));
    const rows = items.map(p => [p.id, p.plan_view?.title || p.plan_path,
      p.room_id !== state.active_room_id ? common.findRoom(state, p.room_id)?.title || texts.rooms.defaultRoom : ""]);
    const key = JSON.stringify([state.active_room_id, items.map(p => p.plan_path), rows]);
    if (section.queueRows === key) return;
    section.queueRows = key;
    const count = document.getElementById("bb-queue-count");
    count.hidden = section.hidden = !rows.length;
    count.textContent = rows.length ? String(rows.length) : "";
    common.syncOptionalAttribute(count, "data-tooltip", rows.length
      ? [labels.queuedCount(rows.length), ...rows.map(([, title]) => title)].join("\n") : "");
    section.replaceChildren();
    if (!rows.length) return;
    common.createNode(section, "h3", labels.next, "bb-layer-title");
    rows.forEach(([id, title, room], index) => {
      const row = common.createNode(section, "div", null, "bb-queue-row");
      common.createNode(row, "span", String(index + 1));
      const openButton = common.createNode(row, "button", title, "bb-queue-title");
      openButton.type = "button";
      openButton.setAttribute("data-tooltip", title);
      const prop = items[index];
      openButton.addEventListener("click", () => {
        if (!room) return plan.showPlanDetail(prop);
        plan.planWorkspace.openSource({ kind: "file", path: prop.plan_path, title }).catch(common.showInputError);
      });
      if (room) common.createNode(row, "span", room, "bb-queue-room");
      const remove = common.createNode(row, "button", "×", "btn btn-sm bb-queue-remove");
      remove.type = "button";
      remove.setAttribute("data-tooltip", labels.cancel);
      remove.setAttribute("aria-label", labels.cancel + " · " + title);
      remove.addEventListener("click", () => submit(remove, () => cancel(id)));
    });
  };

  plan.updateQueueButton = function (source, closed, close) {
    const button = document.getElementById("btn-plan-queue");
    if (!button) return;
    const state = common.getCurrentState() || {};
    const proposals = state.proposals || [];
    const matches = proposals.filter(p => !p.deleted_at && p.plan_path === source?.path);
    const target = matches.find(queued);
    button.hidden = !source?.path || !!common.activeRoom(state)?.hub || !!closed
      || matches.some(p => open(p) || ["completed", "discarded"].includes(p.plan_lifecycle?.state));
    if (button.hidden) return;
    const action = proposals.some(p => queued(p) || open(p)) ? "enqueue" : "start";
    button.textContent = target ? labels.remove : labels[action];
    button.onclick = () => submit(button, async () => {
      if (target) return cancel(target.id);
      const scope = common.roomKey();
      const result = await common.invokeBridge("plan_viewer_action", source.path, action);
      if (!result.queued && scope === common.roomKey() && plan.planWorkspace.getSelectedSource()?.path === source.path) close();
    });
  };
})();
