(function () {
  "use strict";

  const { common, texts } = window.ADesk;
  const TEXTS = texts.cardParts;
  const sectionChoices = new Map();
  const sectionVersions = new Map();
  let sectionQueue = Promise.resolve();

  function sectionOpen(key, fallback = false) {
    if (sectionChoices.has(key)) return sectionChoices.get(key);
    const saved = ((common.getCurrentState() || {}).settings || {}).report_sections_open || {};
    return Object.hasOwn(saved, key) ? saved[key] : fallback;
  }

  function saveSection(key, opened, node) {
    sectionChoices.set(key, opened);
    const version = (sectionVersions.get(key) || 0) + 1;
    sectionVersions.set(key, version);
    node.setAttribute("data-save-state", "pending");
    sectionQueue = sectionQueue.catch(() => {}).then(async function () {
      try {
        await common.invokeBridge("save_report_section", key, opened);
        if (sectionVersions.get(key) !== version) return;
        node.setAttribute("data-save-state", "saved");
        node.removeAttribute("data-tooltip");
        if (node._saveError) { node._saveError.remove(); node._saveError = null; }
      } catch (error) {
        if (sectionVersions.get(key) !== version) return;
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
      }
    });
    return sectionQueue;
  }

  function appendContent(parent, content) {
    if (content == null) return;
    if (typeof content === "object") parent.appendChild(content);
    else parent.textContent = String(content);
  }

  function createCardSection(key, title, body, options) {
    options = options || {};
    const section = document.createElement("details");
    section.className = ["card-section", options.tone === "warning" ? "is-warning" : "", options.className || ""]
      .filter(Boolean).join(" ");
    const summary = document.createElement("summary");
    appendContent(summary, title);
    section.appendChild(summary);
    [].concat(body == null ? [] : body).forEach(node => { if (node) section.appendChild(node); });
    summary.addEventListener("keydown", function (event) {
      if (event.key === " " || event.key === "Enter") { event.preventDefault(); section.open = !section.open; }
    });
    if (!key) { section.open = false; return section; }
    let applied = sectionOpen(key);
    section.open = applied;
    section.setAttribute("data-report-section", key);
    section.addEventListener("toggle", function () {
      if (section.open === applied) return;
      applied = section.open;
      saveSection(key, applied, section);
    });
    return section;
  }

  function createCardList(items) {
    const list = document.createElement("ul");
    list.className = "card-list";
    for (const item of items || []) {
      const row = document.createElement("li");
      appendContent(row, item);
      list.appendChild(row);
    }
    return list;
  }

  function createNoticeBox(tone, title, items) {
    const box = document.createElement("div");
    box.className = "message-box message-box-" + tone;
    if (title) {
      const head = document.createElement("div");
      head.className = "message-box-title";
      head.textContent = title;
      box.appendChild(head);
    }
    if (Array.isArray(items)) box.appendChild(createCardList(items));
    else if (items != null && items !== "") {
      const line = document.createElement("div");
      line.textContent = String(items);
      box.appendChild(line);
    }
    return box;
  }

  function createPersonAvatar(name) {
    let hash = 0;
    for (const char of name) hash = (Math.imul(hash, 31) + char.codePointAt(0)) >>> 0;
    const avatar = document.createElement("span");
    avatar.className = "person-avatar";
    avatar.style.backgroundColor = "var(--person-" + (hash % 6 + 1) + ")";
    avatar.textContent = Array.from(name.trim())[0];
    avatar.setAttribute("aria-hidden", "true");
    return avatar;
  }

  function hubLive(state, roomId) {
    return (((state || {}).hub || {}).rooms || {})[roomId] || {};
  }

  function hubDisplayName(state, roomId, person) {
    const st = state || {};
    const { name, pc_id: pcId } = person;
    const live = hubLive(st, roomId);
    const people = (live.participants || []).concat((st.messages || [])
      .filter(m => m.room_id === roomId && m.remote).map(m => m.remote));
    const duplicated = (name === common.workerName(st) && pcId !== (st.settings || {}).pc_id)
      || people.some(other => other.name === name && other.pc_id !== pcId);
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
