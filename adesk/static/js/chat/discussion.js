(function () {
  "use strict";

  const { common, texts, chat } = window.ADesk;

  const modal = document.getElementById("modal-discussion");
  const participantList = document.getElementById("discussion-participant-list");
  const summaryEl = document.getElementById("discussion-summary");
  const submitButton = document.getElementById("btn-submit-discussion");
  const synthesizerSelect = document.getElementById("select-discussion-synthesizer");
  const textarea = document.getElementById("chat-textarea");
  const sendButton = document.getElementById("btn-send-message");
  const attachButton = document.getElementById("btn-attach");
  const discussionButton = document.getElementById("btn-open-discussion");

  let synthesizer = null;
  let discussionParticipants = [];
  let discussionPending = false;
  let discussionText = "";
  let discussionQuotedCount = 0;
  let lastDiscussionPayload = null;
  let lastDiscussionId = null;
  let discussionInput = null;

  function currentDraftKey() {
    return common.getCurrentState() && common.roomKey(common.getCurrentState());
  }

  async function openDiscussionModal() {
    if (!common.getCurrentState() || chat._isSendPending() || chat._isAttachmentBusy()) return;
    const topic = textarea.value;
    if (!topic || !topic.trim()) {
      common.showInputError(texts.discussion.noTopic);
      return;
    }
    if (!common.getCurrentState().active_room_id) {
      common.showInputError(texts.input.noRoom);
      return;
    }
    const agents = chat.usableAgents(common.getCurrentState());
    if (agents.length < 2) {
      common.showInputError(texts.discussion.notEnoughAgents);
      return;
    }

    const input = {
      key: currentDraftKey(), roomId: common.getCurrentState().active_room_id, text: topic,
      attachments: chat.pendingAttachments(common.getCurrentState()).map(function (a) { return a.id; }),
      planReference: chat.getPendingPlanReference(), referenceDraft: chat._readPlanReference(currentDraftKey())
    };
    const quoted = chat.withQuotedMessages(topic);
    input.quotedIds = quoted.ids;
    input.quotedSources = quoted.sources;
    let mentioned;
    try {
      const preview = await common.invokeBridge("preview_discussion_participants", { text: topic });
      mentioned = (preview && preview.participants) || [];
    } catch (err) {
      common.showInputError(err);
      return;
    }

    if (input.key !== currentDraftKey()) {
      common.showInputError(texts.discussion.contextChanged);
      return;
    }
    discussionInput = input;
    discussionParticipants = agents.map(function (a) {
      const catalog = common.catalogModelIds(a.name, true);
      const models = availableDiscussionModels(a.name);
      const model = catalog.indexOf(a.model) !== -1 ? a.model : (models[0] || a.model || "");
      return {
        identity: a.identity,
        name: a.name,
        enabled: mentioned.length > 0 ? mentioned.indexOf(a.identity) !== -1 : true,
        model: model,
        effort: a.effort || "medium"
      };
    });
    discussionText = quoted.text;
    discussionQuotedCount = quoted.count;
    synthesizer = null;

    renderDiscussionParticipantList();
    modal.style.display = "flex";
    const firstControl = participantList.querySelector("input") || synthesizerSelect || document.getElementById("btn-close-discussion-modal");
    if (firstControl && typeof firstControl.focus === "function") firstControl.focus();
  }

  function availableDiscussionModels(agentName) {
    return common.catalogModelIds(agentName, true)
      .filter(id => common.modelAvailable(chat._getUsageSnapshot(), agentName, id));
  }

  function renderDiscussionParticipantList() {
    participantList.replaceChildren();
    for (let i = 0; i < discussionParticipants.length; i++) {
      const p = discussionParticipants[i];
      const row = document.createElement("div");
      row.className = "participant-row";

      const info = document.createElement("div");
      info.className = "participant-info";

      const chk = document.createElement("input");
      chk.type = "checkbox";
      chk.id = "chk-part-" + i;
      chk.value = p.identity;
      chk.checked = p.enabled;
      chk.addEventListener("change", function () {
        p.enabled = chk.checked;
        updateDiscussionSummary();
      });

      const lbl = document.createElement("label");
      lbl.htmlFor = "chk-part-" + i;
      const strong = document.createElement("strong");
      strong.textContent = p.name;
      lbl.appendChild(strong);
      info.appendChild(chk);
      info.appendChild(lbl);

      const controls = document.createElement("div");
      controls.className = "participant-controls";

      const modelSel = document.createElement("select");
      modelSel.className = "participant-model form-select form-select-sm";
      const models = availableDiscussionModels(p.name);
      if (models.length === 0 && p.model) models.push(p.model);

      const effortSel = document.createElement("select");
      effortSel.className = "participant-effort form-select form-select-sm";
      const selected = common.fillModelEffortSelects(modelSel, effortSel, p.name, models, p.model, p.effort);
      p.model = selected.model;
      p.effort = selected.effort;

      modelSel.addEventListener("change", function () {
        p.model = modelSel.value;
        p.effort = common.fillEffortSelect(effortSel, p.name, p.model, p.effort);
      });
      effortSel.addEventListener("change", function () {
        p.effort = effortSel.value;
      });

      controls.appendChild(modelSel);
      controls.appendChild(effortSel);

      row.appendChild(info);
      row.appendChild(controls);
      participantList.appendChild(row);
    }
    updateDiscussionSummary();
  }

  function renderSynthesizerOptions() {
    const sel = synthesizerSelect;
    if (!sel) return;
    const enabled = discussionParticipants.filter(function (p) { return p.enabled; });
    const ids = enabled.map(function (p) { return p.identity; });
    if (ids.indexOf(synthesizer) === -1) synthesizer = ids[0] || null;
    sel.replaceChildren();
    enabled.forEach(function (p) { common.appendOption(sel, p.identity, p.name); });
    sel.value = synthesizer || "";
    sel.disabled = enabled.length === 0;
  }

  function updateDiscussionSummary() {
    renderSynthesizerOptions();
    const count = discussionParticipants.filter(function (p) { return p.enabled; }).length;
    let summary = texts.discussion.summary(count, count * 3 + 1);
    if (discussionQuotedCount > 0) summary += texts.discussion.quoted(discussionQuotedCount);
    if (count < 2) summary += texts.discussion.needTwo;
    summaryEl.textContent = summary;
    submitButton.disabled = count < 2 || discussionPending || chat._isSendPending() || chat._isAttachmentBusy() > 0 || common.isBackendWaiting();
  }

  async function handleStartDiscussion() {
    if (discussionPending || chat._isSendPending() || chat._isAttachmentBusy() || !discussionInput) return;
    const input = discussionInput;
    if (input.key !== currentDraftKey()) {
      common.showInputError(texts.discussion.contextChanged);
      return;
    }
    const selected = discussionParticipants.filter(function (p) { return p.enabled; });
    if (selected.length < 2) {
      updateDiscussionSummary();
      return;
    }

    const agentProfiles = {};
    for (let i = 0; i < selected.length; i++) {
      agentProfiles[selected[i].identity] = { model: selected[i].model, effort: selected[i].effort };
    }
    const payload = {
      room_id: input.roomId,
      text: discussionText,
      participants: selected.map(function (p) { return p.identity; }),
      synthesizer: synthesizer,
      agent_profiles: agentProfiles,
      attachment_ids: input.attachments.slice()
    };
    if (input.quotedIds.length) {
      payload.quoted_message_ids = input.quotedIds;
      if (Object.keys(input.quotedSources).length) payload.quoted_sources = input.quotedSources;
    }
    if (input.planReference) payload.plan_reference = input.planReference;
    const signature = JSON.stringify(payload);
    if (signature !== lastDiscussionPayload || !lastDiscussionId) {
      lastDiscussionId = "msg-" + common.generateUUID();
      lastDiscussionPayload = signature;
    }
    payload.client_message_id = lastDiscussionId;
    discussionPending = true;
    chat._setSendPending(true);
    sendButton.disabled = true;
    if (attachButton) attachButton.disabled = true;
    submitButton.disabled = true;
    try {
      await common.invokeBridge("start_discussion", payload);
      lastDiscussionId = null;
      lastDiscussionPayload = null;
      modal.style.display = "none";
      chat.clearSentAttachments(input.key, input.attachments);
      chat.deselectMessages(input.quotedIds);
      if (chat._readPlanReference(input.key) === input.referenceDraft) chat._clearPlanReference(input.key);
      chat.renderPlanReference();
      if (chat._readDraft(input.key) === input.text) chat._clearDraft(input.key);
      if (input.key === currentDraftKey() && textarea.value === input.text) {
        textarea.value = "";
        chat.renderRecipient();
      }
    } catch (err) {
      alert(texts.discussion.startFailed + err.message);
      chat.reloadRejectedAttachments(input.key, input.roomId, input.attachments, err);
    } finally {
      discussionPending = false;
      chat._setSendPending(false);
      sendButton.disabled = chat._isAttachmentBusy() > 0 || textarea.disabled;
      if (attachButton) attachButton.disabled = chat._isAttachmentBusy() > 0 || textarea.disabled;
      updateDiscussionSummary();
    }
  }

  function closeDiscussionModal() {
    if (!modal || (modal.style.display !== "flex" && modal.style.display !== "block")) return false;
    modal.style.display = "none";
    return true;
  }

  function setupDiscussionHandlers() {
    discussionButton.addEventListener("click", function () {
      chat.closeSendMenu();
      openDiscussionModal();
    });
    document.getElementById("btn-close-discussion-modal").addEventListener("click", function () {
      modal.style.display = "none";
    });
    document.getElementById("btn-cancel-discussion").addEventListener("click", function () {
      modal.style.display = "none";
    });
    submitButton.addEventListener("click", handleStartDiscussion);
    if (synthesizerSelect) {
      synthesizerSelect.addEventListener("change", function () {
        synthesizer = synthesizerSelect.value;
      });
    }
  }

  chat.closeDiscussionModal = closeDiscussionModal;
  chat.setupDiscussionHandlers = setupDiscussionHandlers;
  chat._updateDiscussionSummary = updateDiscussionSummary;
  chat._discussionRetryId = function () { return lastDiscussionId; };
})();
