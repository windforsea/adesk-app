(function () {
  "use strict";

  const { common, texts, plan, chat } = window.ADesk;
  const notices = chat._messageSystemNotices;
  const report = chat._messageReportCards;
  const TEXTS = texts;

  function resolveDeliveryModel(entry, msg, state, lookup) {
    const st = state || {};
    const requests = Array.isArray(st.requests) ? st.requests : [];
    const findRequest = lookup ? lookup.request : id => requests.find(q => q.id === id);
    const req = (entry.request_id && findRequest(entry.request_id))
      || (entry.reply_request_id && findRequest(entry.reply_request_id)) || null;
    if (req && req.model) return { model: String(req.model), effort: String(req.effort || "") };
    if (entry.call && entry.call.model) return { model: String(entry.call.model), effort: String(entry.call.effort || "") };
    const runs = Array.isArray(st.runs) ? st.runs : [];
    const findRun = lookup ? lookup.run : id => runs.find(r => r.id === id);
    const run = entry.run_id ? findRun(entry.run_id) : null;
    const runProfile = run && run.agent_profiles && entry.agent_id ? run.agent_profiles[entry.agent_id] : null;
    if (runProfile && runProfile.model) return { model: String(runProfile.model), effort: String(runProfile.effort || "") };
    const reqIds = [entry.reply_request_id, entry.request_id].filter(Boolean);
    if (reqIds.length && Array.isArray(st.messages)) {
      for (let i = 0; i < reqIds.length; i += 1) {
        const reqId = reqIds[i];
        for (const reply of st.messages) {
          if (!reply || reply.id === (msg && msg.id) || reply.request_id !== reqId) continue;
          const info = chat._resolveMessageModel(reply, st);
          if (info && info.model) return info;
        }
      }
    }
    const payloadProfiles = msg && msg.input_payload && msg.input_payload.agent_profiles;
    const payloadProfile = payloadProfiles && entry.agent_id ? payloadProfiles[entry.agent_id] : null;
    if (payloadProfile && payloadProfile.model) {
      return { model: String(payloadProfile.model), effort: String(payloadProfile.effort || "") };
    }
    return { model: "", effort: "" };
  }

  function deliveryEntries(msg, state, lookup) {
    if (!Array.isArray(msg.deliveries)) return msg.delivery ? [msg.delivery] : [];
    return msg.deliveries.map(function (entry) {
      if (!["new", "scheduled"].includes(entry.kind) || ["completed", "failed"].includes(entry.status)) return entry;
      const request = lookup ? lookup.request(entry.request_id) : ((state || {}).requests || []).find(q => q.id === entry.request_id);
      const run = lookup ? lookup.run(entry.run_id) : ((state || {}).runs || []).find(r => r.id === entry.run_id);
      const status = run && common.isStoppedStatus(run.status) ? run.status
        : request ? request.status : run ? run.status : (entry.call || {}).status || entry.status;
      const view = request && ((state || {}).request_views || {})[request.id];
      const waiting = status === common.requestStatus.RUNNING && view && view.session_wait === true;
      return { ...entry, status: waiting ? common.requestStatus.QUEUED : status };
    });
  }

  function sessionReason(reason) {
    return Object.hasOwn(TEXTS.session.reasons, reason) ? TEXTS.session.reasons[reason] : undefined;
  }

  const DELIVERY_ERROR_PREFIXES = ["write_failed: ", "delivery_rejected: "];

  function deliveryReason(entry) {
    if (["new", "scheduled"].includes(entry.kind) && entry.status === "failed") return "";
    const reason = entry.reason;
    const newSessionReason = sessionReason(reason);
    if (newSessionReason) return TEXTS.session.newPrefix + newSessionReason;
    if (entry.status === "next_turn" && reason === "turn_boundary") return "";
    const known = TEXTS.delivery.reasons;
    if (Object.hasOwn(known, reason)) return known[reason];
    const prefix = DELIVERY_ERROR_PREFIXES.find(value => reason.startsWith(value));
    return (prefix && reason.slice(prefix.length)) || reason;
  }

  function createDeliveryList(msg, state, entries, lookup) {
    const list = document.createElement("div");
    list.className = "message-deliveries";
    const texts = TEXTS.delivery;
    list.setAttribute("aria-label", texts.listLabel);
    (entries || deliveryEntries(msg, state, lookup)).forEach(function (entry) {
      const calls = texts.calls;
      const call = Object.hasOwn(calls, entry.status) ? calls[entry.status] : undefined;
      const queuedFailure = entry.status === "queued" && entry.reason && !Object.hasOwn(texts.reasons, entry.reason);
      const text = ["new", "scheduled"].includes(entry.kind) ? call
        : entry.status === "same_turn" ? texts.sameTurn : entry.status === "next_turn" ? texts.nextTurn
        : entry.status === "queued" ? (queuedFailure ? texts.queuedFailed : texts.queued)
        : call;
      if (!text) return;
      const row = document.createElement("div");
      row.className = "message-delivery-item";
      ["agent_id", "run_id", "request_id", "reply_request_id"].forEach(function (key) {
        if (entry[key]) row.setAttribute("data-" + key.replaceAll("_", "-"), entry[key]);
      });
      if (entry.agent_id) {
        common.createNode(row, "span", "@" + common.agentDisplayName(entry.agent_id), "target-badge");
      }
      const modelInfo = resolveDeliveryModel(entry, msg, state, lookup);
      const modelBadge = common.createModelBadge(state, modelInfo.model, modelInfo.effort);
      if (modelBadge) row.appendChild(modelBadge);
      const badge = document.createElement("span");
      badge.className = "message-delivery" + (queuedFailure || entry.status === "failed" ? " is-failed" : "");
      badge.textContent = (entry.agent_id ? "· " : "")
        + (entry.kind === "scheduled" ? texts.scheduled : "") + text;
      row.appendChild(badge);
      const reasonText = entry.reason ? deliveryReason(entry) : "";
      if (reasonText) {
        const reason = document.createElement("span");
        reason.className = "message-delivery-reason";
        reason.textContent = reasonText;
        reason.setAttribute("data-overflow-tooltip", reasonText);
        row.appendChild(reason);
      }
      list.appendChild(row);
    });
    const control = msg.implementation_control || {};
    const controlTexts = TEXTS.control.status;
    const controlText = Object.hasOwn(controlTexts, control.status) ? controlTexts[control.status] : "";
    if (controlText) {
      const row = document.createElement("div");
      row.className = "message-delivery-item";
      const badge = document.createElement("span");
      badge.className = "message-delivery";
      badge.textContent = controlText + (["ignored", "format_error", "expired"].includes(control.status) && control.reason
        ? " · " + control.reason : "");
      row.appendChild(badge);
      if (control.status === "held" && !msg.archive_file) {
        const cancel = document.createElement("button");
        cancel.type = "button";
        cancel.className = "btn btn-secondary btn-sm held-instruction-cancel";
        cancel.textContent = TEXTS.control.cancel;
        cancel.addEventListener("click", async function (e) {
          if (e && typeof e.stopPropagation === "function") e.stopPropagation();
          if (cancel.disabled) return;
          cancel.disabled = true;
          try {
            await common.invokeBridge("cancel_held_instruction", msg.id);
          } catch (error) {
            cancel.disabled = false;
            common.showInputError(error);
          }
        });
        row.appendChild(cancel);
      }
      list.appendChild(row);
    }
    return list;
  }

  function isAiMessage(msg) {
    return Boolean(msg && msg.ai_message && typeof msg.ai_message === "object"
      && (msg.ai_message.direction === "in" || msg.ai_message.direction === "out"));
  }

  function createAiMessageStatus(aiMsg) {
    const statusTexts = TEXTS.aiMessage.status;
    const statusText = Object.hasOwn(statusTexts, aiMsg.status) ? statusTexts[aiMsg.status] : "";
    const reasonText = typeof aiMsg.reason === "string" ? aiMsg.reason : "";
    if (!statusText && !reasonText) return null;
    const list = document.createElement("div");
    list.className = "message-deliveries ai-message-status";
    const row = document.createElement("div");
    row.className = "message-delivery-item";
    if (statusText) {
      const badge = document.createElement("span");
      badge.className = "message-delivery"
        + (aiMsg.status === "failed" || aiMsg.status === "unknown" ? " is-failed" : "");
      badge.textContent = statusText;
      row.appendChild(badge);
    }
    if (reasonText) {
      const reason = document.createElement("span");
      reason.className = "message-delivery-reason";
      reason.textContent = reasonText;
      reason.setAttribute("data-overflow-tooltip", reasonText);
      row.appendChild(reason);
    }
    list.appendChild(row);
    return list;
  }

  function appendAiMessageStatus(card, msg) {
    const status = createAiMessageStatus(msg.ai_message);
    if (status) card.appendChild(status);
  }

  function appendDeliveryList(card, msg, st, entries, lookup) {
    const deliveryList = createDeliveryList(msg, st, entries, lookup);
    if (deliveryList.children.length) card.appendChild(deliveryList);
  }

  function appendSenderBadges(header, msg, st, humanKind, options) {
    const isHuman = Boolean(humanKind);
    const isAiMsg = isAiMessage(msg);
    const omitTargetBadge = Boolean(options && options.omitTargetBadge);
    const senderEl = document.createElement("span");
    senderEl.className = "sender-name";
    if (msg.remote) {
      const owner = common.hubDisplayName(st, msg.room_id, msg.remote);
      const avatar = common.createPersonAvatar(owner);
      if (!isHuman) avatar.classList.add("is-small");
      header.appendChild(avatar);
      senderEl.textContent = isHuman ? owner : msg.remote.ai + " · " + owner;
    } else if (isAiMsg) {
      const info = msg.ai_message;
      const isOut = info.direction === "out";
      const label = isOut ? TEXTS.aiMessage.sent : TEXTS.aiMessage.received;
      common.createNode(header, "span", label, "ai-message-direction " + (isOut ? "is-out" : "is-in"));
      senderEl.className = "sender-name ai-message-peer";
      senderEl.textContent = [info.pc, info.project, info.room || TEXTS.feed.roomFallback, info.agent]
        .filter(Boolean).join(" › ");
    } else if (isHuman) {
      senderEl.textContent = msg.name || msg.sender;
      if (humanKind === "other") header.appendChild(common.createPersonAvatar(msg.name));
    } else {
      let rawSender = msg.sender || "AI";
      let aiName = rawSender;
      const parenIdx = rawSender.indexOf("(");
      if (parenIdx !== -1) {
        aiName = rawSender.slice(0, parenIdx).trim();
      }
      const agents = (st && st.settings && st.settings.agents) || [];
      const matched = agents.find(function (a) {
        return a.identity === rawSender || a.name === rawSender || a.name === aiName;
      });
      senderEl.textContent = matched ? matched.name : (aiName || rawSender);
    }
    if (humanKind !== "self") header.appendChild(senderEl);
    if (msg.hub_unsent) {
      common.createNode(header, "span", TEXTS.hub.unsent, "message-unsent");
    }
    if (msg.applicant_agent_id) {
      common.createNode(header, "span", TEXTS.badges.applicant + common.agentDisplayName(msg.applicant_agent_id), "task-report-applicant");
    }

    if (msg.target && msg.target !== "ALL" && !omitTargetBadge) {
      common.createNode(header, "span", "@" + common.agentDisplayName(msg.target), "target-badge");
    }

    const modelInfo = !isHuman && !isAiMsg ? chat._resolveMessageModel(msg, st) : { model: "", effort: "" };
    const modelBadge = !isHuman && !isAiMsg ? common.createModelBadge(st, modelInfo.model, modelInfo.effort) : null;
    if (modelBadge) header.appendChild(modelBadge);

    const session = msg.chat_session;
    if (!isHuman && !isAiMsg && session && typeof session === "object" && !Array.isArray(session)) {
      let sessionText = "";
      if (session.mode === "new") sessionText = session.reason
        ? TEXTS.session.newPrefix + (sessionReason(session.reason) || session.reason) : TEXTS.session.newSession;
      else if (session.mode === "resume" && Number.isInteger(session.context_tokens) && session.context_tokens >= 0
               && typeof session.estimated === "boolean" && !(session.estimated && session.context_tokens === 0)) {
        sessionText = (session.estimated ? TEXTS.session.estimated : "") + common.formatTokensK(session.context_tokens);
      }
      if (sessionText) {
        common.createNode(header, "span", sessionText, "session-info-badge");
      }
    }
  }

  function appendMessageActions(header, card, msg, st, group, groupIds) {
    const isArchive = Boolean(msg.archive_file);
    const selectEl = document.createElement("input");
    selectEl.type = "checkbox";
    selectEl.className = "message-select";
    selectEl.setAttribute("aria-label", TEXTS.messageActions.selectHint);
    selectEl.setAttribute("data-tooltip", TEXTS.messageActions.selectHint);
    selectEl.setAttribute("data-message-id", msg.id);
    selectEl.checked = groupIds.length ? groupIds.some(chat.isMessageSelected) : chat.isMessageSelected(msg.id);
    selectEl.addEventListener("change", function () {
      const ids = Array.isArray(card._progressGroupIds) && card._progressGroupIds.length ? card._progressGroupIds : [msg.id];
      const known = (st && st.messages) || [];
      ids.forEach(function (id) {
        const found = selectEl.checked && (
          id === msg.id ? msg
            : group.find(function (m) { return m.id === id; })
              || known.find(function (m) { return m.id === id; })
        );
        chat.setMessageSelected(id, selectEl.checked, found);
      });
      chat.refreshMessageSelection();
    });
    header.appendChild(selectEl);

    const timeEl = document.createElement("span");
    timeEl.className = "message-time";
    const lastMsg = group[group.length - 1] || msg;
    const timeSource = lastMsg.created_at || msg.created_at;
    timeEl.textContent = timeSource ? new Date(timeSource).toLocaleTimeString(common.dateLocale) : "";
    header.appendChild(timeEl);

    const copyBtn = document.createElement("button");
    copyBtn.type = "button";
    copyBtn.className = "btn btn-icon btn-xs btn-copy-message";
    copyBtn.setAttribute("aria-label", TEXTS.messageActions.copy);
    copyBtn.setAttribute("data-message-id", msg.id);
    copyBtn.appendChild(common.icon("copy"));
    const combinedText = group.length > 1
      ? group.map(function (m) { return m.text || ""; }).join("\n")
      : (msg.text || "");
    copyBtn.addEventListener("click", function (e) {
      if (e && typeof e.stopPropagation === "function") e.stopPropagation();
      chat.copyWithFeedback(card._messageText, copyBtn);
    });
    header.appendChild(copyBtn);

    if (!isArchive && !msg.remote) {
      const delBtn = document.createElement("button");
      delBtn.type = "button";
      delBtn.className = "btn btn-icon btn-xs btn-delete-message";
      delBtn.setAttribute("aria-label", TEXTS.messageActions.delete);
      delBtn.setAttribute("data-message-id", msg.id);
      delBtn.appendChild(common.icon("trash-2"));

      let deleting = false;
      delBtn.addEventListener("click", async function (e) {
        if (e && typeof e.stopPropagation === "function") e.stopPropagation();
        if (deleting || delBtn.disabled) return;
        deleting = true;
        delBtn.disabled = true;
        try {
          const ids = Array.isArray(card._progressGroupIds) ? card._progressGroupIds : groupIds;
          const targets = ids.length > 1 ? ids.slice() : [msg.id];
          const results = await Promise.allSettled(targets.map(id => common.invokeBridge("delete_message", id)));
          chat.deselectMessages(targets.filter((id, index) => results[index].status === "fulfilled"));
          const failed = results.find(result => result.status === "rejected");
          if (failed) throw failed.reason;
        } catch (err) { common.showInputError(err); }
        finally { deleting = false; delBtn.disabled = false; }
      });
      header.appendChild(delBtn);
    }
    card._messageText = combinedText;
  }

  function createMessageBody(msg, isHuman, showBody, currentWorker, st, group) {
    const body = document.createElement("div");
    body.className = "message-body";
    if (isAiMessage(msg)) {
      if (showBody) body.textContent = msg.text || "";
      return body;
    }
    if (isHuman) {
      body.classList.add("md-body");
      common.renderMarkdownInto(body, msg.text || "");
    } else if (showBody) {
      body.classList.add("md-body");
      if (chat._isGroupableProgress(msg, currentWorker, st)) {
        for (let i = 0; i < group.length; i++) {
          body.appendChild(chat._createProgressLine(group[i]));
        }
      } else {
        const gallery = chat.createImageGallery(common.renderMarkdownInto(body, chat._withoutSessionMark(msg.text)), true);
        if (gallery) body.appendChild(gallery);
      }
    }
    chat.addCodeCopyButtons(body);
    return body;
  }

  function appendPlanReference(card, msg) {
    if (msg && msg.archive_file) return;
    const ref = msg.input_payload.plan_reference;
    const refBox = document.createElement("div");
    refBox.className = "message-plan-reference";

    const titleText = ref.title || ref.path;
    common.createNode(refBox, "span", TEXTS.planReference.titlePrefix + titleText, "plan-ref-title");
    if (ref.path) {
      common.createNode(refBox, "span", " · ", "plan-ref-sep");
      common.createNode(refBox, "span", ref.path, "plan-ref-target");
    }

    const viewBtn = document.createElement("button");
    viewBtn.type = "button";
    viewBtn.className = "btn btn-xs btn-secondary btn-view-plan-source";
    viewBtn.textContent = TEXTS.planReference.viewSource;
    viewBtn.setAttribute("aria-label", TEXTS.planReference.viewSource);
    viewBtn.addEventListener("click", function (e) {
      if (e && typeof e.stopPropagation === "function") e.stopPropagation();
      if (plan.planWorkspace && typeof plan.planWorkspace.openSource === "function") {
        plan.planWorkspace.openSource(Object.assign({}, ref));
      }
    });
    refBox.appendChild(viewBtn);

    card.appendChild(refBox);
  }

  function noticeBox(tone, className, title, items) {
    const box = common.createNoticeBox(tone, title, items);
    box.classList.add(...className.split(" "));
    return box;
  }

  function appendDelegationItems(card, msg) {
    const delegationItems = Array.isArray(msg.delegation_reports)
      ? msg.delegation_reports.filter(item => item && typeof item.class === "string") : [];
    if (!delegationItems.length) return;
    const labels = TEXTS.messageBoxes.delegationClasses;
    const rows = delegationItems.map(function (item) {
      const row = document.createElement("span");
      row.className = "delegation-item";
      row.textContent = item.id + " · " + (Object.hasOwn(labels, item.class) ? labels[item.class] : item.class)
        + TEXTS.messageBoxes.attempt + item.attempt;
      return row;
    });
    card.appendChild(noticeBox("warning", "message-delegation-items", "", rows));
  }

  function appendMessageNotices(card, msg) {
    if (msg.attachments && msg.attachments.length) {
      const attachments = document.createElement("div");
      attachments.className = "attachment-list message-attachments";
      chat.renderAttachmentItems(attachments, msg.attachments, null, msg);
      card.appendChild(attachments);
    }
    if (!msg.plan_target && !msg.exhaustion && !plan.usesResultWarnings(msg) && Array.isArray(msg.processing_errors)
        && msg.processing_errors.length > 0) {
      card.appendChild(noticeBox("error", "message-error-box", TEXTS.messageBoxes.processingErrors,
        msg.processing_errors));
    }
    if (msg.delegation_warning) {
      common.createNode(card, "div", msg.delegation_warning,
        "message-error-box message-delegation-warning message-box message-box-warning");
    }
    appendDelegationItems(card, msg);
    if (msg.report_note) {
      common.createNode(card, "div", msg.report_note, "message-report-note");
    }
    if (!msg.exhaustion && !plan.usesResultWarnings(msg) && msg.execution_error) {
      card.appendChild(noticeBox("error", "message-execution-error-box", TEXTS.messageBoxes.executionError,
        msg.execution_error));
    }
  }

  const MARKER_VALUE_LABELS = TEXTS.messageBoxes.markerValues;

  function appendMarkerValues(card, msg) {
    const items = (Array.isArray(msg.markers) ? msg.markers : []).filter(marker =>
      marker && MARKER_VALUE_LABELS[marker.name] && typeof marker.value === "string" && marker.value.trim() &&
      (marker.name !== "위임중지" || marker.applied === true));
    if (!items.length) return;
    const box = document.createElement("div");
    box.className = "message-marker-values message-box md-body";
    items.forEach(marker => {
      const row = document.createElement("div");
      row.className = "message-marker-value";
      row.appendChild(document.createTextNode(MARKER_VALUE_LABELS[marker.name] + ": "));
      common.renderMarkdownInlineInto(row, marker.value.trim());
      if (marker.name === "허브전송" && msg.hub_forward?.sent === false) {
        const pending = document.createElement("span");
        pending.className = "message-unsent";
        pending.textContent = TEXTS.messageBoxes.hubForwardPending;
        row.appendChild(document.createTextNode(" "));
        row.appendChild(pending);
      }
      box.appendChild(row);
    });
    card.appendChild(box);
  }

  function gitWarningRows(evidence) {
    const preexisting = Array.isArray(evidence.preexisting_changes)
      ? TEXTS.taskReport.preexistingChanges + ": " + evidence.preexisting_changes.map(item => item.path).join(", ") : null;
    return evidence.git_warnings.filter(line => line !== preexisting);
  }

  function inlineNode(tag, className, source) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    common.renderMarkdownInlineInto(node, source);
    return node;
  }

  function appendUserChecks(card, msg) {
    const areas = Array.isArray(msg.qa)
      ? msg.qa.filter(item => item && typeof item.area === "string" && Array.isArray(item.steps)) : [];
    if (!areas.length) return;
    const box = noticeBox("info", "message-qa-box md-body", TEXTS.messageBoxes.userChecks);
    areas.forEach(function (item) {
      box.appendChild(inlineNode("div", "message-qa-area", item.area));
      box.appendChild(common.createCardList(item.steps.map(step => inlineNode("span", "", step))));
    });
    card.appendChild(box);
  }

  function appendEvidenceNotices(card, msg) {
    const evidence = msg.evidence || {};
    if (Array.isArray(evidence.unverified) && evidence.unverified.length > 0) {
      card.appendChild(noticeBox("warning", "message-unverified-box", TEXTS.messageBoxes.unverified, evidence.unverified));
    }
    appendUserChecks(card, msg);
    if (evidence.commit_error) {
      card.appendChild(chat._createCommitError(evidence.commit_error));
    }
    const gitWarnings = Array.isArray(evidence.git_warnings) ? gitWarningRows(evidence) : [];
    if (gitWarnings.length > 0 && !plan.usesResultWarnings(msg)) {
      card.appendChild(noticeBox("warning", "message-unverified-box", TEXTS.messageBoxes.gitCheck, gitWarnings));
    }
    const assertionWarning = chat.createAssertionWarning(msg.evidence);
    if (assertionWarning) card.appendChild(assertionWarning);
  }

  chat._messageCards = {
    isAiMessage, deliveryEntries, createDeliveryList, appendAiMessageStatus,
    createSystemNotice: notices.createSystemNotice, appendSenderBadges, appendMessageActions,
    createMessageBody, appendDeliveryList, appendPlanReference, appendMessageNotices, appendEvidenceNotices,
    appendMarkerValues,
    arrangeReportResult: report.arrangeReportResult,
    wrapReportGroup: report.wrapReportGroup,
  };
})();
