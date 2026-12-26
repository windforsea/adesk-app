(function () {
  "use strict";

  const { common, texts, chat } = window.ADesk;
  const textarea = document.getElementById("chat-textarea");
  const sendButton = document.getElementById("btn-send-message");
  let lastClientMessageId = null;
  let lastAttemptedPayload = null;

  function isActiveDraft(draftKey) {
    const state = common.getCurrentState();
    return draftKey === common.getDraftKey((state.settings || {}).project_root, state.active_room_id);
  }

  async function handleSendMessage() {
    if (chat._isSendPending() || chat._isAttachmentBusy()) return;
    const text = textarea.value;
    if (!text || !text.trim()) return;

    if (!common.getCurrentState() || !common.getCurrentState().active_room_id) {
      common.showInputError(texts.input.noRoom);
      return;
    }

    const planReference = chat.getPendingPlanReference();

    const effectiveTarget = chat.effectiveRecipientTarget(common.getCurrentState());
    const hasMentions = chat.recipientMentions(text).length > 0;
    const target = hasMentions ? "" : effectiveTarget;
    const hubRoom = Boolean((common.activeRoom(common.getCurrentState()) || {}).hub);
    if (!target && !hasMentions && !hubRoom) {
      common.showInputError(texts.input.noRecipient);
      return;
    }

    const quoted = chat.withQuotedMessages(text);
    const payload = {
      room_id: common.getCurrentState().active_room_id,
      text: quoted.text,
      mode: "mention"
    };
    if (target) {
      payload.target = target;
      payload.card = chat.effectiveRecipientCard(common.getCurrentState());
    }
    const attachmentIds = chat.pendingAttachments(common.getCurrentState()).map(a => a.id);
    if (attachmentIds.length) payload.attachment_ids = attachmentIds;
    if (quoted.ids.length) {
      payload.quoted_message_ids = quoted.ids;
      if (quoted.sources && Object.keys(quoted.sources).length) payload.quoted_sources = quoted.sources;
    }
    if (planReference) payload.plan_reference = planReference;
    const draftKey = common.getDraftKey(common.getCurrentState().settings.project_root, common.getCurrentState().active_room_id);
    const referenceDraft = chat._readPlanReference(draftKey);
    const signature = JSON.stringify(payload);
    if (lastAttemptedPayload !== signature || !lastClientMessageId) {
      lastClientMessageId = "msg-" + common.generateUUID();
      lastAttemptedPayload = signature;
    }
    payload.client_message_id = lastClientMessageId;

    chat._setSendPending(true);
    sendButton.disabled = true;
    try {
      await common.invokeBridge("send_message", payload);
      const sameReference = chat._readPlanReference(draftKey) === referenceDraft;
      if (sameReference) chat._clearPlanReference(draftKey);
      chat.renderPlanReference();
      chat.clearSentAttachments(draftKey, attachmentIds);
      chat.deselectMessages(quoted.ids);
      if (sameReference && chat._readDraft(draftKey) === text) chat._clearDraft(draftKey);
      if (sameReference && textarea.value === text && isActiveDraft(draftKey)) {
        textarea.value = "";
        chat.renderRecipient();
      }
      lastClientMessageId = null;
      lastAttemptedPayload = null;
    } catch (err) {
      common.showInputError(err);
      chat.reloadRejectedAttachments(draftKey, payload.room_id, attachmentIds, err);
    } finally {
      chat._setSendPending(false);
      sendButton.disabled = textarea.disabled || chat._isAttachmentBusy() > 0;
      textarea.focus();
    }
  }

  function entersNewline() {
    return common.isRemoteScreen() && Boolean(window.matchMedia?.("(pointer: coarse)")?.matches);
  }

  function setupSendHandlers() {
    sendButton.addEventListener("click", handleSendMessage);
    textarea.addEventListener("keydown", function (e) {
      if (e.key === "Enter" && !e.shiftKey) {
        if (e.isComposing || e.keyCode === 229 || entersNewline()) return;
        e.preventDefault();
        handleSendMessage();
      }
    });
  }

  chat.setupSendHandlers = setupSendHandlers;
  chat._sendRetryId = function () { return lastClientMessageId; };
})();
