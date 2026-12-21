(function () {
  "use strict";

  const { common, texts, chat, rooms } = window.ADesk;
  const TEXTS = texts.feed;
  const START_CARDS = ["openProject", "askComputer", "connectAi"];
  let startActions = {};

  chat.configureStartActions = function (actions) { startActions = actions || {}; };

  function createStartCards() {
    const box = common.createNode(null, "div", null, "chat-start");
    common.createNode(box, "div", TEXTS.startTitle, "chat-start-title");
    const list = common.createNode(box, "div", null, "chat-start-cards");
    START_CARDS.forEach(function (name) {
      const card = common.createNode(list, "button", null, "chat-start-card");
      card.type = "button";
      card.setAttribute("data-start-action", name);
      common.createNode(card, "span", TEXTS.startCards[name].label, "chat-start-card-label");
      common.createNode(card, "span", TEXTS.startCards[name].hint, "chat-start-card-hint");
      card.addEventListener("click", function () {
        if (typeof startActions[name] === "function") startActions[name]();
      });
    });
    common.createNode(box, "p", TEXTS.startSettingsTip, "chat-start-tip");
    return box;
  }

  function fillComposer(text) {
    const textarea = document.getElementById("chat-textarea");
    if (!textarea || textarea.disabled) return;
    if (textarea.value.trim() === "") {
      textarea.value = text;
      textarea.dispatchEvent(new window.Event("input"));
    }
    textarea.focus();
  }

  function createStarterPrompts(room, projectRoot) {
    if (!room || room.hub || rooms.isComputerProject(projectRoot)) return null;
    const box = common.createNode(null, "div", null, "chat-starter-prompts");
    TEXTS.starterPrompts.forEach(function (text) {
      const button = common.createNode(box, "button", text, "chat-starter-prompt");
      button.type = "button";
      button.addEventListener("click", function () { fillComposer(text); });
    });
    return box;
  }

  function createEmptyGuide(state, room) {
    const guide = TEXTS.emptyGuide;
    const box = common.createNode(null, "div", null, "text-empty chat-empty-guide");
    common.createNode(box, "p", guide.title, "chat-empty-guide-title");
    const list = common.createNode(box, "ol");
    if (!room || !room.hub) {
      common.createNode(list, "li", guide.openCards);
      common.createNode(list, "li", guide.pickAi);
    }
    const allNames = (state && state.ai_mention_names) || {};
    const groups = chat.usableAgents(state).map(function (agent) {
      return guide.mentionExamples[agent.name] || (allNames[agent.name] || []).slice(0, 1);
    }).filter(function (names) { return names.length; });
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
    return box;
  }

  chat._showsStartCards = function () { return rooms.hasVisibleProjects() === false; };
  chat._createEmptyGuide = createEmptyGuide;
  chat._createStartCards = createStartCards;
  chat._createStarterPrompts = createStarterPrompts;
})();
