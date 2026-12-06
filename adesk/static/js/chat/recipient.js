(function () {
  "use strict";

  const { common, chat } = window.ADesk;
  let readUsageSnapshot, renderUsageCards;
  chat.configureRecipientUsage = function (getSnapshot, renderCards) {
    readUsageSnapshot = getSnapshot;
    renderUsageCards = renderCards;
  };
  chat._getUsageSnapshot = () => readUsageSnapshot();
  const pending = new Map();
  let saveChain = Promise.resolve();
  let profileChain = Promise.resolve();

  function usableAgents(state) {
    const agents = (state && state.settings && state.settings.agents) || [];
    return agents.filter(function (a) { return a && a.installed && a.chat_enabled; });
  }

  function defaultRecipientTarget(state) {
    const usable = usableAgents(state);
    if (!usable.length) return "";
    const last = state && state.settings && typeof state.settings.last_recipient_target === "string"
      ? state.settings.last_recipient_target : "";
    if (last && usable.some(function (a) { return a.identity === last; })) return last;
    return usable[0].identity;
  }

  function effectiveRecipientTarget(state) {
    if (!state) return "";
    const usable = usableAgents(state);
    const room = common.activeRoom(state);
    if (!usable.length || (room && room.hub)) return "";
    const key = common.roomKey(state);
    const saved = pending.get(key) || (room && room.recipient);
    const target = saved && typeof saved.target === "string" ? saved.target : "";
    if (target && usable.some(function (a) { return a.identity === target; })) return target;
    return defaultRecipientTarget(state);
  }

  function effectiveRecipientAgent(state) {
    const target = effectiveRecipientTarget(state);
    if (!target) return null;
    return usableAgents(state).find(function (a) { return a.identity === target; }) || null;
  }

  function effectiveRecipientCard(state) {
    const room = common.activeRoom(state);
    const saved = pending.get(common.roomKey(state)) || (room && room.recipient);
    const target = effectiveRecipientTarget(state);
    const card = saved && saved.target === target ? saved.card || "" :
      (state.settings || {}).last_recipient_target === target ? (state.settings || {}).last_recipient_card || "" : "";
    const agent = card && effectiveRecipientAgent(state);
    return agent && common.usageCardKeys(readUsageSnapshot(), agent).includes(card) ? card : "";
  }

  function selectedRecipient(state) {
    const room = common.activeRoom(state);
    if (!room || !room.hub) return { target: effectiveRecipientTarget(state), card: effectiveRecipientCard(state) };
    const settings = (state && state.settings) || {};
    const saved = pending.get(common.roomKey(state)) ||
      { target: settings.last_recipient_target, card: settings.last_recipient_card };
    const agent = usableAgents(state).find(function (a) { return a.identity === saved.target; });
    if (!agent) return { target: "", card: "" };
    const card = saved.card && common.usageCardKeys(readUsageSnapshot(), agent).includes(saved.card) ? saved.card : "";
    return { target: agent.identity, card };
  }

  function effectiveRecipientProfile(state) {
    const agent = effectiveRecipientAgent(state);
    const profile = agent && (agent.card_profiles || {})[effectiveRecipientCard(state)];
    return profile && common.cardModelAvailable(readUsageSnapshot(), agent, profile.model, profile.effort)
      ? Object.assign({}, agent, profile) : agent;
  }

  function restoreRecipient() {
    chat.renderRecipient();
  }

  function saveRecipientTarget(targetIdentity, card) {
    const state = common.getCurrentState() || {}, roomId = state.active_room_id;
    if (!roomId || !targetIdentity || !recipientSelectionAllowed(state)) return Promise.resolve();
    const usable = usableAgents(state);
    if (!usable.some(function (a) { return a.identity === targetIdentity; })) return Promise.resolve();
    const root = common.projectRoot(state);
    const key = common.getDraftKey(root, roomId);
    const value = { target: targetIdentity };
    if (card) value.card = card;
    pending.set(key, value);
    chat.renderRecipient();
    renderUsageCards();
    saveChain = saveChain.then(async function () {
      try {
        await common.invokeBridge("set_room_recipient", roomId, value);
        const current = common.getCurrentState() || {};
        if (common.projectRoot(current) === root) {
          const room = common.findRoom(current, roomId);
          if (room) room.recipient = Object.assign({}, value);
          if (current.settings) {
            current.settings.last_recipient_target = targetIdentity;
            current.settings.last_recipient_card = card || "";
          }
        }
      } catch (err) {
        common.showInputError(err);
      } finally {
        if (pending.get(key) === value) {
          pending.delete(key);
          const current = common.getCurrentState() || {};
          if (current.active_room_id === roomId && common.projectRoot(current) === root) {
            restoreRecipient(current);
            renderUsageCards();
          }
        }
      }
    });
    return saveChain;
  }

  function recipientSelectionAllowed(state) {
    return Boolean(common.activeRoom(state)) &&
      !common.isBackendWaiting() && !state.runtime_error;
  }

  function selectRecipientTarget(targetIdentity, card) {
    return saveRecipientTarget(targetIdentity, card);
  }

  function saveAgentProfile(identity, model, effort, card) {
    const run = profileChain.then(async function () {
      try {
        const args = ["save_agent_profile", identity, model, effort];
        if (card) args.push(card);
        const res = await common.invokeBridge(...args);
        const agents = (common.getCurrentState() && common.getCurrentState().settings && common.getCurrentState().settings.agents) || [];
        const agent = agents.find(function (a) { return a.identity === identity; });
        if (agent) {
          if (card) {
            agent.card_profiles = Object.assign({}, agent.card_profiles, {
              [card]: (res && res.agent && res.agent.card_profiles && res.agent.card_profiles[card]) || { model, effort }
            });
          } else if (res && res.agent) {
            agent.model = res.agent.model || model;
            agent.effort = res.agent.effort || effort;
          } else {
            agent.model = model;
            agent.effort = effort;
          }
        }
        chat.renderRecipient();
        renderUsageCards();
        return res;
      } catch (err) {
        common.showInputError(err);
        throw err;
      }
    });
    profileChain = run.catch(function () {});
    return run;
  }

  chat.waitRecipientSaves = function () { return saveChain; };
  chat.usableAgents = usableAgents;
  chat.effectiveRecipientTarget = effectiveRecipientTarget;
  chat._restoreRecipient = restoreRecipient;
  chat.effectiveRecipientCard = effectiveRecipientCard;
  chat.selectedRecipient = selectedRecipient;
  chat._effectiveRecipientProfile = effectiveRecipientProfile;
  chat.recipientSelectionAllowed = recipientSelectionAllowed;
  chat.selectRecipientTarget = selectRecipientTarget;
  chat.saveAgentProfile = saveAgentProfile;
})();
