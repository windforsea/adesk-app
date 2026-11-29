(function () {
  "use strict";

  const { common, texts, plan } = window.ADesk;
  const TEXTS = texts.taskWait;

  function applicantRoute(proposalId) {
    const state = common.getCurrentState() || {};
    const proposal = (state.proposals || []).find(p => p.id === proposalId) || {};
    const agent = ((state.settings || {}).agents || []).find(a => a.identity === proposal.agent_id);
    return agent && agent.installed && agent.chat_enabled ? { target: agent.identity }
      : { error: TEXTS.chatDisabled(proposal.agent_id || TEXTS.unknownAgent) };
  }

  function replyGuide(proposalId) {
    const route = applicantRoute(proposalId);
    if (route.error) return route.error;
    const state = common.getCurrentState();
    const agent = state.settings.agents.find(a => a.identity === route.target);
    const model = state.proposals.find(p => p.id === proposalId).model;
    return TEXTS.replyGuide(agent.name, common.shortModelName(model) || model);
  }

  plan._taskWait = { replyGuide };
})();
