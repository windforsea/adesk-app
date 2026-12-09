(function () {
  "use strict";

  const { texts, chat, rooms } = window.ADesk;
  const TEXTS = texts.feed;
  const START_CARDS = ["openProject", "askComputer", "connectAi"];
  let startActions = {};

  chat.configureStartActions = function (actions) { startActions = actions || {}; };

  function createStartCards() {
    const box = document.createElement("div");
    box.className = "chat-start";
    const title = document.createElement("div");
    title.className = "chat-start-title";
    title.textContent = TEXTS.startTitle;
    box.appendChild(title);
    const list = document.createElement("div");
    list.className = "chat-start-cards";
    START_CARDS.forEach(function (name) {
      const card = document.createElement("button");
      card.type = "button";
      card.className = "chat-start-card";
      card.setAttribute("data-start-action", name);
      const label = document.createElement("span");
      label.className = "chat-start-card-label";
      label.textContent = TEXTS.startCards[name].label;
      const hint = document.createElement("span");
      hint.className = "chat-start-card-hint";
      hint.textContent = TEXTS.startCards[name].hint;
      card.appendChild(label);
      card.appendChild(hint);
      card.addEventListener("click", function () {
        if (typeof startActions[name] === "function") startActions[name]();
      });
      list.appendChild(card);
    });
    box.appendChild(list);
    const tip = document.createElement("p");
    tip.className = "chat-start-tip";
    tip.textContent = TEXTS.startSettingsTip;
    box.appendChild(tip);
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
    const box = document.createElement("div");
    box.className = "chat-starter-prompts";
    TEXTS.starterPrompts.forEach(function (text) {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "chat-starter-prompt";
      button.textContent = text;
      button.addEventListener("click", function () { fillComposer(text); });
      box.appendChild(button);
    });
    return box;
  }

  function guideItem(text) {
    const item = document.createElement("li");
    item.textContent = text;
    return item;
  }

  function createEmptyGuide(state, room) {
    const guide = TEXTS.emptyGuide;
    const box = document.createElement("div");
    box.className = "text-empty chat-empty-guide";
    const title = document.createElement("p");
    title.className = "chat-empty-guide-title";
    title.textContent = guide.title;
    box.appendChild(title);
    const list = document.createElement("ol");
    if (!room || !room.hub) {
      list.appendChild(guideItem(guide.openCards));
      list.appendChild(guideItem(guide.pickAi));
    }
    const allNames = (state && state.ai_mention_names) || {};
    const groups = chat.usableAgents(state).map(function (agent) {
      return guide.mentionExamples[agent.name] || (allNames[agent.name] || []).slice(0, 1);
    }).filter(function (names) { return names.length; });
    if (groups.length) {
      const item = guideItem(guide.mentions);
      groups.forEach(function (names, index) {
        item.appendChild(document.createTextNode(index ? " · " : " "));
        names.forEach(function (name, nameIndex) {
          const chip = document.createElement("span");
          chip.className = "chat-empty-mention";
          chip.textContent = "@" + name;
          if (nameIndex) item.appendChild(document.createTextNode(" "));
          item.appendChild(chip);
        });
      });
      list.appendChild(item);
      list.appendChild(guideItem(guide.mentionMany));
    }
    box.appendChild(list);
    return box;
  }

  chat._showsStartCards = function () { return rooms.hasVisibleProjects() === false; };
  chat._createEmptyGuide = createEmptyGuide;
  chat._createStartCards = createStartCards;
  chat._createStarterPrompts = createStarterPrompts;
})();
