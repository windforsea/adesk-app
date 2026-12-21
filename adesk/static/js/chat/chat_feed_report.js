(function () {
  "use strict";

  const { common, texts, plan, chat } = window.ADesk;
  const SESSION = texts.sessionRecommendation;

  function arrangeReportResult(card, msg, outcome, completionReport) {
    const hasRelayCostSlot = Boolean(msg.relay_request_id) && msg.purpose !== "task_relay_progress";
    const cost = msg.task_cost || msg.relay_cost || hasRelayCostSlot
      ? chat._createTaskCost(msg.task_cost, msg.relay_cost, hasRelayCostSlot) : null;
    if (cost) {
      if (completionReport && outcome) card.insertBefore(cost, Array.from(card.children)[Array.from(card.children).indexOf(outcome) + 1] || null);
      else card.appendChild(cost);
    }
    plan.renderTaskResult(card, msg);
    if (!completionReport) return;
    const sections = chat._createTaskReportOriginal(msg);
    Array.from(sections.children).forEach(node => { node.remove(); card.appendChild(node); });
  }

  function wrapReportGroup(card, msg, st) {
    const relayMessage = (st.messages || []).find(m => !m.deleted_at && m.room_id === msg.room_id
      && m.purpose === "task_relay" && m.task_report_id === msg.id && m.text && m.text.trim());
    const relayReport = msg.purpose === "task_relay" && !msg.deleted_at
      && (st.messages || []).some(m => m.id === msg.id && !m.deleted_at) && msg.text && msg.text.trim()
      ? (st.messages || []).find(m => !m.deleted_at && m.room_id === msg.room_id
        && m.id === msg.task_report_id && !m.relay_error) : null;
    const recommendationMessage = relayReport || (relayMessage && !msg.relay_error
      && msg.session_recommendation?.kind !== "discussion" ? null : msg);
    if (recommendationMessage?.session_recommendation
        && (!relayReport || relayReport.session_recommendation.kind !== "discussion")) {
      const recommendation = chat.createSessionRecommendation(recommendationMessage, st);
      if (recommendation) {
        const reportGroup = document.createElement("div");
        reportGroup.className = "message-report-with-recommendation";
        reportGroup.appendChild(card);
        reportGroup.appendChild(recommendation);
        return reportGroup;
      }
    }
    return card;
  }

  function recommendationSource(msg, state) {
    const requestId = msg.relay_request_id || msg.request_id;
    const source = ((state || {}).messages || []).find(m => requestId && m.request_id === requestId) || msg;
    const request = ((state || {}).requests || []).find(q => q.id === requestId)
      || Object.assign({}, source.call, { agent_id: source.sender, model: source.call?.model || source.model,
        effort: source.call?.effort || source.effort });
    return { request, agents: ((state || {}).settings || {}).agents || [] };
  }

  function recommendationTargets(msg, state, source = recommendationSource(msg, state)) {
    const { request, agents } = source;
    const target = (identity, profile) => {
      const agent = agents.find(a => a.identity === identity);
      const model = (profile || {}).model || agent?.model || "";
      return { agent, model, effort: (profile || {}).effort || agent?.effort || "",
        slot: agent && chat._contextSessionSlot(agent, model) };
    };
    if (msg.session_recommendation.kind !== "discussion") return [target(request.agent_id, request)];
    const run = ((state || {}).runs || []).find(r => r.id === msg.run_id) || {};
    return (run.participants || []).map(identity => target(identity, (run.agent_profiles || {})[identity]));
  }

  function recommendationKey(msg, source, targets) {
    if (msg.session_recommendation.kind === "discussion") return "discussion";
    return String(source.request.agent_id || msg.sender) + "#" + String(targets[0].slot || "");
  }

  function supersedesRecommendation(later, msg, state, source, key) {
    const laterSource = recommendationSource(later, state);
    const laterTargets = recommendationTargets(later, state, laterSource);
    if (recommendationKey(later, laterSource, laterTargets) !== key) return false;
    if (msg.session_recommendation.kind === "discussion") return true;
    const before = source.request.model;
    const after = laterSource.request.model;
    return !before || !after || before === after;
  }

  function recommendationBusy(msg, state, targets) {
    if (!msg?.session_recommendation || msg.session_recommendation.state !== "pending") return false;
    const slots = (targets || recommendationTargets(msg, state)).map(t => t.slot).filter(Boolean);
    return chat._slotsHaveActiveRun(state || {}, msg.room_id, slots);
  }

  function appendRecommendationOwner(label, msg, targets, state) {
    const names = [];
    let chips = 0;
    targets.forEach(function (t) {
      const chip = common.createModelBadge(state, t.model, t.effort);
      if (chip) { label.appendChild(chip); chips++; }
      else if (t.agent) names.push(chat._contextSlotLabel(t.agent, t.slot));
    });
    if (!chips && !names.length && msg.session_recommendation.kind !== "discussion") names.push(String(msg.sender || "AI"));
    if (!chips && !names.length) return;
    const suffix = document.createElement("span");
    suffix.textContent = names.join(", ") + SESSION.ownerSuffix;
    label.appendChild(suffix);
  }

  function createSessionRecommendation(msg, state) {
    const recommendation = msg.session_recommendation;
    if (recommendation.state === "continue") return null;
    const messages = (state || {}).messages || [];
    const index = messages.findIndex(m => m.id === msg.id);
    const source = recommendationSource(msg, state);
    const targets = recommendationTargets(msg, state, source);
    if (recommendation.state === "pending" && index >= 0) {
      const key = recommendationKey(msg, source, targets);
      if (messages.some((m, i) => i > index && m.room_id === msg.room_id && !m.deleted_at
        && m.session_recommendation && supersedesRecommendation(m, msg, state, source, key))) return null;
    }
    const prefix = recommendation.kind === "discussion"
      ? SESSION.discussionPrefix
      : recommendation.kind === "chat" ? "" : SESSION.taskPrefix;
    const labels = { auto_reset: SESSION.autoReset, new: SESSION.started };
    const pending = recommendation.state === "pending";
    if (!pending && !labels[recommendation.state]) return null;
    const box = document.createElement("div");
    box.className = "message-session-recommendation system-notice";
    const label = document.createElement("span");
    if (pending && prefix) {
      const introduction = document.createElement("span");
      introduction.textContent = prefix;
      label.appendChild(introduction);
    }
    appendRecommendationOwner(label, msg, targets, state);
    box.appendChild(label);
    if (!pending) {
      const result = document.createElement("span");
      result.textContent = labels[recommendation.state];
      label.appendChild(result);
      return box;
    }
    const button = document.createElement("button");
    button.type = "button";
    button.className = "session-recommendation-new";
    button.textContent = SESSION.button;
    button.disabled = recommendationBusy(msg, state, targets);
    button.addEventListener("click", async function () {
      if (button.disabled) return;
      button.disabled = true;
      try {
        await common.invokeBridge("respond_session_recommendation", msg.id, "new");
      } catch (err) {
        common.showInputError(err);
        button.disabled = recommendationBusy(msg, common.getCurrentState() || state);
      }
    });
    label.appendChild(button);
    const suffix = document.createElement("span");
    suffix.textContent = SESSION.suffix;
    label.appendChild(suffix);
    return box;
  }

  chat.createSessionRecommendation = createSessionRecommendation;
  chat._sessionRecommendationBusy = recommendationBusy;
  chat._messageReportCards = {
    arrangeReportResult, wrapReportGroup,
  };
})();
