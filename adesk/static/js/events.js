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

    document.addEventListener("keydown", function (e) {
      if (e.key === "Escape") {
        rooms.closeAllRoomMenus();
        const openDialog = Array.from(document.querySelectorAll("dialog")).find(function (dialog) {
          return dialog.open;
        });
        if (openDialog) return;
        if (chat.closeDiscussionModal()) return;
        if (settings.isSettingsOpen()) {
          settings.closeSettingsModal();
          return;
        }
        const editing = e.target && (["INPUT", "TEXTAREA", "SELECT"].includes(e.target.tagName) || e.target.isContentEditable);
        if (usage.closeOpenUsageSlide()) return;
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
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", setupEventListeners);
  } else {
    setupEventListeners();
  }
})();
