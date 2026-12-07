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

  chat._showsStartCards = function () { return rooms.hasVisibleProjects() === false; };
  chat._createStartCards = createStartCards;
  chat._createStarterPrompts = createStarterPrompts;
})();
