(function () {
  "use strict";

  const { common, usage, chat, web, settings, plan, rooms } = window.ADesk;

  document.addEventListener("keydown", function (event) {
    if (event.key === "Escape" && event.target && typeof event.target.closest === "function"
        && event.target.closest("select")) event.stopPropagation();
  }, true);

  function setupEventListeners() {
    window.addEventListener("resize", function () {
      common.adjustPanelsForViewport();
      web.updateWebWorkspaceLayout();
      usage.updateUsageOverlayLayout();
      if (plan.planWorkspace && typeof plan.planWorkspace.updateLayout === "function") {
        plan.planWorkspace.updateLayout();
      }
    });

    web.setupWebDragHandlers();
    if (plan.setupPlanDragHandlers) plan.setupPlanDragHandlers();
    chat.setupChatContextMenu();
    usage.setupAiUsageHandlers();
    chat.setupAttachmentHandlers();
    chat.setupComposerHandlers(usage.toggleUsageSlide);

    common.setupPanelToggle(function () {
      web.updateWebWorkspaceLayout();
      setTimeout(web.updateWebWorkspaceLayout, 250);
    });

    plan.initBlackboardResize();

    common.onPanelTransitionEnd(function () {
      web.updateWebWorkspaceLayout();
      usage.updateUsageOverlayLayout();
    });

    rooms.setupRoomHandlers();
    chat.setupSendHandlers();
    chat.setupDiscussionHandlers();

    settings.setupSettingsHandlers();
    settings.setupSoundHandlers(usage.closeOpenUsageSlide);
    const clickButton = id => function () { document.getElementById(id).click(); };
    chat.configureStartActions({
      openProject: clickButton("btn-new-chat-toggle"),
      askComputer: clickButton("btn-computer-toggle"),
      connectAi: function () {
        clickButton("btn-open-settings")();
        clickButton("settings-tab-cli")();
      }
    });
    rooms.configureProjectsShown(function () {
      const state = common.getCurrentState();
      if (state) chat.renderChatArea(state);
    });

    document.addEventListener("click", function () {
      rooms.closeAllRoomMenus();
    });

    function focusComposer() {
      const textarea = document.getElementById("chat-textarea");
      if (textarea && typeof textarea.focus === "function") textarea.focus();
    }

    function isModalVisible(id) {
      const el = document.getElementById(id);
      return Boolean(el && (el.style.display === "flex" || el.style.display === "block"));
    }

    function findOpenDialog() {
      return Array.from(document.querySelectorAll("dialog")).find(function (dialog) {
        return dialog.open;
      });
    }

    function isShortcutBlockedTarget(target) {
      const el = (target && target.tagName && target.tagName !== "BODY") ? target : document.activeElement;
      if (!el || !el.tagName) return false;
      const tag = el.tagName.toUpperCase();
      if (tag === "SELECT") return true;
      if (el.id === "chat-textarea") return false;
      return tag === "INPUT" || tag === "TEXTAREA" || Boolean(el.isContentEditable);
    }

    function isModalBlocked() {
      return common.isBackendWaiting()
        || Boolean(findOpenDialog())
        || isModalVisible("modal-discussion")
        || settings.isSettingsOpen();
    }

    function isShortcutBlocked(event) {
      return isModalBlocked() || isShortcutBlockedTarget(event.target);
    }

    rooms.roomKeyboard.setup();
    let suppressAltMenu = false;

    window.addEventListener("blur", function () {
      suppressAltMenu = false;
    });

    document.addEventListener("keydown", function (e) {
      const action = common.shortcuts.matchAction(e);
      if (action) {
        if (action === "findMessages") {
          if (isModalBlocked()) {
            rooms.roomKeyboard.cancel();
            return;
          }
          e.preventDefault();
          if (chat.chatFind) chat.chatFind.open();
          return;
        }
        if (isShortcutBlocked(e)) {
          rooms.roomKeyboard.cancel();
          return;
        }
        e.preventDefault();
        suppressAltMenu = true;
        if (action === "roomPrev") rooms.roomKeyboard.move(-1);
        else if (action === "roomNext") rooms.roomKeyboard.move(1);
        else if (action === "cardPrev") usage.selectAdjacentCard(-1);
        else if (action === "cardNext") usage.selectAdjacentCard(1);
        else if (action === "effortUp") usage.changeSelectedEffort(1);
        else if (action === "effortDown") usage.changeSelectedEffort(-1);
        else if (action === "jumpBottom") {
          if (chat.chatJump) chat.chatJump.jumpToBottom();
          focusComposer();
        }
        return;
      }
      if (e.key === "Escape") {
        rooms.closeAllRoomMenus();
        if (findOpenDialog()) return;
        if (chat.closeDiscussionModal()) return;
        if (settings.isSettingsOpen()) {
          settings.closeSettingsModal();
          return;
        }
        const editing = e.target && (["INPUT", "TEXTAREA", "SELECT"].includes(e.target.tagName) || e.target.isContentEditable);
        if (usage.closeOpenUsageSlide()) return;
        if (chat.chatFind && chat.chatFind.close({ focusComposer: true })) return;
        if (!editing && plan.planWorkspace && plan.planWorkspace.isOpen()) {
          plan.planWorkspace.close();
          return;
        }
        if (rooms.closeNewChatIfOpen()) return;
        if (common.isNarrowScreen()) {
          common.setPanelCollapsed("left", true);
          common.setPanelCollapsed("right", true);
        }
      }
    });

    document.addEventListener("keyup", function (e) {
      if (!common.shortcuts.isRoomModifierKey(e)) return;
      const committed = rooms.roomKeyboard.commit();
      if (committed) focusComposer();
      if (suppressAltMenu || committed) {
        e.preventDefault();
        suppressAltMenu = false;
      }
    });
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", setupEventListeners);
  } else {
    setupEventListeners();
  }
})();
