(function () {
  "use strict";

  const { common, web, git, update, usage, pet, chat, plan, rooms, settings, cli, hub, sound, donate, remote } = window.ADesk;

  let resyncing = false;
  let resyncPending = false;

  function renderUsageCards() {
    usage.renderAiUsageCards(usage.getUsageSnapshot());
  }
  git.configurePush(plan.updateBlackboardSignal);
  git.configureWorktrees({
    refreshChats: () => rooms.refreshProjectChats(),
    selectRoom: (root, roomId) => rooms.handleSelectProjectChat(root, roomId),
    projectChats: () => rooms.projectChats() || []
  });
  rooms.configureWorktrees({ open: root => git.openWorktreeDialog({ root }), changed: () => git.renderWorktreePanel() });
  chat.configureWorktreeRequest(git.createWorktreeRequest);
  rooms.configureGitRefresh(fetch => git.refreshGitPush(fetch));
  rooms.configureChat({
    saveCurrentDraft: () => chat.saveCurrentDraft(),
    waitRecipientSaves: () => chat.waitRecipientSaves(),
    quoteSelectionCounts: state => chat.quoteSelectionCounts(state)
  });
  const planDraftBridge = {
    readDraftText: () => chat.readDraftText(),
    replaceDraftText: text => chat.replaceDraftText(text),
    focusComposer: () => chat.focusComposer(),
    saveCurrentDraft: () => chat.saveCurrentDraft()
  };
  plan.configureRetryDraft(planDraftBridge);
  plan.configurePlanReference(source => chat.linkPlanReference(source));
  donate.configureReminder(sound.coffee);
  pet.configurePet(chat.petActivity, chat.petCrew, sound.stopActivities, sound.activity);
  chat.configurePetRender(pet.updatePet);
  chat.configureRecipientUsage(usage.getUsageSnapshot, renderUsageCards);
  plan.configureProposalUsage(usage.getUsageSnapshot);
  plan.configureStepUsage(usage.isInitialUsageComplete);
  usage.configureUsage({
    usableAgents: chat.usableAgents,
    selectedRecipient: chat.selectedRecipient,
    recipientSelectionAllowed: chat.recipientSelectionAllowed,
    selectRecipientTarget: (...args) => chat.selectRecipientTarget(...args),
    saveAgentProfile: chat.saveAgentProfile,
    renderRecipient: () => chat.renderRecipient()
  }, () => chat.refreshContextMeter(), (...args) => web.updateWebWorkspaceLayout(...args));

  common.configureConnection({
    onState: function (state) {
      common.renderUI(rooms.roomViewCache.isStale(state) ? rooms.roomViewCache.confirmed() : state);
      usage.fetchAndRenderAiUsage(true, {
        ...(common.isRemoteScreen() ? { rediscover: false } : {}),
        async onInitialSnapshot() {
          if (!plan.hasWaitingSteps(common.getCurrentState())) return;
          const updated = await common.invokeBridge("get_state");
          if (updated) rooms.applyState(updated);
        },
        onInitialComplete() {
          const current = common.getCurrentState();
          if (plan.hasWaitingSteps(current)) chat.renderChatArea(current);
        }
      });
      usage.startUsageAutoRefresh();
    },
    onConnected: function () {
      rooms.refreshConnectedProjectChats();
      settings.refreshInitialCliSetup();
      common.inputDelay?.start();
    }
  });
  common.configureMarkdownLinks(function (...args) {
    web.artifactPreview.open(...args);
  });
  web.remoteViewer?.configure(chat.loadedAnswers);
  remote.configureDrafts?.({ exportDrafts: chat.exportDrafts, importDrafts: chat.importDrafts });
  common.configureAppearance(function () {
    if (web.syncWebWorkspaceSurface) web.syncWebWorkspaceSurface();
  });

  common.configureTooltips(function () {
    chat.hideContextTooltip();
    usage.hideUsageTooltip();
  });

  const CONVERSATION_PARTS = new Set(["messages", "live_progress", "requests", "runs", "request_views", "feed_window",
    "cli_runs", "managed_programs", "managed_program_requests", "room_summaries", "publish_seq", "part_versions", "message_room_revision"]);
  let renderedScope = null;

  function conversationOnly(state, options) {
    const changed = options && options.changed;
    const scope = common.projectRoot(state) + "\n" + state.active_room_id;
    const previous = renderedScope;
    if (!(options && options.temporary)) renderedScope = scope;
    if (!Array.isArray(changed) || options.temporary || previous !== scope) return false;
    return changed.every(key => CONVERSATION_PARTS.has(key));
  }

  function renderApp(state, options) {
    if (rooms.roomViewCache.isStale(state)) return false;
    const partial = conversationOnly(state, options);
    if (!partial) common.syncAppearance(state.settings, settings.getPreviewAppearance());
    if (!(options && options.temporary)) {
      rooms.roomViewCache.remember(state);
      rooms.scheduleRoomPreload();
    }
    common.setCurrentState(state);
    web.remoteViewer?.observe();

    if (state.settings) {
      if (!partial) {
        settings.syncTextScale(state.settings);
        settings.syncSound(state.settings);
      }
      git.refreshGitPushFor(state, options);
      rooms.refreshProjectTreeFor(state);
      if (!partial) settings.syncWebSettings(state.settings);
    }

    chat.switchRenderedDraft(state);

    rooms.renderRoomList(state);
    if (!partial) hub.renderState(state.hub);

    chat.renderChatArea(state);

    chat.renderInputToolbar(state);
    chat.restorePendingAttachments(state, false, { contextAlreadyRendered: true }).catch(function () {});

    plan.renderBlackboard(state);
    hub.renderPanel(state);
    git.renderHubMerge();

    if (typeof plan.renderPlanWorkspace === "function") {
      plan.renderPlanWorkspace(state);
    }
    if (plan.planButtonSignal) plan.planButtonSignal.observe(state);

    common.adjustPanelsForViewport();
    if (!partial) {
      usage.updateUsageOverlayLayout();
      renderUsageCards();
      common.syncOlderState(state.older_state);
    }
    settings.refreshInitialCliSetupWhenReady();
    common.syncStorageAndStartup(state);
  }
  common.configureRender(renderApp);

  async function resyncState() {
    resyncPending = true;
    if (resyncing) return;
    resyncing = true;
    while (resyncPending) {
      resyncPending = false;
      try {
        const state = await common.invokeBridge("get_state");
        if (state) rooms.applyState(state);
      } catch (err) {
        console.error("상태 다시 받기 오류", err);
      }
    }
    resyncing = false;
  }


  window.localApp = {
    chatDrafts: chat.chatDrafts,
    webWorkspace: web.workspaceApi,
    aiUsage: {
      closeSlide: usage.closeAiUsageSlide,
      fetchAndRender: usage.fetchAndRenderAiUsage,
      renderRings: usage.renderAiUsageRings,
      renderPopover: usage.renderAiUsagePopover,
      getSnapshot: usage.getUsageSnapshot
    },
    renderMarkdown: common.renderMarkdownInto,
    onEvents: function (events) {
      let progress = [];
      const flushProgress = function () {
        if (!progress.length) return;
        const batch = progress;
        progress = [];
        const finishEvent = common.inputDelay?.trackEvent(batch[0]);
        try {
          chat.appendProgressTexts(batch);
        } catch (err) {
          console.error("진행 줄 묶음 처리 오류", err);
        }
        finishEvent?.();
      };
      (Array.isArray(events) ? events : []).forEach(function (event) {
        if (event && event.type === "PROGRESS_TEXT") {
          progress.push(event);
          return;
        }
        flushProgress();
        const finishEvent = common.inputDelay?.trackEvent(event);
        try {
          window.localApp.onEvent(event);
        } catch (err) {
          console.error("이벤트 처리 오류", err);
        }
        finishEvent?.();
      });
      flushProgress();
    },
    onEvent: function (event) {
      if (!event) return;
      if (event.type === "TASK_SOUNDS") {
        sound.notifyTasks(event.items);
      } else if (event.type === "AI_USAGE_UPDATED") {
        usage.applyUsageUpdate(event);
      } else if (event.type === "PROGRESS_TEXT") {
        chat.appendProgressText(event);
      } else if (event.type === "CLI_RUNS") {
        cli.applyCliRuns(event.cli_runs);
        const state = common.getCurrentState();
        if (state) {
          chat.renderChatStatusBar(state, common.activeRoom());
          pet.updatePet(state);
        }
      } else if (event.type === "MANAGED_PROGRAMS") {
        const state = common.getCurrentState();
        if (state) {
          state.managed_programs = Array.isArray(event.managed_programs) ? event.managed_programs : [];
          state.managed_program_requests = Array.isArray(event.managed_program_requests) ? event.managed_program_requests : [];
          chat.renderChatStatusBar(state, common.activeRoom());
        }
      } else if (event.type === "STATE_CHANGED") {
        if (event.parts) {
          const merged = rooms.roomViewCache.mergeParts(event);
          if (merged && merged.stale) return;
          if (merged) rooms.applyState(merged.state, { changed: merged.changed });
          else resyncState();
        } else if (event.state) {
          rooms.applyState(event.state);
        } else if (typeof rooms.refreshProjectChats === "function") {
          rooms.refreshProjectChats();
        }
      } else if (event.type === "PROJECT_CHATS_CHANGED") {
        if (typeof rooms.refreshProjectChats === "function") {
          const root = typeof event.project_root === "string" && event.project_root.trim() ? event.project_root : null;
          rooms.refreshProjectChats(root ? [root] : null);
        }
      } else if (event.type === "GIT_STATUS_CHANGED") {
        git.refreshGitPush(false, true);
      } else if (event.type === "TOOL_ACTIVITY") {
        chat.updateToolActivity(event);
      } else if (event.type === "WEB_OPEN_REQUEST") {
        if (web.artifactPreview) web.artifactPreview.open(event.url);
      } else if (event.type === "WEB_WORKSPACE_STATE") {
        web.renderWebWorkspaceState(event);
      } else if (event.type === "WEB_NOTICE_OPEN") {
        web.openWebService(event.service);
      } else if (event.type === "DECISION_NOTICE_OPEN") {
        if (event.room_id) rooms.handleSelectProjectChat(event.project_root || "", event.room_id);
      } else if (event.type === "UPDATE_STATE") {
        update.renderUpdatePrompt(event.update);
      } else if (event.type === "CLOSE_CONFIRM") {
        common.confirmClose(event);
      } else if (event.type === "OLDER_STATE") {
        common.showOlderState(event);
      } else if (event.type === "ERROR") {
        common.showInputError(event.error);
      }
    }
  };

  async function init() {
    git.setupGitPush();
    rooms.setupProjectTree();
    update.setupUpdatePrompt();
    web.updateWebWorkspaceUrlsAndIcons(web.DEFAULT_WEB_URLS);
    web.updateWebWorkspaceLayout();

    window.addEventListener("pywebviewready", async function () {
      await common.connectBackend();
    });

    await common.connectBackend();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
