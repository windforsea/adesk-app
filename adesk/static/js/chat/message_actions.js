(function () {
  "use strict";

  const { common, texts, chat } = window.ADesk;

  async function copyText(text) {
    const value = String(text == null ? "" : text);
    try {
      if (typeof navigator !== "undefined" && navigator.clipboard && navigator.clipboard.writeText) {
        await navigator.clipboard.writeText(value);
        return true;
      }
    } catch (err) {
    }
    const area = document.createElement("textarea");
    area.value = value;
    area.style.position = "fixed";
    area.style.opacity = "0";
    document.body.appendChild(area);
    area.select();
    let ok = false;
    try {
      ok = typeof document.execCommand === "function" && document.execCommand("copy");
    } catch (err) {
      ok = false;
    }
    area.remove();
    return ok;
  }

  async function copyWithFeedback(text, button) {
    const ok = await copyText(text);
    if (!ok) {
      common.showInputError(texts.copyMenu.failed);
      return;
    }
    if (button) {
      button.textContent = "";
      button.appendChild(common.icon("check"));
      setTimeout(function () {
        button.textContent = "";
        button.appendChild(common.icon("copy"));
      }, 1200);
    }
  }

  function addCodeCopyButtons(container) {
    container.querySelectorAll(".md-pre").forEach(function (pre) {
      const wrap = document.createElement("div");
      wrap.className = "md-pre-wrap";
      pre.parentElement.insertBefore(wrap, pre);
      pre.remove();
      wrap.appendChild(pre);
      const button = document.createElement("button");
      button.type = "button";
      button.className = "btn btn-icon btn-xs btn-copy-code";
      button.setAttribute("aria-label", texts.messageActions.copyCode);
      button.appendChild(common.icon("copy"));
      button.addEventListener("click", function (e) {
        if (e && typeof e.stopPropagation === "function") e.stopPropagation();
        copyWithFeedback(pre.textContent, button);
      });
      wrap.appendChild(button);
    });
  }

  function closeChatContextMenu() {
    const old = document.getElementById("chat-context-menu");
    if (old) old.remove();
  }

  function setupChatContextMenu() {
    const feed = document.getElementById("chat-messages");
    feed.addEventListener("contextmenu", function (e) {
      const selected = typeof window.getSelection === "function" ? String(window.getSelection() || "") : "";
      const card = e.target && typeof e.target.closest === "function" ? e.target.closest(".message-card") : null;
      if (!selected && !card) return;
      e.preventDefault();
      closeChatContextMenu();
      const menu = document.createElement("div");
      menu.id = "chat-context-menu";
      menu.className = "chat-context-menu";
      menu.setAttribute("role", "menu");
      menu.style.left = (e.clientX || 0) + "px";
      menu.style.top = (e.clientY || 0) + "px";
      const addItem = function (label, text) {
        const item = document.createElement("button");
        item.type = "button";
        item.className = "dropdown-item";
        item.setAttribute("role", "menuitem");
        item.textContent = label;
        item.addEventListener("click", function (ev) {
          if (ev && typeof ev.stopPropagation === "function") ev.stopPropagation();
          closeChatContextMenu();
          copyWithFeedback(text, null);
        });
        menu.appendChild(item);
      };
      if (selected) addItem(texts.copyMenu.selection, selected);
      if (card && typeof card._messageText === "string") addItem(texts.copyMenu.message, card._messageText);
      const selectBox = card && typeof card.querySelector === "function" ? card.querySelector(".message-select") : null;
      if (selectBox && !selectBox.disabled) {
        const item = document.createElement("button");
        item.type = "button";
        item.className = "dropdown-item";
        item.setAttribute("role", "menuitem");
        item.textContent = selectBox.checked ? texts.copyMenu.quoteRemove : texts.copyMenu.quoteAdd;
        item.addEventListener("click", function (ev) {
          if (ev && typeof ev.stopPropagation === "function") ev.stopPropagation();
          closeChatContextMenu();
          selectBox.checked = !selectBox.checked;
          selectBox.dispatchEvent(new window.Event("change"));
        });
        menu.appendChild(item);
      }
      document.body.appendChild(menu);
    });
    document.addEventListener("click", closeChatContextMenu);
    document.addEventListener("keydown", function (e) {
      if (e && e.key === "Escape") closeChatContextMenu();
    });
    feed.addEventListener("scroll", closeChatContextMenu);
  }


  chat.copyWithFeedback = copyWithFeedback;
  chat.addCodeCopyButtons = addCodeCopyButtons;
  chat.setupChatContextMenu = setupChatContextMenu;
})();
