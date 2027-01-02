(function () {
  "use strict";

  const { common, texts, chat } = window.ADesk;
  const meter = document.getElementById("context-meter");
  const meterLabel = document.getElementById("context-meter-label");
  const meterTip = document.getElementById("context-meter-tip");

  let contextRenderVersion = 0;
  const clearingAgents = new Set();

  function runIsActive(run) {
    return common.isActiveRequestStatus(run.status) || !!run.live_input_active || !!run.live_input_interrupting;
  }

  function roomContextValues(state, room) {
    const values = [];
    if (!room) return values;
    const chosen = chat._effectiveRecipientProfile(state);
    const chosenSlot = chosen && chosen.model ? contextSessionSlot(chosen, chosen.model) : "";
    const slots = new Set(Object.keys(room.chat_sessions || {}).concat(Object.keys(room.chat_sessions_other || {})));
    chat.usableAgents(state).forEach(function (agent) {
      slots.forEach(function (slot) {
        if (slot !== agent.identity && !slot.startsWith(agent.identity + "#")) return;
        let rec = (room.chat_sessions || {})[slot];
        if (slot === chosenSlot && (!rec || rec.model && rec.model !== chosen.model)) {
          rec = ((room.chat_sessions_other || {})[slot] || {})[chosen.model];
        }
        if (rec && rec.context_estimated !== true && Number.isInteger(rec.context_tokens) && rec.context_tokens > 0) {
          values.push({ agent: common.shortModelName(sessionModel(state, room, agent, slot, rec)) || contextSlotLabel(agent, slot), identity: slot, tokens: rec.context_tokens, usage: rec.context_usage });
        }
      });
    });
    return values;
  }

  function contextSessionSlot(agent, model) {
    const group = common.dedicatedUsageGroup(agent.name, model);
    return agent.identity + (group ? "#" + group : "");
  }

  function slotsHaveActiveRun(state, roomId, slots) {
    const agents = (state.settings || {}).agents || [];
    const covered = slot => slots.includes(slot);
    const relayed = new Set((state.requests || [])
      .filter(q => q.room_id === roomId && q.kind === "task" && q.task_relay === true).map(q => q.run_id));
    const runs = state.runs || [];
    const active = new Map();
    const seen = new Set();
    for (const run of runs) {
      if (seen.has(run.id)) continue;
      seen.add(run.id);
      if (runIsActive(run)) active.set(run.id, run);
    }
    return (state.requests || []).some(q => {
      if (q.room_id !== roomId || q.kind === "task" && q.task_relay === true) return false;
      const run = active.get(q.run_id);
      if (!common.isActiveRequestStatus(q.status) && (q.kind === "task_relay" || !run)) return false;
      const agent = chat._findAgent(agents, q.agent_id);
      if (!agent) return false;
      const model = q.model || (run || runs.find(r => r.id === q.run_id))?.agent_profiles?.[q.agent_id]?.model || agent.model;
      return covered(contextSessionSlot(agent, model));
    }) || runs.some(run => run.room_id === roomId && runIsActive(run)
      && !(run.kind === "task" && relayed.has(run.id))
      && (run.participants || []).some(identity => {
        const agent = chat._findAgent(agents, identity);
        return agent && covered(contextSessionSlot(agent, (run.agent_profiles || {})[identity]?.model || agent.model));
      }));
  }

  function sessionModel(state, room, agent, slot, rec) {
    const requestId = rec.last_request_id;
    const request = requestId ? (state.requests || []).find(q => q.id === requestId) : null;
    if (request && request.model) return request.model;
    const message = requestId && typeof chat._resolveMessageModel === "function"
      ? (state.messages || []).find(m => m && m.request_id === requestId && chat._resolveMessageModel(m, state).model) : null;
    if (message) return chat._resolveMessageModel(message, state).model;
    const fits = model => !!model && contextSessionSlot(agent, model) === slot;
    const runs = (state.runs || []).filter(r => r.room_id === room.id).reverse();
    const ordered = request ? runs.filter(r => r.id === request.run_id).concat(runs.filter(r => r.id !== request.run_id)) : runs;
    const run = ordered.find(r => fits(((r.agent_profiles || {})[agent.identity] || {}).model));
    if (run) return run.agent_profiles[agent.identity].model;
    return fits(agent.model) ? agent.model : "";
  }

  function contextSlotLabel(agent, slot) {
    if (slot === agent.identity) return agent.name;
    const key = slot.slice(agent.identity.length + 1);
    const provider = ((chat._getUsageSnapshot() || {}).providers || []).find(p => p.provider === agent.name) || {};
    return (provider.usage_groups || {})[key]?.label || key;
  }

  function topContextValue(values) {
    return values.reduce(function (top, value) {
      return top === null || value.tokens > top.tokens ? value : top;
    }, null);
  }

  let renderedMeterKey = null;
  function chipUnavailable(state, room, value) {
    return common.isBackendWaiting() || Boolean(state.runtime_error) || slotsHaveActiveRun(state, room.id, [value.identity]);
  }

  const side = document.getElementById("context-meter-side");
  let chips = [];

  function distributeChips() {
    if (!chips.length) return;
    let count = chips.length;
    if (common.isNarrowRemote()) {
      const gap = parseFloat(window.getComputedStyle(meterLabel).columnGap) || 0;
      let remaining = meter.getBoundingClientRect().width;
      count = 0;
      for (const chip of chips) {
        const width = chip.getBoundingClientRect().width;
        if (width > remaining) break;
        remaining -= width + gap;
        count++;
      }
    }
    if (count === meterLabel.children.length) return;
    meterLabel.replaceChildren(...chips.slice(0, count));
    side.replaceChildren(...chips.slice(count));
    side.hidden = count === chips.length;
  }

  if (meter && typeof ResizeObserver !== "undefined") {
    const observer = new ResizeObserver(distributeChips);
    observer.observe(document.querySelector(".input-bottom-row"));
    observer.observe(meter);
  }

  function updateContextMeter(state, room) {
    const el = meter;
    if (!el) return;
    const values = roomContextValues(state, room);
    const top = topContextValue(values);
    const configured = (state.settings || {}).context_warn_tokens;
    const threshold = Number.isInteger(configured) && configured >= 0 ? configured : common.CONTEXT_WARN_DEFAULT;
    const blockedByValue = new Map();
    const renderKey = top ? JSON.stringify([common.roomKey(state), room.id, threshold, document.documentElement.getAttribute("lang"),
      values.map(value => {
        const blocked = chipUnavailable(state, room, value);
        blockedByValue.set(value, blocked);
        return [value.agent, value.identity, value.tokens, value.usage || null,
          blocked || clearingAgents.has(room.id + "\n" + value.identity)];
      })]) : null;
    if (renderKey !== null && renderKey === renderedMeterKey && chips.length) return distributeChips();
    renderedMeterKey = renderKey;
    const version = ++contextRenderVersion;
    const tip = meterTip;
    function hideDetails() {
      tip.classList.remove("context-tip-open");
      tip.setAttribute("aria-hidden", "true");
      tip.textContent = "";
    }
    hideDetails();
    const warn = threshold > 0 && top !== null && top.tokens > threshold;
    if (warn) el.classList.add("context-meter-warn");
    else el.classList.remove("context-meter-warn");
    chips = [];
    side.replaceChildren();
    side.hidden = true;
    if (!top) {
      el.style.display = "none";
      meterLabel.textContent = "";
      meterTip.textContent = "";
      return;
    }
    function label(value) {
      return value.agent + " " + common.formatTokensK(value.tokens);
    }
    const sorted = values.toSorted(function (a, b) { return b.tokens - a.tokens; });
    const labelEl = meterLabel;
    labelEl.textContent = "";
    labelEl.style.display = "inline-flex";
    labelEl.style.flexDirection = "row-reverse";
    labelEl.style.justifyContent = "flex-end";
    sorted.forEach(function (value) {
      const chip = document.createElement("button");
      chip.type = "button";
      chip.className = "context-chip";
      chip.setAttribute("data-agent", value.agent);
      chip.setAttribute("tabindex", "0");
      chip.setAttribute("aria-describedby", "context-meter-tip");
      chip.setAttribute("aria-label", texts.contextBudget.chipLabel(value.agent, value.tokens.toLocaleString("en-US")));
      const key = room.id + "\n" + value.identity;
      const unavailable = () => chipUnavailable(common.getCurrentState() || state, room, value);
      const currentState = common.getCurrentState() || state;
      chip.disabled = (currentState === state ? blockedByValue.get(value) : chipUnavailable(currentState, room, value))
        || clearingAgents.has(key);
      chip.classList.toggle("context-meter-warn", threshold > 0 && value.tokens > threshold);
      chip.addEventListener("click", async function () {
        if (chip.disabled || version !== contextRenderVersion || chat._isSendPending() || chat._isAttachmentBusy()) return;
        if (common.isRemotePhone()) {
          hideDetails();
          const confirmed = await common.confirmDialog(texts.contextBudget.confirmReset(value.agent));
          hideDetails();
          if (!confirmed || unavailable() || clearingAgents.has(key)
            || chat._isSendPending() || chat._isAttachmentBusy()) return;
        }
        chip.disabled = true;
        clearingAgents.add(key);
        try {
          await common.invokeBridge("clear_context", room.id, value.identity);
        } catch (err) {
          common.showInputError(texts.contextBudget.resetFailed + ((err && err.message) ? err.message : err));
        } finally {
          clearingAgents.delete(key);
          if (version === contextRenderVersion) chip.disabled = unavailable();
          else refreshContextMeter();
        }
      });
      chip.textContent = label(value);
      chips.push(chip);
      labelEl.appendChild(chip);
      function showDetails(event) {
        if (version !== contextRenderVersion) return;
        const lines = [texts.contextBudget.total(value.agent, value.tokens.toLocaleString("en-US"))];
        const usage = value.usage || {};
        Object.entries(texts.contextBudget.fields).forEach(function ([key, title]) {
          const tokens = usage[key];
          lines.push(title + ": " + (Number.isInteger(tokens) && tokens >= 0 ? tokens.toLocaleString("en-US") + texts.contextBudget.tokens : texts.contextBudget.notProvided));
        });
        if (Number.isInteger(usage.cache_write_tokens) && usage.cache_write_tokens >= 0) {
          lines.push(texts.contextBudget.cacheWrite + usage.cache_write_tokens.toLocaleString("en-US") + texts.contextBudget.tokens);
        }
        lines.push(texts.contextBudget.clickToReset);
        tip.textContent = lines.join("\n");
        tip.setAttribute("aria-hidden", "false");
        tip.classList.add("context-tip-open");
        common.positionTooltip(tip, chip, event.type === "mouseenter" ? event : null);
      }
      chip.addEventListener("mouseenter", showDetails);
      chip.addEventListener("focus", showDetails);
      chip.addEventListener("mouseleave", function () {
        if (version === contextRenderVersion && document.activeElement !== chip) hideDetails();
      });
      chip.addEventListener("blur", function () { if (version === contextRenderVersion) hideDetails(); });
      chip.addEventListener("keydown", function (event) {
        if (event.key === "Escape" && version === contextRenderVersion) hideDetails();
      });
    });
    el.style.display = "block";
    distributeChips();
  }

  function refreshContextMeter() {
    if (!common.getCurrentState()) return;
    const room = common.activeRoom();
    updateContextMeter(common.getCurrentState(), room || null);
  }

  function hideContextTooltip() {
    meterTip.classList.remove("context-tip-open");
    meterTip.setAttribute("aria-hidden", "true");
  }

  chat._runIsActive = runIsActive;
  chat._contextSessionSlot = contextSessionSlot;
  chat._contextSlotLabel = contextSlotLabel;
  chat._slotsHaveActiveRun = slotsHaveActiveRun;
  chat.updateContextMeter = updateContextMeter;
  chat.refreshContextMeter = refreshContextMeter;
  chat.hideContextTooltip = hideContextTooltip;
})();
