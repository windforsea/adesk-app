(function () {
  "use strict";

  const { common, texts, rooms } = window.ADesk;

  const TEXTS = texts.rooms;
  const roomList = document.getElementById("room-list");
  let cachedProjectChats = null;
  let isRefreshingProjects = false;
  const lastRoomsByProject = {};
  let pendingGitRoots;
  const projectEntries = [];
  let projectCards = new Map();
  let emptyList;
  let projectsShown = null;
  let projectsShownChanged = null;

  function fullProjectReorderList(visibleOrder) {
    const seen = new Set(visibleOrder);
    const result = visibleOrder.slice();
    (cachedProjectChats || []).forEach(function (cp) {
      if (cp && !cp.computer && cp.project_root && !seen.has(cp.project_root)) {
        seen.add(cp.project_root);
        result.push(cp.project_root);
      }
    });
    return result;
  }


  function getProjectName(pathStr) {
    if (!pathStr) return TEXTS.noProject;
    const normalized = common.normalizePath(pathStr);
    const parts = normalized.split("/");
    return parts[parts.length - 1] || normalized || TEXTS.defaultProject;
  }

  function deletionBlockReason(state, roomId, options) {
    if (!state) return TEXTS.noState;
    if (options && options.allowInactiveProposals === true) return "";
    if ((state.runs || []).some(r => r.room_id === roomId && common.isActiveRequestStatus(r.status))) {
      return TEXTS.runningBlocked;
    }
    if ((state.requests || []).some(req => req.room_id === roomId &&
        ["unverified", "unresolved", "running"].includes((req.process_owner || {}).cleanup_status))) {
      return TEXTS.processUnknown;
    }
    return "";
  }

  function projectSummary(state, root) {
    const all = (state && state.room_summaries) || {};
    const target = common.normalizePath(root || "");
    const key = Object.keys(all).find(function (k) { return common.normalizePath(k) === target; });
    return key === undefined ? null : all[key];
  }

  function roomSummary(state, root, roomId) {
    const project = projectSummary(state, root);
    return (project && project.rooms && project.rooms[roomId]) || null;
  }

  function roomBlockReason(state, root, roomId) {
    const blocked = (roomSummary(state, root, roomId) || {}).blocked;
    return blocked === "running" ? TEXTS.runningBlocked : blocked === "process" ? TEXTS.processUnknown : "";
  }

  function projectCliRuns(cliByRoom, root) {
    const byRoom = new Map();
    cliByRoom.forEach(function (runs, key) {
      const parts = JSON.parse(key);
      if (key === rooms._roomCliKey(root, parts[1])) byRoom.set(parts[1], runs);
    });
    return byRoom;
  }

  function closeAllRoomMenus() {
    document.querySelectorAll(".room-menu-dropdown").forEach(function (dd) {
      dd.style.display = "none";
    });
  }

  function toggleRoomMenu(dropdown) {
    const isOpen = dropdown.style.display !== "none";
    closeAllRoomMenus();
    if (!isOpen) dropdown.style.display = "block";
  }

  async function refreshProjectChats(gitRoots = null) {
    if (isRefreshingProjects) {
      pendingGitRoots = pendingGitRoots === null || gitRoots === null
        ? null : [...new Set([...(pendingGitRoots || []), ...gitRoots])];
      return;
    }
    isRefreshingProjects = true;
    try {
      const res = gitRoots === null
        ? await common.invokeBridge("list_project_chats")
        : await common.invokeBridge("list_project_chats", gitRoots);
      if (res && res.ok && Array.isArray(res.projects)) {
        cachedProjectChats = res.projects;
        if (common.getCurrentState()) renderRoomList(common.getCurrentState());
      }
    } catch (err) {
      common.showInputError(TEXTS.refreshFailed + ((err && err.message) ? err.message : err));
    } finally {
      isRefreshingProjects = false;
      if (pendingGitRoots !== undefined) {
        const nextGitRoots = pendingGitRoots;
        pendingGitRoots = undefined;
        refreshProjectChats(nextGitRoots);
      }
    }
  }

  function roomRunningLookup(state, currentProjectRoot) {
    return function (root, room) {
      const running = Boolean((roomSummary(state, root, room.id) || {}).running);
      return root === currentProjectRoot ? running : room.running === true || running;
    };
  }

  function withSummary(state, root, room) {
    const summary = roomSummary(state, root, room.id);
    return summary ? Object.assign({}, room, { unread: summary.unread }) : room;
  }


  function buildProjectGroups(state, running) {
    const safeState = state || {};
    const activeRooms = (safeState.rooms || []).filter(function (r) { return !r.deleted_at; });
    const currentProjectRoot = common.projectRoot(safeState);
    running = running || roomRunningLookup(safeState, currentProjectRoot);
    const groups = {};
    if (Array.isArray(cachedProjectChats)) {
      for (let c = 0; c < cachedProjectChats.length; c++) {
        const cp = cachedProjectChats[c];
        if (cp) {
          const key = cp.project_root || "invalid:" + c;
          const cpRooms = Array.isArray(cp.rooms) && cp.rooms.length > 0
            ? cp.rooms
            : (lastRoomsByProject[cp.project_root] || []);
          groups[key] = {
            project_root: cp.project_root,
            name: cp.name || getProjectName(cp.project_root),
            rooms: cp.project_root === currentProjectRoot ? [] : cpRooms.map(function (room) {
              return withSummary(safeState, cp.project_root, room);
            }),
            running: cp.project_root === currentProjectRoot ? false : Boolean(cp.running),
            error: cp.error,
            git: cp.git,
            computer: cp.computer === true,
            test_enabled: cp.test_enabled === true,
            assertion_judge_enabled: cp.assertion_judge_enabled === true
          };
        }
      }
    }
    for (let i = 0; i < activeRooms.length; i++) {
      const r = activeRooms[i];
      const root = r.project_root || currentProjectRoot;
      if (!groups[root]) {
        groups[root] = {
          project_root: root,
          name: getProjectName(root),
          rooms: []
        };
      }
      if (!groups[root].rooms.some(function (room) { return room.id === r.id; })) groups[root].rooms.push(withSummary(safeState, root, r));
    }

    const currentRunning = Boolean((projectSummary(safeState, currentProjectRoot) || {}).running);

    const groupKeys = Object.keys(groups);
    for (let g = 0; g < groupKeys.length; g++) {
      const root = groupKeys[g];
      const group = groups[root];
      if (root === currentProjectRoot) {
        group.test_enabled = safeState.test_enabled === true;
        group.assertion_judge_enabled = safeState.assertion_judge_enabled === true;
      }
      group.runningRoomIds = new Set(group.rooms.filter(room => running(root, room)).map(room => room.id));
      const hasRunningRoom = group.runningRoomIds.size > 0;
      group.groupRunning = Boolean(group.running) || hasRunningRoom || (root === currentProjectRoot && currentRunning);
      group.visible = group.computer
        ? Boolean(rooms._isComputerOpen() || root === currentProjectRoot || group.groupRunning
          || group.rooms.some(function (room) { return Number.isInteger(room.unread) && room.unread > 0; }))
        : Boolean(group.rooms.length > 0 || root === currentProjectRoot || group.error);
    }
    return { groups: groups, groupKeys: groupKeys, currentProjectRoot: currentProjectRoot };
  }

  function syncUnreadToggle(groups, groupKeys, currentProjectRoot, activeId) {
    const unread = groupKeys.some(function (root) {
      return !!groups[root] && (groups[root].rooms || []).some(function (room) {
        return !rooms._isRoomArchived(common.getCurrentState(), root, room, currentProjectRoot) &&
          rooms._roomUnread(root, room, currentProjectRoot, activeId) > 0;
      });
    });
    common.setLeftPanelUnread(unread);
  }

  function syncChildren(parent, wanted) {
    const keep = new Set(wanted);
    Array.from(parent.children).forEach(function (child) {
      if (!keep.has(child)) child.remove();
    });
    const focused = document.activeElement;
    wanted.forEach(function (child, index) {
      const current = parent.children[index];
      if (current !== child) parent.insertBefore(child, current || null);
    });
    if (focused && document.activeElement !== focused && parent.contains(focused)) {
      focused.focus({ preventScroll: true });
    }
  }

  function renderRoomList(state) {
    if (!roomList) return;
    projectEntries.length = 0;
    const activeRooms = (state.rooms || []).filter(function (r) { return !r.deleted_at; });
    const activeId = state.active_room_id;
    const currentProjectRoot = common.projectRoot(state);
    const running = roomRunningLookup(state, currentProjectRoot);
    const cardContext = rooms._roomCardContext(state);
    const built = buildProjectGroups(state, running);

    if (currentProjectRoot) {
      lastRoomsByProject[currentProjectRoot] = activeRooms
        .filter(function (r) { return (r.project_root || currentProjectRoot) === currentProjectRoot; })
        .map(function (r) {
          return Object.assign({}, r, {
            running: built.groups[currentProjectRoot].runningRoomIds.has(r.id)
          });
        });
    }

    const groups = built.groups;
    const groupKeys = built.groupKeys;
    rooms._syncComputerToggleButton(groups, groupKeys);
    syncUnreadToggle(groups, groupKeys, currentProjectRoot, activeId);

    const visibleKeys = groupKeys.filter(function (k) { return groups[k] && groups[k].visible; });
    const shown = visibleKeys.length > 0;
    const shownChanged = projectsShown !== null && projectsShown !== shown;
    projectsShown = shown;
    if (shownChanged && projectsShownChanged) projectsShownChanged();
    const nextProjects = new Map();
    const projectElements = [];
    for (let g = 0; g < visibleKeys.length; g++) {
      const root = visibleKeys[g];
      const group = groups[root];

      const previous = projectCards.get(root);
      const parts = rooms._updateProjectGroupCard(previous, state, root, group, g, currentProjectRoot, projectEntries);
      nextProjects.set(root, parts);
      const groupCard = parts.groupCard;
      const groupHeader = parts.groupHeader;
      const roomsContainer = parts.roomsContainer;
      const roomEntries = previous ? previous.roomEntries : [];
      const oldRooms = previous ? previous.roomCards : new Map();
      const nextRooms = new Map();
      const roomElements = [];
      roomEntries.length = 0;

      const showArchived = group.computer || rooms._isArchiveShown(root);
      const cliRuns = projectCliRuns(cardContext.cliByRoom, root);
      roomEntries.hiddenIds = [];
      const orderedRooms = group.rooms.filter(function (room) { return room.hub; })
        .concat(group.rooms.filter(function (room) { return !room.hub; }));
      for (let i = 0; i < orderedRooms.length; i++) {
        const room = orderedRooms[i];
        const roomRuns = cliRuns.get(room.id);
        if (!showArchived && !(root === currentProjectRoot && room.id === activeId) && !roomRuns &&
            rooms._isRoomArchived(state, root, room, currentProjectRoot)) {
          roomEntries.hiddenIds.push(room.id);
          continue;
        }
        const roomRunning = group.runningRoomIds.has(room.id);
        const row = rooms._updateRoomCard(oldRooms.get(room.id), state, root, room, roomRunning,
          currentProjectRoot, activeId, roomEntries, group.computer === true, cardContext);
        nextRooms.set(room.id, row);
        roomElements.push(row.card);
      }
      const drawnIds = new Set(roomEntries.map(function (entry) { return entry.id; }));
      const allRuns = [];
      const cardlessRuns = [];
      cliRuns.forEach(function (runs, roomId) {
        allRuns.push.apply(allRuns, runs);
        if (!drawnIds.has(roomId)) cardlessRuns.push.apply(cardlessRuns, runs);
      });
      parts.setCliEntries(rooms._roomCliEntries(allRuns), rooms._roomCliEntries(cardlessRuns));
      if (roomEntries.length === 0 && roomEntries.hiddenIds.length > 0) {
        const empty = parts.empty || document.createElement("div");
        if (!parts.empty) empty.className = "text-empty room-archived-empty";
        const label = TEXTS.archivedCount(roomEntries.hiddenIds.length);
        if (empty.textContent !== label) empty.textContent = label;
        parts.empty = empty;
        roomElements.push(empty);
      }

      [groupCard, groupHeader].forEach(function (element) {
        if (element.classList.contains("is-running") !== group.groupRunning) {
          element.classList.toggle("is-running", group.groupRunning);
        }
      });
      syncChildren(roomsContainer, roomElements);
      parts.roomEntries = roomEntries;
      parts.roomCards = nextRooms;
      projectElements.push(groupCard);
    }
    if (!shown) {
      if (!emptyList) {
        emptyList = document.createElement("div");
        emptyList.className = "text-empty";
        emptyList.style.padding = "10px";
        emptyList.textContent = TEXTS.empty;
      }
      projectElements.push(emptyList);
    }
    projectCards.forEach(function (parts, root) {
      if (!nextProjects.has(root)) parts.roomEntries.length = 0;
    });
    projectCards = nextProjects;
    syncChildren(roomList, projectElements);
  }

  function refreshConnectedProjectChats(gitRoots) {
    const adapter = window.pywebview && window.pywebview.api;
    if (adapter && typeof adapter.list_project_chats === "function") return refreshProjectChats(gitRoots);
  }

  function forgetRoom(root, roomId) {
    if (!Array.isArray(lastRoomsByProject[root])) return;
    lastRoomsByProject[root] = lastRoomsByProject[root].filter(function (room) { return room && room.id !== roomId; });
    if (lastRoomsByProject[root].length === 0) delete lastRoomsByProject[root];
  }

  rooms._fullProjectReorderList = fullProjectReorderList;
  rooms._buildProjectGroups = buildProjectGroups;
  rooms._forgetRoom = forgetRoom;
  rooms._getCachedProjectChats = function () { return cachedProjectChats; };
  rooms._roomBlockReason = roomBlockReason;
  rooms.deletionBlockReason = deletionBlockReason;
  rooms.closeAllRoomMenus = closeAllRoomMenus;
  rooms.toggleRoomMenu = toggleRoomMenu;
  rooms.refreshProjectChats = refreshProjectChats;
  rooms.refreshConnectedProjectChats = refreshConnectedProjectChats;
  rooms.renderRoomList = renderRoomList;
  rooms.hasVisibleProjects = function () { return projectsShown; };
  rooms.configureProjectsShown = function (onChange) { projectsShownChanged = onChange; };
  rooms.isComputerProject = function (root) {
    return Boolean(root) && (cachedProjectChats || []).some(function (cp) {
      return cp && cp.computer === true && cp.project_root === root;
    });
  };
})();
