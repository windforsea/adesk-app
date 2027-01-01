(function () {
  "use strict";

  const { common, texts, chat } = window.ADesk;
  const textarea = document.getElementById("chat-textarea");
  const sendButton = document.getElementById("btn-send-message");
  let lastClientMessageId = null;
  let lastAttemptedPayload = null;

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
    chat._applyMessageReferences(payload, quoted.ids, quoted.sources, planReference);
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
      chat._clearSentComposer(draftKey, text, attachmentIds, quoted.ids, referenceDraft, false);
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
