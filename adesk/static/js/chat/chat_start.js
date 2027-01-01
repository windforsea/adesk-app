(function () {
  "use strict";

  const { common, texts, chat, rooms } = window.ADesk;
  const TEXTS = texts.feed;
  const guide = TEXTS.emptyGuide;
  const start = TEXTS.start;
  const cards = TEXTS.taskCards;
  let startActions = {};

  chat.configureStartActions = function (actions) { startActions = actions || {}; };

  function button(parent, label, action) {
    const node = common.createNode(parent, "button", label, "chat-start-button");
    node.type = "button";
    if (action) {
      node.setAttribute("data-start-action", action);
      node.addEventListener("click", () => startActions[action]?.());
    }
    return node;
  }

  function step(box, title, active) {
    const panel = common.createNode(box, "section", null, "chat-step" + (active ? " chat-step-active" : ""));
    common.createNode(panel, "h3", title, "chat-start-title");
    return panel;
  }

  function connectStep(box, state, usable) {
    const panel = step(box, start.aiTitle, !usable.length);
    common.createNode(panel, "p", start.aiHint);
    const agents = state.settings?.agents || [];
    if (!agents.length) button(panel, start.connect, "connectAi");
    agents.forEach(agent => {
      const service = start.services[agent.name] || agent.name;
      const row = button(panel, null, "connectAi");
      common.createNode(row, "span", service === agent.name ? service : service + " (" + agent.name + ")");
      const status = agent.checking ? start.checking : usable.includes(agent) ? start.connected
        : !agent.installed ? start.install : agent.capability_note || start.login;
      common.createNode(row, "span", status, "chat-ai-status");
    });
    common.createNode(panel, "p", start.instructions);
  }

  function createStartCards(state) {
    const box = common.createNode(null, "div", null, "chat-guide chat-start");
    common.createNode(box, "h2", start.title, "chat-start-title");
    const usable = chat.usableAgents(state);
    connectStep(box, state, usable);
    const panel = step(box, start.folderTitle, usable.length > 0);
    common.createNode(panel, "p", start.folderHint);
    button(panel, start.open, "openProject");
    button(panel, start.tryComputer, "askComputer");
    common.createNode(panel, "p", start.computerHint);
    return box;
  }

  function fillComposer(text, prompts) {
    const textarea = document.getElementById("chat-textarea");
    if (!textarea || textarea.disabled) return;
    textarea.focus();
    if (textarea.value.trim() && !prompts.includes(textarea.value)) return;
    textarea.value = text;
    textarea.dispatchEvent(new window.Event("input"));
    const slot = text.search(/:$/m);
    textarea.selectionStart = textarea.selectionEnd = slot < 0 ? text.length : slot + 1;
  }

  function mentionNames(state, agent) {
    return guide.mentionExamples[agent.name] || (state.ai_mention_names?.[agent.name] || []).slice(0, 1);
  }

  function shortcutText() {
    if (common.isRemotePhone && common.isRemotePhone()) return "";
    const keys = common.shortcuts && common.shortcuts.keyLabels ? common.shortcuts.keyLabels() : null;
    return keys ? guide.shortcuts(keys) : "";
  }

  function showHub(box, state, usable) {
    common.createNode(box, "p", guide.title, "chat-start-title");
    const list = common.createNode(box, "ol");
    const groups = usable.map(agent => mentionNames(state, agent)).filter(names => names.length);
    if (groups.length) {
      const item = common.createNode(list, "li", guide.mentions);
      groups.forEach(function (names, index) {
        item.appendChild(document.createTextNode(index ? " · " : " "));
        names.forEach(function (name, nameIndex) {
          if (nameIndex) item.appendChild(document.createTextNode(" "));
          common.createNode(item, "span", "@" + name, "chat-empty-mention");
        });
      });
      common.createNode(list, "li", guide.mentionMany);
    }
    const shortcuts = shortcutText();
    if (shortcuts) common.createNode(box, "p", shortcuts);
  }

  function projectCards(state, room, projectRoot, usable) {
    const other = (state.rooms || []).some(item => item.id !== room.id && !item.hub && !item.deleted_at &&
      (!item.project_root || item.project_root === projectRoot));
    const names = usable.slice(0, 2).map(agent => "@" + mentionNames(state, agent)[0]).join(" ");
    const first = usable.length > 1 ? { ...cards.compare, prompt: names + "\n" + cards.compare.prompt } : cards.more;
    return [first, cards.plan, cards.create, other ? cards.resume : cards.review];
  }

  function createEmptyGuide(state, room, projectRoot) {
    const box = common.createNode(null, "div", null, "text-empty chat-guide chat-empty-guide");
    const usable = chat.usableAgents(state);
    if (room?.hub) showHub(box, state, usable);
    else if (!usable.length) connectStep(box, state, usable);
    else {
      const computer = rooms.isComputerProject(projectRoot);
      common.createNode(box, "h2", computer ? guide.computer : guide.project, "chat-start-title");
      const tasks = computer ? [cards.large, cards.find, cards.diagnose] : projectCards(state, room, projectRoot, usable);
      const list = common.createNode(box, "div", null, "chat-task-list");
      const prompts = tasks.map(task => task.prompt);
      tasks.forEach(task => {
        const card = button(list, null, task.prompt ? null : "connectAi");
        common.createNode(card, "strong", task.label);
        common.createNode(card, "span", task.hint);
        if (task.prompt) card.addEventListener("click", () => fillComposer(task.prompt, prompts));
      });
      common.createNode(box, "p", guide.hint);
      const shortcuts = shortcutText();
      if (shortcuts) common.createNode(box, "p", shortcuts);
    }
    return box;
  }

  chat._showsStartCards = function () { return rooms.hasVisibleProjects() === false; };
  chat._createEmptyGuide = createEmptyGuide;
  chat._createStartCards = createStartCards;
})();
