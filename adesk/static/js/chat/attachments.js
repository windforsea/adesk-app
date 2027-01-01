(function () {
  "use strict";

  const { common, texts, chat, web } = window.ADesk;
  const MAX_IMAGE = 5 * 1024 * 1024;
  const MAX_FILE = 20 * 1024 * 1024;
  const MAX_IMAGE_READ = 50 * 1024 * 1024;
  const drafts = new Map();
  const textarea = document.getElementById("chat-textarea");
  const sendButton = document.getElementById("btn-send-message");
  const attachButton = document.getElementById("btn-attach");
  const uploadNotice = document.getElementById("attachment-upload-notice");
  let busy = 0;
  let activeDraftKey = null;

  function draft(key) {
    if (!drafts.has(key)) drafts.set(key, { items: [], loaded: false, loading: null, retryNeeded: false });
    return drafts.get(key);
  }

  function pendingAttachments(state) {
    if (!state || !state.active_room_id) return [];
    return draft(common.roomKey(state)).items;
  }

  function isAttachmentLocked() {
    return chat._isSendPending() || busy > 0 || textarea.disabled;
  }

  function setBusy(delta) {
    busy += delta;
    const locked = isAttachmentLocked();
    sendButton.disabled = locked;
    if (attachButton) attachButton.disabled = locked;
    if (chat._updateDiscussionSummary) chat._updateDiscussionSummary();
  }

  function transferStatus(state, message, item) {
    if (!message || !message.remote) return "";
    const status = (common.hubLive(state, message.room_id).attachments || {})[item.id];
    return status === "receiving" || status === "failed" ? status : "";
  }

  function transferStatuses(state, message) {
    return (message.attachments || []).map(function (item) { return transferStatus(state, message, item); });
  }

  function fileChipLabel(item, label, roomId, key, available) {
    const content = document.createElement(available ? "button" : "span");
    content.appendChild(common.icon("file", { size: 12 }));
    content.appendChild(label);
    if (available) {
      content.type = "button";
      content.className = "btn btn-xs btn-secondary";
      content.setAttribute("aria-label", texts.attachments.openFile(item.name));
      content.addEventListener("click", async function () {
        if (common.roomKey() !== key) return;
        try {
          const result = await common.invokeBridge("attachment_path", roomId, item.id);
          if (common.roomKey() === key) await web.artifactPreview.openAttachment(result.path);
        } catch (err) {
          common.showInputError(err);
        }
      });
    }
    return content;
  }

  function renderAttachmentItems(container, items, remove, message) {
    container.replaceChildren();
    const state = common.getCurrentState();
    const key = state && common.roomKey(state);
    const roomId = (message && message.room_id) || (state && state.active_room_id);
    items.forEach(function (item) {
      const chip = document.createElement("div");
      const transfer = transferStatus(state, message, item);
      chip.className = "attachment-chip";
      if (transfer) chip.setAttribute("data-transfer", transfer);
      if (item.kind !== "file" && item.thumb) {
        const img = document.createElement("img");
        img.src = item.thumb;
        img.alt = item.name;
        if (item.kind === "image" && !item.deleted) {
          const preview = document.createElement("button");
          preview.type = "button";
          preview.className = "attachment-preview";
          preview.setAttribute("aria-label", texts.attachments.preview(item.name));
          preview.appendChild(img);
          preview.addEventListener("click", async function () {
            preview.disabled = true;
            try {
              const result = await common.invokeBridge("read_attachment", roomId, item.id);
              if (!common.getCurrentState() || common.roomKey(common.getCurrentState()) !== key) return;
              chat.openImageViewer({ name: item.name, src: result.expired ? item.thumb : result.data_url,
                expired: result.expired, returnFocus: preview });
            } catch (err) {
              common.showInputError(err);
            } finally {
              preview.disabled = false;
            }
          });
          chip.appendChild(preview);
        } else {
          chip.appendChild(img);
        }
      }
      const label = document.createElement("span");
      label.textContent = item.name + " · " + (item.size / 1024).toFixed(1) + "KB" + (item.resized ? texts.attachments.resized : "") + (item.deleted ? texts.attachments.deleted : "") + (transfer ? texts.attachments[transfer] : "");
      if (item.kind === "file") {
        chip.appendChild(fileChipLabel(item, label, roomId, key, roomId && !item.deleted && !transfer));
      } else {
        chip.appendChild(label);
      }
      if (remove) {
        const button = document.createElement("button");
        button.type = "button";
        button.className = "btn btn-xs attachment-remove";
        button.textContent = "×";
        button.setAttribute("aria-label", texts.attachments.remove(item.name));
        button.addEventListener("click", function () { remove(item.id); });
        chip.appendChild(button);
      }
      container.appendChild(chip);
    });
  }

  let renderedPending = null;
  function attachmentFields(item) {
    return [item, item.id, item.name, item.size, item.kind, item.thumb, item.resized, item.deleted];
  }

  function samePending(rendered, key, items) {
    if (!rendered || rendered.key !== key || rendered.items.length !== items.length) return false;
    return items.every((item, index) => attachmentFields(item).every((value, field) => value === rendered.items[index][field]));
  }

  function renderPendingAttachments(contextAlreadyRendered = false) {
    const container = document.getElementById("attachment-chips");
    if (!container) return;
    const state = common.getCurrentState();
    const items = pendingAttachments(state);
    const key = state && state.active_room_id ? common.roomKey(state) + "\n" + document.documentElement.getAttribute("lang") : null;
    if (!samePending(renderedPending, key, items) || container.children.length !== items.length) {
      renderAttachmentItems(container, items, removePendingAttachment);
      renderedPending = { key, items: items.map(attachmentFields) };
    }
    container.style.display = items.length ? "flex" : "none";
    if (!contextAlreadyRendered) chat.refreshContextMeter();
  }

  function linkedAttachments(state) {
    const retryIds = [chat._sendRetryId(), chat._discussionRetryId()].filter(Boolean);
    const linked = { retry: new Set(), sent: new Set() };
    ((state && state.messages) || []).forEach(function (message) {
      const ids = retryIds.includes(message.client_message_id) ? linked.retry : linked.sent;
      (message.attachments || []).forEach(function (item) { ids.add(item.id); });
    });
    return linked;
  }

  function dropSentAttachments(state) {
    const items = pendingAttachments(state);
    if (!items.length || chat._isSendPending()) return;
    const sent = linkedAttachments(state).sent;
    if (items.some(item => sent.has(item.id))) draft(common.roomKey(state)).items = items.filter(item => !sent.has(item.id));
  }

  async function restorePendingAttachments(state, retry = false, { contextAlreadyRendered = false } = {}) {
    dropSentAttachments(state);
    renderPendingAttachments(contextAlreadyRendered);
    const key = state.active_room_id ? common.roomKey(state) : null;
    const roomChanged = key !== activeDraftKey;
    activeDraftKey = key;
    if (key === null) return;
    const api = window.pywebview && window.pywebview.api;
    if (!api || typeof api.list_pending_attachments !== "function") return;
    const entry = draft(key);
    if (entry.loaded) return;
    if (entry.loading) return entry.loading;
    if (entry.retryNeeded && !roomChanged && !retry) return;
    setBusy(1);
    entry.loading = common.invokeBridge("list_pending_attachments", state.active_room_id).then(function (result) {
      entry.items = result.attachments || [];
      entry.loaded = true;
      renderPendingAttachments();
    }).catch(function (err) {
      entry.retryNeeded = true;
      common.showInputError(err);
    }).finally(function () { entry.loading = null; setBusy(-1); });
    return entry.loading;
  }

  function readDataURL(file) {
    return new Promise(function (resolve, reject) {
      const reader = new window.FileReader();
      reader.onload = function () { resolve(reader.result); };
      reader.onerror = reader.onabort = function () { reject(new Error(texts.attachments.readFailed)); };
      reader.readAsDataURL(file);
    });
  }

  function dataSize(url) {
    const encoded = url.split(",")[1];
    return encoded.length * 3 / 4 - (encoded.endsWith("==") ? 2 : encoded.endsWith("=") ? 1 : 0);
  }

  function imageMime(encoded) {
    const header = window.atob(encoded.slice(0, 40));
    return header.startsWith("\x89PNG\r\n\x1a\n") ? "image/png" : header.startsWith("\xff\xd8\xff") ? "image/jpeg" :
      header.startsWith("GIF87a") || header.startsWith("GIF89a") ? "image/gif" :
        header.startsWith("RIFF") && header.slice(8, 12) === "WEBP" ? "image/webp" : null;
  }

  async function prepareAttachment(file, imagesOnly) {
    const large = file.size > MAX_FILE;
    const tooBigToRead = file.size > MAX_IMAGE_READ;
    let url = await readDataURL(large ? file.slice(0, 30) : file);
    const encoded = url.split(",")[1];
    const mime = imageMime(encoded);
    if (!mime && imagesOnly) throw new Error(texts.attachments.imageUnreadable);
    if (!mime && large) throw new Error(texts.attachments.fileTooLarge);
    if (mime && tooBigToRead) throw new Error(texts.attachments.imageReadLimit);
    let name = file.name || "screenshot.png";
    let thumb = "";
    let resized = false;
    if (mime) {
      url = "data:" + mime + ";base64," + (large ? (await readDataURL(file)).split(",")[1] : encoded);
      const image = await common.loadImage(url).catch(function () {
        throw new Error(texts.attachments.imageUnreadable);
      });
      const size = common.imageSize(image);
      if (file.size > MAX_IMAGE || Math.max(size.width, size.height) > 4000) {
        let side = Math.min(2576, Math.max(size.width, size.height));
        let canvas = common.imageCanvas(image, side);
        url = canvas.toDataURL("image/png");
        let format = "image/png";
        if (dataSize(url) > MAX_IMAGE) {
          const pixels = canvas.getContext("2d").getImageData(0, 0, canvas.width, canvas.height).data;
          let transparent = false;
          for (let i = 3; i < pixels.length; i += 4) {
            if (pixels[i] !== 255) { transparent = true; break; }
          }
          if (!transparent) format = "image/jpeg";
        }
        if (format === "image/jpeg") url = canvas.toDataURL(format, 0.9);
        while (dataSize(url) > MAX_IMAGE && side > 1) {
          side = Math.max(1, Math.floor(side * 0.75));
          canvas = common.imageCanvas(image, side);
          url = canvas.toDataURL(format, 0.9);
        }
        if (dataSize(url) > MAX_IMAGE) throw new Error(texts.attachments.imageTooLarge);
        name = name.replace(/\.[^.]*$/, "") + (url.startsWith("data:image/png") ? ".png" : ".jpg");
        resized = true;
      }
      let side = 160;
      do {
        thumb = common.imageCanvas(image, side).toDataURL("image/jpeg", 0.7);
        side = Math.floor(side / 2);
      } while (thumb.length > 24 * 1024 && side >= 1);
      if (thumb.length > 24 * 1024) throw new Error(texts.attachments.thumbTooLarge);
    }
    return { name: name, data_base64: url.split(",")[1], thumb: thumb, resized: resized };
  }

  async function reloadPendingAttachments(entry, roomId, removedId) {
    setBusy(1);
    try {
      const listed = (await common.invokeBridge("list_pending_attachments", roomId)).attachments || [];
      const retry = linkedAttachments(common.getCurrentState()).retry;
      entry.items = listed.concat(entry.items.filter(item => retry.has(item.id) && item.id !== removedId &&
        !listed.some(a => a.id === item.id)));
      renderPendingAttachments();
    } catch {
      entry.loaded = false;
    } finally {
      setBusy(-1);
    }
  }

  function isServerRejection(err) {
    return !common.isRemoteScreen() || err.name === "Error";
  }

  function reloadRejectedAttachments(key, roomId, ids, err) {
    if (ids.length && isServerRejection(err)) reloadPendingAttachments(draft(key), roomId);
  }

  async function uploadAttachment(entry, roomId, payload) {
    try {
      const result = await common.invokeBridge("add_attachment", Object.assign(payload, { room_id: roomId }));
      return result.attachment;
    } catch (err) {
      if (isServerRejection(err)) throw err;
      await reloadPendingAttachments(entry, roomId);
      const failure = new Error(texts.attachments.uploadFailed);
      failure.lost = true;
      throw failure;
    }
  }

  function formatFileError(file, err) {
    const reason = err && err.message ? err.message : String(err);
    return file && file.name ? file.name + ": " + reason : reason;
  }

  async function addAttachmentFiles(files, imagesOnly = false) {
    if (isAttachmentLocked()) return;
    const selectedFiles = Array.from(files);
    if (!selectedFiles.length) return;
    const state = common.getCurrentState();
    if (!state || !state.active_room_id) { common.showInputError(texts.input.noRoom); return; }
    const key = common.roomKey(state);
    const roomId = state.active_room_id;
    const projectRoot = common.projectRoot(state);
    const entry = draft(key);
    const failures = [];
    setBusy(1);
    try {
      uploadNotice.hidden = !common.isRemoteScreen();
      await restorePendingAttachments(state, true);
      for (const file of selectedFiles) {
        if (common.projectRoot() !== projectRoot) {
          failures.push(texts.attachments.projectChanged);
          break;
        }
        if (entry.items.length >= 10) {
          failures.push(texts.attachments.tooMany);
          break;
        }
        let payload;
        try {
          payload = await prepareAttachment(file, imagesOnly);
        } catch (err) {
          failures.push(formatFileError(file, err));
          continue;
        }
        if (common.projectRoot() !== projectRoot) {
          failures.push(texts.attachments.projectChanged);
          break;
        }
        try {
          const uploaded = await uploadAttachment(entry, roomId, payload);
          entry.items.push(uploaded);
          renderPendingAttachments();
        } catch (err) {
          failures.push(formatFileError(file, err));
          if (err && err.lost) break;
        }
      }
      if (failures.length) common.showInputError(failures.join("\n"));
    } catch (err) {
      common.showInputError(err);
    } finally {
      uploadNotice.hidden = true;
      setBusy(-1);
    }
  }

  async function removePendingAttachment(id) {
    if (isAttachmentLocked()) return;
    const entry = draft(common.roomKey());
    const roomId = common.getCurrentState().active_room_id;
    setBusy(1);
    try {
      await common.invokeBridge("remove_attachment", id);
      entry.items = entry.items.filter(a => a.id !== id);
      renderPendingAttachments();
    } catch (err) {
      common.showInputError(err);
      await reloadPendingAttachments(entry, roomId, id);
    }
    finally { setBusy(-1); }
  }

  function clearSentAttachments(key, ids) {
    const entry = draft(key);
    entry.items = entry.items.filter(a => !ids.includes(a.id));
    renderPendingAttachments();
  }

  function setupAttachmentHandlers() {
    const input = document.getElementById("attachment-input");
    function isFileDrag(event) {
      const data = event.dataTransfer;
      return data && (Array.from(data.types || []).includes("Files") ||
        Array.from(data.items || []).some(item => item.kind === "file") || (data.files || []).length > 0);
    }
    function clearDrag() { common.setCenterPanelClass("attachment-dragover", false); }
    function showDrag(event) {
      if (!isFileDrag(event)) return;
      event.preventDefault();
      const inside = common.centerPanelContains(event.target);
      const available = inside && common.getCurrentState() && common.getCurrentState().active_room_id &&
        !isAttachmentLocked();
      common.setCenterPanelClass("attachment-dragover", Boolean(available));
      event.dataTransfer.dropEffect = available ? "copy" : "none";
    }
    attachButton.addEventListener("click", function () {
      if (!isAttachmentLocked()) input.click();
    });
    input.addEventListener("change", function () { addAttachmentFiles(input.files || []); input.value = ""; });
    document.addEventListener("dragenter", showDrag, true);
    document.addEventListener("dragover", showDrag, true);
    document.addEventListener("dragleave", function (event) {
      if (!common.centerPanelContains(event.relatedTarget)) clearDrag();
    }, true);
    document.addEventListener("dragend", clearDrag, true);
    document.addEventListener("drop", function (event) {
      clearDrag();
      if (!isFileDrag(event)) return;
      event.preventDefault();
      event.stopPropagation();
      if (common.centerPanelContains(event.target)) addAttachmentFiles((event.dataTransfer && event.dataTransfer.files) || []);
    }, true);
    textarea.addEventListener("paste", function (event) {
      const data = event.clipboardData;
      if (data && data.getData && data.getData("text/plain").trim()) return;
      const images = Array.from((data && data.files) || []).filter(f => f.type.startsWith("image/"));
      if (images.length) { event.preventDefault(); addAttachmentFiles(images, true); }
    });
  }

  chat.pendingAttachments = pendingAttachments;
  chat.restorePendingAttachments = restorePendingAttachments;
  chat.renderAttachmentItems = renderAttachmentItems;
  chat.attachmentTransferStatuses = transferStatuses;
  chat.clearSentAttachments = clearSentAttachments;
  chat.reloadRejectedAttachments = reloadRejectedAttachments;
  chat.setupAttachmentHandlers = setupAttachmentHandlers;
  chat._isAttachmentBusy = function () { return busy; };
})();
