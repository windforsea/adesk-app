(function () {
  "use strict";

  const { common, texts, rooms, web } = window.ADesk;

  const TEXTS = texts.rooms;
  const activeRoomTitle = document.getElementById("active-room-title");
  const btnComputerToggle = document.getElementById("btn-computer-toggle");
  const btnNewChatToggle = document.getElementById("btn-new-chat-toggle");
  const btnNewChatCancel = document.getElementById("btn-new-chat-cancel");
  const newChatInlineBox = document.getElementById("new-chat-inline-box");
  const inputNewChatTitle = document.getElementById("input-new-chat-title");
  const btnNewChatConfirm = document.getElementById("btn-new-chat-confirm");
  const initializingProjects = new Set();
  let isCreatingChat = false;
  let isComputerOpen = false;
  let refreshGitPush;

  async function initProjectGit(root) {
    if (initializingProjects.has(root)) return;
    initializingProjects.add(root);
    rooms.renderRoomList(common.getCurrentState());
    try {
      await common.invokeBridge("init_project_git", root);
      if (root === ((common.getCurrentState().settings || {}).project_root)) {
        rooms.refreshProjectTree();
        refreshGitPush(false);
      }
    } catch (err) {
      common.showInputError(TEXTS.gitInitFailed + (err.message || String(err)));
    } finally {
      initializingProjects.delete(root);
      await rooms.refreshProjectChats();
      rooms.renderRoomList(common.getCurrentState());
    }
  }

  async function handleFolderAddChat(projectRoot, triggerButton) {
    if (isCreatingChat) return;
    isCreatingChat = true;
    const wasDisabled = Boolean(triggerButton && triggerButton.disabled);
    if (triggerButton) triggerButton.disabled = true;
    try {
      rooms._chatHooks.saveCurrentDraft();
      await rooms._chatHooks.waitRecipientSaves();
      const actionId = common.generateUUID().replace(/-/g, "");
      const res = await common.invokeBridge("create_project_chat", {
        project_root: projectRoot,
        action_id: actionId
      });
      if (res && res.ok) {
        rooms._expandProjectRooms(projectRoot);
        const st = await common.invokeBridge("get_state");
        common.renderUI(st);
        rooms._chatHooks.restoreDraft(projectRoot, res.room_id);
      }
      await rooms.refreshProjectChats();
    } catch (err) {
      common.showInputError(err);
    } finally {
      isCreatingChat = false;
      if (triggerButton && !wasDisabled) triggerButton.disabled = false;
    }
  }

  async function handleTopNewChat() {
    if (common.isPanelCollapsed("left")) {
      common.setPanelCollapsed("left", false);
      common.savePanelCollapsed("left", false);
      web.updateWebWorkspaceLayout();
    }
    if (isCreatingChat) return;
    isCreatingChat = true;
    const newChatButton = btnNewChatToggle;
    const wasDisabled = Boolean(newChatButton && newChatButton.disabled);
    if (newChatButton) newChatButton.disabled = true;
    try {
      const folderRes = await common.invokeBridge("select_folder");
      if (!folderRes || !folderRes.ok || !folderRes.path) {
        return;
      }
      const projectRoot = folderRes.path;
      rooms._chatHooks.saveCurrentDraft();
      await rooms._chatHooks.waitRecipientSaves();
      const actionId = common.generateUUID().replace(/-/g, "");
      const createRes = await common.invokeBridge("create_project_chat", {
        project_root: projectRoot,
        action_id: actionId
      });
      if (createRes && createRes.ok) {
        rooms._expandProjectRooms(projectRoot);
        const st = await common.invokeBridge("get_state");
        common.renderUI(st);
        rooms._chatHooks.restoreDraft(projectRoot, createRes.room_id);
      }
      await rooms.refreshProjectChats();
    } catch (err) {
      common.showInputError(err);
    } finally {
      isCreatingChat = false;
      if (newChatButton && !wasDisabled) newChatButton.disabled = false;
    }
  }

  function syncComputerToggleButton(groups, groupKeys) {
    if (!btnComputerToggle) return;
    const computerKey = groupKeys.find(function (k) { return groups[k] && groups[k].computer; });
    const computerGroup = computerKey ? groups[computerKey] : null;
    const pressed = computerGroup
      ? Boolean(computerGroup.visible)
      : Boolean(isComputerOpen);
    btnComputerToggle.setAttribute("aria-pressed", String(pressed));
  }

  async function handleToggleComputer() {
    if (common.isPanelCollapsed("left")) {
      common.setPanelCollapsed("left", false);
      common.savePanelCollapsed("left", false);
      web.updateWebWorkspaceLayout();
    }
    const state = common.getCurrentState() || {};
    const built = rooms._buildProjectGroups(state);
    const computerKey = built.groupKeys.find(function (k) { return built.groups[k] && built.groups[k].computer; });
    const computerGroup = computerKey ? built.groups[computerKey] : null;
    const computerRoot = computerGroup ? computerGroup.project_root : "";
    if (computerRoot && built.currentProjectRoot === computerRoot) {
      syncComputerToggleButton(built.groups, built.groupKeys);
      return;
    }
    if (isComputerOpen) {
      isComputerOpen = false;
      if (common.getCurrentState()) rooms.renderRoomList(common.getCurrentState());
      return;
    }
    const hasRooms = Boolean(computerGroup && computerGroup.rooms && computerGroup.rooms.length > 0);
    if (hasRooms) {
      isComputerOpen = true;
      if (common.getCurrentState()) rooms.renderRoomList(common.getCurrentState());
      return;
    }
    if (computerRoot) {
      await handleFolderAddChat(computerRoot, btnComputerToggle);
    }
  }

  async function handleAfterRoomDeleted(deletedRoot, deletedRoomId) {
    rooms._forgetRoom(deletedRoot, deletedRoomId);
    const projectAdapter = window.pywebview && window.pywebview.api;
    if (!projectAdapter || typeof projectAdapter.list_project_chats !== "function") return;
    await rooms.refreshProjectChats();
    if (deletedRoot !== common.projectRoot()) return;
    const projects = rooms._getCachedProjectChats() || [];
    const currentProj = projects.find(function (p) { return p && p.project_root === deletedRoot; });
    const projRemaining = (currentProj && Array.isArray(currentProj.rooms))
      ? currentProj.rooms.filter(function (r) { return r && !r.deleted_at && r.id !== deletedRoomId; })
      : [];
    const stateRooms = (common.getCurrentState() && Array.isArray(common.getCurrentState().rooms))
      ? common.getCurrentState().rooms.filter(function (r) {
          return r && !r.deleted_at && r.id !== deletedRoomId &&
            (r.project_root || ((common.getCurrentState().settings && common.getCurrentState().settings.project_root) || "")) === deletedRoot;
        })
      : [];
    if (projRemaining.length > 0 || stateRooms.length > 0) return;

    function hasUsableRooms(p) {
      return Boolean(p && !p.computer && !p.error && Array.isArray(p.rooms) &&
        p.rooms.some(function (r) { return r && !r.deleted_at && r.id !== deletedRoomId; }));
    }
    function firstUsableRoom(p) {
      return (p.rooms || []).find(function (r) { return r && !r.deleted_at && r.id !== deletedRoomId; });
    }

    const currentIndex = projects.findIndex(function (p) { return p && p.project_root === deletedRoot; });
    const afterTarget = currentIndex >= 0
      ? projects.slice(currentIndex + 1).find(hasUsableRooms)
      : projects.find(hasUsableRooms);
    if (afterTarget) {
      const room = firstUsableRoom(afterTarget);
      if (room) await rooms.handleSelectProjectChat(afterTarget.project_root, room.id);
      return;
    }
    const beforeTarget = currentIndex > 0
      ? projects.slice(0, currentIndex).find(hasUsableRooms)
      : null;
    if (beforeTarget) {
      const room = firstUsableRoom(beforeTarget);
      if (room) await rooms.handleSelectProjectChat(beforeTarget.project_root, room.id);
      return;
    }
    const computerProj = projects.find(function (p) { return p && p.computer === true; });
    if (computerProj && !computerProj.error && computerProj.project_root) {
      const compRoom = computerProj.project_root !== deletedRoot ? firstUsableRoom(computerProj) : null;
      if (compRoom) {
        await rooms.handleSelectProjectChat(computerProj.project_root, compRoom.id);
      } else {
        await handleFolderAddChat(computerProj.project_root);
      }
    }
  }

  function startRoomTitleEdit() {
    const roomId = common.getCurrentState() && common.getCurrentState().active_room_id;
    const titleEl = activeRoomTitle;
    if (!roomId || !titleEl || titleEl.style.display === "none") return;
    const original = titleEl.textContent;
    const input = document.createElement("input");
    input.type = "text";
    input.className = "room-title-input";
    input.value = original;
    input.maxLength = 80;
    input.setAttribute("aria-label", TEXTS.titleLabel);
    titleEl.style.display = "none";
    titleEl.parentElement.insertBefore(input, titleEl);
    let finished = false;
    function finish() {
      if (finished) return;
      finished = true;
      input.remove();
      titleEl.style.display = "";
    }
    input.addEventListener("keydown", function (e) {
      if (e.isComposing) return;
      if (e.key === "Enter") {
        e.preventDefault();
        const next = input.value.trim();
        if (!next || next === original) { finish(); return; }
        input.disabled = true;
        common.invokeBridge("rename_room", roomId, next).then(function () {
          titleEl.textContent = next;
          finish();
          rooms.refreshProjectChats();
        }).catch(function (err) {
          input.disabled = false;
          common.showInputError(err);
          input.focus();
        });
      } else if (e.key === "Escape") {
        e.stopPropagation();
        finish();
      }
    });
    input.addEventListener("blur", function () {
      if (!input.disabled) finish();
    });
    input.focus();
    input.select();
  }

  function clearNewChat() {
    if (newChatInlineBox) newChatInlineBox.style.display = "none";
    if (inputNewChatTitle) inputNewChatTitle.value = "";
  }

  function closeNewChatIfOpen() {
    if (!newChatInlineBox || !["block", "flex"].includes(newChatInlineBox.style.display)) return false;
    clearNewChat();
    return true;
  }

  function setActiveRoomTitle(title, empty) {
    activeRoomTitle.classList.toggle("is-empty", empty);
    activeRoomTitle.textContent = title;
  }

  function setupRoomTitleEdit() {
    if (activeRoomTitle) activeRoomTitle.addEventListener("click", startRoomTitleEdit);
    const btnRoomTitleEdit = document.getElementById("btn-room-title-edit");
    if (btnRoomTitleEdit) btnRoomTitleEdit.addEventListener("click", startRoomTitleEdit);
  }

  function setupRoomHandlers() {
    setupRoomTitleEdit();
    if (btnComputerToggle) btnComputerToggle.addEventListener("click", handleToggleComputer);

    if (btnNewChatToggle) {
      btnNewChatToggle.addEventListener("click", handleTopNewChat);
    }

    if (btnNewChatCancel) {
      btnNewChatCancel.addEventListener("click", clearNewChat);
    }

    async function handleCreateChat() {
      const title = inputNewChatTitle ? inputNewChatTitle.value.trim() || texts.input.newChatTitle : texts.input.newChatTitle;
      try {
        await rooms._chatHooks.waitRecipientSaves();
        await common.invokeBridge("create_chat", { title: title });
        clearNewChat();
      } catch (err) {
        common.showInputError(err);
      }
    }

    if (btnNewChatConfirm) {
      btnNewChatConfirm.addEventListener("click", handleCreateChat);
    }
    if (inputNewChatTitle) {
      inputNewChatTitle.addEventListener("keydown", function (e) {
        if (e.key === "Enter") {
          if (e.isComposing || e.keyCode === 229) return;
          e.preventDefault();
          handleCreateChat();
        } else if (e.key === "Escape") {
          clearNewChat();
        }
      });
    }
  }

  rooms.configureGitRefresh = function (refresh) { refreshGitPush = refresh; };
  rooms._initProjectGit = initProjectGit;
  rooms._isProjectGitInitializing = function (root) { return initializingProjects.has(root); };
  rooms._isComputerOpen = function () { return isComputerOpen; };
  rooms._syncComputerToggleButton = syncComputerToggleButton;
  rooms._handleAfterRoomDeleted = handleAfterRoomDeleted;
  rooms._handleFolderAddChat = handleFolderAddChat;
  rooms.setActiveRoomTitle = setActiveRoomTitle;
  rooms.setupRoomHandlers = setupRoomHandlers;
  rooms.closeNewChatIfOpen = closeNewChatIfOpen;
})();
