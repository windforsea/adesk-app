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

  async function createProjectChat(triggerButton, projectRoot, selectFolder = false) {
    if (isCreatingChat) return;
    isCreatingChat = true;
    const wasDisabled = Boolean(triggerButton && triggerButton.disabled);
    if (triggerButton) triggerButton.disabled = true;
    try {
      if (selectFolder) {
        const folderRes = await common.invokeBridge("select_folder");
        if (!folderRes || !folderRes.ok || !folderRes.path) return;
        projectRoot = folderRes.path;
      }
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
        rooms.applyState(st);
        if (common.isNarrowRemote && common.isNarrowRemote()) {
          common.setPanelCollapsed("left", true);
        }
      }
      await rooms.refreshProjectChats();
    } catch (err) {
      common.showInputError(err);
    } finally {
      isCreatingChat = false;
      if (triggerButton && !wasDisabled) triggerButton.disabled = false;
    }
  }

  function handleFolderAddChat(projectRoot, triggerButton) {
    return createProjectChat(triggerButton, projectRoot);
  }

  function expandLeftPanel() {
    if (common.isPanelCollapsed("left")) {
      common.setPanelCollapsed("left", false);
      common.savePanelCollapsed("left", false);
      web.updateWebWorkspaceLayout();
    }
  }

  async function handleTopNewChat() {
    expandLeftPanel();
    await createProjectChat(btnNewChatToggle, undefined, true);
  }

  function findComputerGroup(groups, groupKeys) {
    const key = groupKeys.find(k => groups[k] && groups[k].computer);
    return key ? groups[key] : null;
  }

  function syncComputerToggleButton(groups, groupKeys) {
    if (!btnComputerToggle) return;
    const computerGroup = findComputerGroup(groups, groupKeys);
    const pressed = computerGroup
      ? Boolean(computerGroup.visible)
      : Boolean(isComputerOpen);
    btnComputerToggle.setAttribute("aria-pressed", String(pressed));
  }

  async function handleToggleComputer() {
    expandLeftPanel();
    const state = common.getCurrentState() || {};
    const built = rooms._buildProjectGroups(state);
    const computerGroup = findComputerGroup(built.groups, built.groupKeys);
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
    const currentIndex = projects.findIndex(p => p && p.project_root === deletedRoot);
    const remaining = room => room && !room.deleted_at && room.id !== deletedRoomId;

    function firstUsableRoom(project) {
      return Array.isArray(project?.rooms) && project.rooms.find(remaining);
    }

    if (firstUsableRoom(projects[currentIndex])) return;
    const state = common.getCurrentState();
    const stateRoot = common.projectRoot(state);
    if (Array.isArray(state?.rooms) && state.rooms.some(room =>
      remaining(room) && (room.project_root || stateRoot) === deletedRoot)) return;

    function hasUsableRooms(project) {
      return project && !project.computer && !project.error && firstUsableRoom(project);
    }

    let target = projects.slice(currentIndex + 1).find(hasUsableRooms);
    if (!target && currentIndex > 0) {
      target = projects.slice(0, currentIndex).find(hasUsableRooms);
    }
    if (!target) {
      target = projects.find(function (p) { return p && p.computer === true; });
      if (!target || target.error || !target.project_root) return;
    }
    const room = target.computer === true && target.project_root === deletedRoot
      ? null
      : firstUsableRoom(target);
    if (room) {
      await rooms.handleSelectProjectChat(target.project_root, room.id);
    } else if (target.computer === true) {
      await handleFolderAddChat(target.project_root);
    }
  }

  async function renameRoom(root, roomId, title) {
    const entered = await common.promptDialog(TEXTS.titleLabel, title);
    const next = entered === false ? "" : entered.trim();
    if (!next || next === title) return;
    try {
      await common.invokeBridge("rename_room", roomId, next, root);
      const updated = await common.invokeBridge("get_state");
      if (updated) rooms.applyState(updated);
      await rooms.refreshProjectChats();
    } catch (err) {
      common.showInputError(err);
    }
  }

  let closePreviousRoomTitleEdit = null;

  function startRoomTitleEdit() {
    const state = common.getCurrentState();
    const roomId = state && state.active_room_id;
    const root = common.projectRoot(state);
    const titleEl = activeRoomTitle;
    if (!roomId || !titleEl || titleEl.style.display === "none") return;
    if ((common.findRoom(state, roomId) || {}).hub) {
      common.showAppHelp(titleEl, texts.hub.renameForbidden);
      return;
    }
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
      closePreviousRoomTitleEdit = null;
      input.remove();
      titleEl.style.display = "";
    }
    function isCurrentRoom() {
      const current = common.getCurrentState();
      return current && current.active_room_id === roomId && common.projectRoot(current) === root;
    }
    closePreviousRoomTitleEdit = function () {
      if (!isCurrentRoom()) finish();
    };
    input.addEventListener("keydown", function (e) {
      if (e.isComposing) return;
      if (e.key === "Enter") {
        e.preventDefault();
        const next = input.value.trim();
        if (!isCurrentRoom() || !next || next === original) { finish(); return; }
        input.disabled = true;
        common.invokeBridge("rename_room", roomId, next).then(function () {
          if (!finished && isCurrentRoom()) titleEl.textContent = next;
          finish();
          rooms.refreshProjectChats();
        }).catch(function (err) {
          if (!isCurrentRoom()) finish();
          else if (!finished) {
            input.disabled = false;
            input.focus();
          }
          common.showInputError(err);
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
    if (closePreviousRoomTitleEdit) closePreviousRoomTitleEdit();
    activeRoomTitle.classList.toggle("is-empty", empty);
    activeRoomTitle.textContent = title;
  }

  function setupRoomTitleEdit() {
    if (common.isRemotePhone()) return;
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
  rooms._renameRoom = renameRoom;
  rooms.setActiveRoomTitle = setActiveRoomTitle;
  rooms.setupRoomHandlers = setupRoomHandlers;
  rooms.closeNewChatIfOpen = closeNewChatIfOpen;
})();
