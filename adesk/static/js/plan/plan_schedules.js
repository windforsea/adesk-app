(function () {
  "use strict";

  const { common, plan, texts } = window.ADesk;
  const labels = texts.planSchedules;

  function pad(value) {
    return String(value).padStart(2, "0");
  }

  function formatWhen(item, now) {
    if (item.trigger === "plan_complete" || typeof item.run_at !== "number") {
      return labels.afterPlan;
    }
    const date = new Date(item.run_at * 1000);
    const time = pad(date.getHours()) + ":" + pad(date.getMinutes());
    const sameDay = date.getFullYear() === now.getFullYear()
      && date.getMonth() === now.getMonth()
      && date.getDate() === now.getDate();
    if (sameDay) return time;
    return pad(date.getMonth() + 1) + "-" + pad(date.getDate()) + " " + time;
  }

  function summarize(text) {
    return String(text || "").replace(/\s+/g, " ").trim();
  }

  function scheduleTooltip(item, when) {
    const agent = item.agent_id ? common.agentDisplayName(item.agent_id) : "";
    const head = [when, agent, item.model].filter(Boolean).join(" · ");
    const body = String(item.prompt || "").trim();
    return body ? head + "\n" + body : head;
  }

  function cancelSchedule(button, roomId, scheduleId) {
    if (button.disabled) return;
    button.disabled = true;
    common.invokeBridge("cancel_scheduled_call", roomId, scheduleId)
      .catch(common.showInputError)
      .finally(function () { button.disabled = false; });
  }

  function renderStrip(strip, entries) {
    if (!strip) return;
    const count = String(entries.length || 1);
    if (strip.style.getPropertyValue("--bb-tab-schedule-count") !== count) {
      strip.style.setProperty("--bb-tab-schedule-count", count);
    }
    strip.hidden = entries.length === 0;
    const countTip = entries.length ? labels.count(entries.length) : "";
    common.syncOptionalAttribute(strip, "data-tooltip", countTip);
    common.syncOptionalAttribute(strip, "aria-label", countTip);
    strip.replaceChildren();
    entries.forEach(function (entry) {
      const bar = document.createElement("span");
      const kind = entry.plan ? "is-plan" : "is-time";
      bar.className = "bb-tab-schedule " + kind;
      const tip = entry.summary ? entry.when + " · " + entry.summary : entry.when;
      common.syncOptionalAttribute(bar, "data-tooltip", tip);
      common.syncOptionalAttribute(bar, "aria-label", tip);
      strip.appendChild(bar);
    });
  }

  plan.renderSchedules = function (state) {
    const strip = document.getElementById("blackboard-strip-schedules");
    const section = document.getElementById("bb-schedules");
    if (!strip && !section) return;
    const room = common.activeRoom(state || {});
    const items = !room || room.hub || !Array.isArray(room.scheduled_calls) ? [] : room.scheduled_calls;
    const now = new Date();
    const entries = items.map(function (item) {
      const when = formatWhen(item, now);
      return {
        item: item,
        when: when,
        summary: summarize(item.prompt),
        plan: item.trigger === "plan_complete" || typeof item.run_at !== "number",
        tooltip: scheduleTooltip(item, when)
      };
    });
    const roomId = room ? room.id : "";
    const key = JSON.stringify([
      roomId,
      entries.map(function (entry) {
        return [entry.item.id, entry.when, entry.plan, entry.summary, entry.tooltip];
      })
    ]);
    if (section && section.scheduleRows === key) return;
    if (section) section.scheduleRows = key;
    renderStrip(strip, entries);
    if (!section) return;
    section.hidden = entries.length === 0;
    section.replaceChildren();
    if (!entries.length) return;
    common.createNode(section, "h3", labels.title, "bb-layer-title");
    entries.forEach(function (entry) {
      const row = common.createNode(section, "div", null, "bb-schedule-row" + (entry.plan ? " is-plan" : ""));
      common.createNode(row, "span", entry.when, "bb-schedule-when");
      const prompt = common.createNode(row, "span", entry.summary, "bb-schedule-prompt");
      common.syncOptionalAttribute(prompt, "data-tooltip", entry.tooltip);
      const remove = common.createNode(row, "button", "×", "btn btn-sm bb-schedule-remove");
      remove.type = "button";
      remove.setAttribute("data-tooltip", labels.cancel);
      remove.setAttribute("aria-label", labels.cancel + " · " + (entry.summary || entry.when));
      remove.addEventListener("click", function () {
        cancelSchedule(remove, roomId, entry.item.id);
      });
    });
  };
})();
