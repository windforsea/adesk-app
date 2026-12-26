(function () {
  "use strict";

  const { common, texts } = window.ADesk;
  const TEXTS = texts.cardParts;
  const savedSections = new Map();
  const pendingSections = new Map();
  let sendingSection = null;
  let sectionQueue = Promise.resolve();
  const hubMessageNames = new WeakMap();

  function sectionOpen(key, fallback = false) {
    if (pendingSections.has(key)) return pendingSections.get(key).opened;
    if (sendingSection?.key === key) return sendingSection.opened;
    if (savedSections.has(key)) return savedSections.get(key);
    const saved = ((common.getCurrentState() || {}).settings || {}).report_sections_open || {};
    return Object.hasOwn(saved, key) ? saved[key] : fallback;
  }

  function saveSection(key, opened, node, restore, fallback = false) {
    node.setAttribute("data-save-state", "pending");
    let request = pendingSections.get(key);
    if (!request) {
      sectionQueue = sectionQueue.catch(() => {}).then(() => sendSection(key));
      request = { key, done: sectionQueue };
      pendingSections.set(key, request);
    }
    Object.assign(request, { opened, node, restore, fallback });
    return request.done;
  }

  async function sendSection(key) {
    sendingSection = pendingSections.get(key);
    pendingSections.delete(key);
    const { opened, node, restore, fallback } = sendingSection;
    try {
      await common.invokeBridge("save_report_section", key, opened);
      savedSections.set(key, opened);
    } catch (error) {
      sendingSection = null;
      if (pendingSections.has(key)) return;
      restore?.(sectionOpen(key, fallback));
      node.setAttribute("data-save-state", "error");
      const message = TEXTS.sectionSaveFailed + (error.message || error);
      node.setAttribute("data-tooltip", message);
      let notice = node._saveError;
      if (!notice) {
        notice = document.createElement("span");
        notice.className = "report-section-save-error";
        (node.parentElement || node).appendChild(notice);
        node._saveError = notice;
      }
      notice.textContent = message;
      return;
    }
    sendingSection = null;
    if (pendingSections.has(key)) return;
    node.setAttribute("data-save-state", "saved");
    node.removeAttribute("data-tooltip");
    if (node._saveError) { node._saveError.remove(); node._saveError = null; }
  }

  function appendContent(parent, content) {
    if (content == null) return;
    if (typeof content === "object") parent.appendChild(content);
    else parent.textContent = String(content);
  }

  function toggleCardSection(section, onToggle) {
    const card = typeof section.closest === "function" ? section.closest(".message-card") : null;
    const canAnimate = card && typeof card.getAnimations === "function" && typeof card.animate === "function"
      && !common.prefersReducedMotion();
    if (!canAnimate) {
      section.open = !section.open;
      onToggle?.();
      return;
    }
    const from = card.getBoundingClientRect().width;
    common.cancelSizeSlide(card, "width");
    const beforeWidth = section.getBoundingClientRect().width;
    const opening = !section.open;
    section.open = opening;
    if (!opening) section.classList.add("is-measuring-width");
    const to = card.getBoundingClientRect().width;
    const afterWidth = opening ? section.getBoundingClientRect().width : beforeWidth;
    if (!opening) section.classList.remove("is-measuring-width");
    if (Math.abs(to - from) >= 1) {
      const contentWidth = opening ? afterWidth : beforeWidth;
      card.classList.add("is-resizing-width");
      section.classList.add("is-resizing-width");
      section.style.setProperty("--section-motion-width", contentWidth + "px");
      common.slideSize(card, "width", from, to, {
        cleanup: () => {
          card.classList.remove("is-resizing-width");
          section.classList.remove("is-resizing-width");
          section.style.removeProperty("--section-motion-width");
        }
      });
    }
    onToggle?.();
  }

  function createCardSection(key, title, body, options) {
    options = options || {};
    const className = ["card-section", options.tone === "warning" ? "is-warning" : "", options.className || ""]
      .filter(Boolean).join(" ");
    const section = common.createNode(null, "details", null, className);
    const summary = common.createNode(null, "summary");
    appendContent(summary, title);
    section.appendChild(summary);
    [].concat(body == null ? [] : body).forEach(node => { if (node) section.appendChild(node); });
    let syncToggle = null;
    if (key) {
      let applied = sectionOpen(key);
      section.open = applied;
      section.setAttribute("data-report-section", key);
      syncToggle = function () {
        if (section.open === applied) return;
        applied = section.open;
        saveSection(key, applied, section, saved => {
          if (section.open !== applied) return;
          applied = saved;
          section.open = saved;
        });
      };
      section.addEventListener("toggle", syncToggle);
    } else {
      section.open = false;
    }
    summary.addEventListener("keydown", function (event) {
      if (event.key === " " || event.key === "Enter") { event.preventDefault(); toggleCardSection(section, syncToggle); }
    });
    summary.addEventListener("click", function (event) {
      if (event.defaultPrevented) return;
      event.preventDefault();
      toggleCardSection(section, syncToggle);
    });
    return section;
  }

  function createCardList(items) {
    const list = common.createNode(null, "ul", null, "card-list");
    for (const item of items || []) {
      const row = common.createNode(null, "li");
      appendContent(row, item);
      list.appendChild(row);
    }
    return list;
  }

  function createNoticeBox(tone, title, items) {
    const box = common.createNode(null, "div", null, "message-box message-box-" + tone);
    if (title) common.createNode(box, "div", title, "message-box-title");
    if (Array.isArray(items)) box.appendChild(createCardList(items));
    else if (items != null && items !== "") common.createNode(box, "div", String(items));
    return box;
  }

  function createPersonAvatar(name) {
    let hash = 0;
    for (const char of name) hash = (Math.imul(hash, 31) + char.codePointAt(0)) >>> 0;
    const avatar = common.createNode(null, "span", null, "person-avatar");
    avatar.style.backgroundColor = "var(--person-" + (hash % 6 + 1) + ")";
    avatar.textContent = Array.from(name.trim())[0];
    avatar.setAttribute("aria-hidden", "true");
    return avatar;
  }

  function hubLive(state, roomId) {
    return (((state || {}).hub || {}).rooms || {})[roomId] || {};
  }

  function duplicateRemoteName(state, roomId, name, pcId) {
    const messages = state.messages || [];
    const version = state.part_versions?.messages;
    if (!Number.isInteger(version)) {
      return messages.some(m => m.room_id === roomId && m.remote && m.remote.name === name && m.remote.pc_id !== pcId);
    }
    let current = hubMessageNames.get(messages);
    if (!current || current.version !== version || current.length !== messages.length) {
      const rooms = new Map();
      for (const msg of messages) {
        if (!msg.remote) continue;
        if (!rooms.has(msg.room_id)) rooms.set(msg.room_id, new Map());
        const people = rooms.get(msg.room_id);
        const other = msg.remote;
        if (!people.has(other.name)) people.set(other.name, new Set());
        people.get(other.name).add(other.pc_id);
      }
      current = { version, length: messages.length, rooms };
      hubMessageNames.set(messages, current);
    }
    const ids = current.rooms.get(roomId)?.get(name);
    return Boolean(ids && (ids.size > 1 || !ids.has(pcId)));
  }

  function hubDisplayName(state, roomId, person) {
    const st = state || {};
    const { name, pc_id: pcId } = person;
    const live = hubLive(st, roomId);
    const duplicated = (name === common.workerName(st) && pcId !== (st.settings || {}).pc_id)
      || (live.participants || []).some(other => other.name === name && other.pc_id !== pcId)
      || duplicateRemoteName(st, roomId, name, pcId);
    return duplicated ? name + " " + pcId.slice(0, 4) : name;
  }

  common.createPersonAvatar = createPersonAvatar;
  common.hubLive = hubLive;
  common.hubDisplayName = hubDisplayName;
  common.createCardSection = createCardSection;
  common.cardSectionOpen = sectionOpen;
  common.saveCardSection = saveSection;
  common.createCardList = createCardList;
  common.createNoticeBox = createNoticeBox;
})();
