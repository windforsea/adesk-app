(function () {
  "use strict";

  const { common, texts, rooms, cli, hub } = window.ADesk;

  const TEXTS = texts.roomTree;
  const collapsedProjects = new Set();
  const archiveShownProjects = new Set();

  function expandProjectRooms(root) {
    collapsedProjects.delete(common.normalizePath(root));
  }

  function toggleProjectKey(set, root) {
    const key = common.normalizePath(root);
    if (set.has(key)) set.delete(key);
    else set.add(key);
  }

  function isArchiveShown(root) {
    return archiveShownProjects.has(common.normalizePath(root));
  }

  function isRoomArchived(state, root, room, currentProjectRoot) {
    if (root !== currentProjectRoot) return room.archived === true;
    const stateRoom = common.findRoom(common.getCurrentState() || state, room.id);
    return (stateRoom || room).archived === true;
  }

  function createProjectMenuSwitch(label, checked) {
    const toggle = document.createElement("button");
    toggle.type = "button";
    toggle.className = "menu-item project-toggle";
    toggle.setAttribute("role", "switch");
    toggle.setAttribute("aria-checked", String(checked));
    toggle.setAttribute("aria-label", label);
    const text = document.createElement("span");
    text.className = "menu-label";
    text.textContent = label;
    toggle.appendChild(text);
    const sw = document.createElement("span");
    sw.className = "switch sm";
    sw.setAttribute("aria-hidden", "true");
    toggle.appendChild(sw);
    return toggle;
  }

  function createProjectMenuItem(parent, label, className) {
    const item = document.createElement("button");
    item.type = "button";
    item.className = "menu-item " + className;
    const text = document.createElement("span");
    text.className = "menu-label";
    text.textContent = label;
    item.appendChild(text);
    parent.appendChild(item);
    return item;
  }

  function appendHubMenuItems(dropdown, root, group) {
    const hubRoom = (group.rooms || []).find(function (room) { return room && room.hub; });
    const reason = hubRoom ? texts.hub.roomExists(hubRoom.title) : "";
    const items = group.computer
      ? [[texts.hub.openConnect, "btn-hub-connect", function () { hub.openConnect({ root: root, cloneOnly: true }); }]]
      : [[texts.hub.openHost, "btn-hub-host", function () { hub.openHost(root); }],
        [texts.hub.openConnect, "btn-hub-connect", function () { hub.openConnect({ root: root }); }]];
    items.forEach(function ([label, className, open]) {
      const item = createProjectMenuItem(dropdown, label, className);
      item.disabled = Boolean(reason || group.error || !group.project_root);
      if (reason) item.setAttribute("data-tooltip", reason);
      item.addEventListener("click", function (e) {
        e.stopPropagation();
        dropdown.style.display = "none";
        if (!item.disabled) open();
      });
    });
  }

  function appendProjectManageItems(state, dropdown, root, group) {
    [["test_enabled", TEXTS.testToggle], ["assertion_judge_enabled", TEXTS.judgeToggle]].forEach(function ([key, label]) {
      const toggle = createProjectMenuSwitch(label, Boolean(group[key]));
      toggle.setAttribute("data-key", key);
      toggle.disabled = Boolean(group.error || !group.project_root ||
        (key === "assertion_judge_enabled" && !group.test_enabled));
      toggle.addEventListener("click", async function (e) {
        e.stopPropagation();
        if (toggle.disabled) return;
        toggle.disabled = true;
        try {
          await common.invokeBridge("set_project_toggle", root, key, !group[key]);
          const updated = await common.invokeBridge("get_state");
          if (updated) common.renderUI(updated);
          await rooms.refreshProjectChats();
        } catch (err) {
          common.showInputError(err);
          toggle.disabled = false;
        }
      });
      dropdown.appendChild(toggle);
    });

    const archiveToggle = createProjectMenuSwitch(TEXTS.archiveList, isArchiveShown(root));
    archiveToggle.classList.add("project-archive-toggle");
    archiveToggle.addEventListener("click", function (e) {
      e.stopPropagation();
      toggleProjectKey(archiveShownProjects, root);
      archiveToggle.setAttribute("aria-checked", String(isArchiveShown(root)));
      dropdown.style.display = "none";
      rooms.renderRoomList(common.getCurrentState() || state);
    });
    dropdown.appendChild(archiveToggle);
    appendHubMenuItems(dropdown, root, group);

    const projectSep = document.createElement("div");
    projectSep.className = "menu-sep";
    projectSep.setAttribute("role", "separator");
    dropdown.appendChild(projectSep);

    const delProjectBtn = document.createElement("button");
    delProjectBtn.type = "button";
    delProjectBtn.className = "menu-item menu-item-danger btn-delete-project";
    delProjectBtn.setAttribute("data-project-root", root);
    const delProjectLabel = document.createElement("span");
    delProjectLabel.className = "menu-label";
    delProjectLabel.textContent = TEXTS.delete;
    delProjectBtn.appendChild(delProjectLabel);
    if (!group.project_root) {
      delProjectBtn.disabled = true;
    }
    dropdown.appendChild(delProjectBtn);

    let deletingProject = false;
    delProjectBtn.addEventListener("click", async function (e) {
      if (e && typeof e.stopPropagation === "function") e.stopPropagation();
      dropdown.style.display = "none";
      if (deletingProject || delProjectBtn.disabled) return;
      deletingProject = true;
      try {
        if (!(await common.confirmDialog(texts.confirm.deleteProject))) return;
        await common.invokeBridge("delete_project", root);
        await rooms.refreshProjectChats();
      } catch (err) {
        common.showInputError(err);
      } finally {
        deletingProject = false;
      }
    });
  }

  function updateProjectGroupCard(previous, state, root, group, index, currentProjectRoot, projectEntries) {
    const hubRoom = group.rooms.find(function (room) { return room && room.hub; });
    const { branch, installed, repository, error } = group.git || {};
    const showInit = !group.computer && installed && !repository && !error && !group.error;
    const initBlocked = Boolean(showInit && (rooms._isProjectGitInitializing(root) || group.git.initializing ||
      (root === currentProjectRoot && (state.locks || []).length > 0)));
    const signature = JSON.stringify([group.name, group.computer, group.project_root, group.error, branch,
      installed, repository, error, initBlocked, group.test_enabled, group.assertion_judge_enabled,
      Boolean(hubRoom), hubRoom && hubRoom.title]);
    const parts = previous && previous.signature === signature ? previous
      : buildProjectContents(previous, state, root, group, initBlocked, projectEntries);
    parts.signature = signature;
    if (!group.computer) projectEntries.push({ id: root, element: parts.groupCard });
    if (parts.groupCard.classList.contains("reorder-item") !== !group.computer) {
      parts.groupCard.classList.toggle("reorder-item", !group.computer);
    }
    parts.update(state, group, currentProjectRoot, index);
    return parts;
  }

  function buildProjectContents(previous, state, root, group, initBlocked, projectEntries) {
    const groupCard = previous ? previous.groupCard : document.createElement("div");
    if (!previous) groupCard.className = "project-group-card";
    const roomsContainer = previous ? previous.roomsContainer : document.createElement("div");
    const menuDisplay = previous ? previous.dropdown.style.display : "none";

    const groupHeader = document.createElement("div");
    groupHeader.className = "project-group-header";
    if (!group.computer) rooms._bindReorder(groupHeader, groupCard, projectEntries, root, null);

    const titleEl = document.createElement("div");
    titleEl.className = "project-group-title";
    const nameEl = document.createElement("span");
    nameEl.className = "project-group-name";
    nameEl.textContent = group.name;
    const branch = group.git && group.git.branch;
    nameEl.setAttribute("data-overflow-tooltip", branch ? root + " · " + TEXTS.branchTip(branch) : root);
    const collapseBtn = document.createElement("button");
    collapseBtn.type = "button";
    collapseBtn.className = "project-collapse-toggle";
    const chevron = document.createElement("span");
    chevron.className = "collapse-chevron";
    chevron.setAttribute("aria-hidden", "true");
    collapseBtn.appendChild(chevron);
    collapseBtn.appendChild(nameEl);
    titleEl.appendChild(collapseBtn);
    const unreadDot = document.createElement("span");
    unreadDot.className = "project-unread-dot";
    let unreadCount = 0;
    const cliDots = cli.fillCollapsedStatusDots(document.createElement("span"), []);
    let cliEntries = { collapsed: [], expanded: [] };
    titleEl.appendChild(cliDots);
    [["test_enabled", "Test", TEXTS.testBadgeTip], ["assertion_judge_enabled", "Judge", TEXTS.judgeBadgeTip]].forEach(function ([key, label, tip]) {
      if (group.computer || !group.test_enabled || !group[key]) return;
      const badge = document.createElement("span");
      badge.className = "project-toggle-badge";
      badge.textContent = label;
      badge.setAttribute("data-tooltip", tip);
      titleEl.appendChild(badge);
    });
    if (!group.computer && group.git && group.git.installed && !group.git.repository && !group.git.error && !group.error) {
      const initBtn = document.createElement("button");
      initBtn.type = "button";
      initBtn.className = "btn btn-xs btn-git-init";
      initBtn.textContent = "git init";
      initBtn.setAttribute("aria-label", TEXTS.gitInitLabel(group.name));
      initBtn.setAttribute("data-project-root", root);
      initBtn.disabled = initBlocked;
      initBtn.setAttribute("data-tooltip", initBtn.disabled ? TEXTS.gitInitBlocked : TEXTS.gitInitHint);
      initBtn.addEventListener("click", function (e) {
        e.stopPropagation();
        rooms._initProjectGit(root);
      });
      titleEl.appendChild(initBtn);
    }

    const addChatBtn = document.createElement("button");
    addChatBtn.type = "button";
    addChatBtn.className = "btn btn-icon btn-xs btn-add-chat-folder";
    addChatBtn.setAttribute("aria-label", group.computer ? TEXTS.addChatComputer : TEXTS.addChatProject);
    addChatBtn.setAttribute("data-tooltip", group.computer ? TEXTS.addChatComputerTip : TEXTS.addChatProjectTip);
    addChatBtn.setAttribute("data-project-root", root);
    addChatBtn.textContent = "+";
    addChatBtn.disabled = Boolean(group.error || !group.project_root);
    addChatBtn.addEventListener("click", function (e) {
      if (e && typeof e.stopPropagation === "function") e.stopPropagation();
      rooms._handleFolderAddChat(root, addChatBtn);
    });

    const projectMenuBtn = document.createElement("button");
    projectMenuBtn.type = "button";
    projectMenuBtn.className = "btn btn-icon btn-xs btn-project-menu";
    projectMenuBtn.setAttribute("aria-label", TEXTS.projectMenu);
    projectMenuBtn.setAttribute("data-project-root", root);
    projectMenuBtn.textContent = "⋮";

    const projectDropdown = document.createElement("div");
    projectDropdown.className = "menu room-menu-dropdown project-menu-dropdown";
    projectDropdown.setAttribute("role", "menu");
    projectDropdown.style.display = menuDisplay;
    projectDropdown.addEventListener("click", function (e) {
      if (e && typeof e.stopPropagation === "function") e.stopPropagation();
    });
    const projectMenuHead = document.createElement("div");
    projectMenuHead.className = "menu-head";
    projectMenuHead.textContent = group.name || root;
    projectDropdown.appendChild(projectMenuHead);
    if (group.computer) appendHubMenuItems(projectDropdown, root, group);
    else appendProjectManageItems(state, projectDropdown, root, group);

    projectMenuBtn.addEventListener("click", function (e) {
      if (e && typeof e.stopPropagation === "function") e.stopPropagation();
      rooms.toggleRoomMenu(projectDropdown);
    });

    groupHeader.appendChild(titleEl);
    groupHeader.appendChild(addChatBtn);
    groupHeader.appendChild(projectMenuBtn);
    Array.from(groupCard.children).forEach(function (child) {
      if (child !== roomsContainer) child.remove();
    });
    groupCard.insertBefore(groupHeader, roomsContainer.parentElement ? roomsContainer : null);
    groupCard.insertBefore(projectDropdown, roomsContainer.parentElement ? roomsContainer : null);
    const groupError = group.error || (!group.computer && group.git && group.git.error);
    if (groupError) {
      const errorEl = document.createElement("div");
      errorEl.className = "project-error-box";
      errorEl.textContent = groupError;
      groupCard.insertBefore(errorEl, roomsContainer.parentElement ? roomsContainer : null);
    }

    if (!previous) {
      roomsContainer.className = "project-group-rooms";
      groupCard.appendChild(roomsContainer);
    }
    function update(state, group, currentProjectRoot, index) {
      const id = "project-rooms-" + index;
      if (roomsContainer.id !== id) roomsContainer.id = id;
      if (collapseBtn.getAttribute("aria-controls") !== id) collapseBtn.setAttribute("aria-controls", id);
      const count = group.rooms.filter(function (room) {
        return !isRoomArchived(state, root, room, currentProjectRoot) &&
          rooms._roomUnread(root, room, currentProjectRoot, state.active_room_id) > 0;
      }).length;
      if (count !== unreadCount) {
        if (count) {
          if (!unreadDot.parentElement) titleEl.insertBefore(unreadDot, cliDots);
          const tip = TEXTS.unreadRooms(count);
          unreadDot.setAttribute("data-tooltip", tip);
          unreadDot.setAttribute("aria-label", tip);
        } else unreadDot.remove();
        unreadCount = count;
      }
    }
    function syncCollapsed() {
      const expanded = !collapsedProjects.has(common.normalizePath(root));
      if (roomsContainer.hidden !== !expanded) roomsContainer.hidden = !expanded;
      if (unreadDot.hidden !== expanded) unreadDot.hidden = expanded;
      cli.fillCollapsedStatusDots(cliDots, expanded ? cliEntries.expanded : cliEntries.collapsed);
      if (collapseBtn.getAttribute("aria-expanded") !== String(expanded)) {
        collapseBtn.setAttribute("aria-expanded", String(expanded));
        chevron.setAttribute("aria-expanded", String(expanded));
        collapseBtn.setAttribute("aria-label", TEXTS.roomsToggle(group.name, expanded));
      }
    }
    collapseBtn.addEventListener("click", function (event) {
      event.stopPropagation();
      toggleProjectKey(collapsedProjects, root);
      syncCollapsed();
    });
    function setCliEntries(collapsed, expanded) {
      cliEntries = { collapsed: collapsed, expanded: expanded };
      syncCollapsed();
    }
    return { groupCard: groupCard, groupHeader: groupHeader, roomsContainer: roomsContainer, dropdown: projectDropdown, update: update, setCliEntries: setCliEntries };
  }

  rooms._expandProjectRooms = expandProjectRooms;
  rooms._isArchiveShown = isArchiveShown;
  rooms._isRoomArchived = isRoomArchived;
  rooms._updateProjectGroupCard = updateProjectGroupCard;
})();
