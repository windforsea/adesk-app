(function () {
  "use strict";

  const { common, texts, rooms } = window.ADesk;

  const TEXTS = texts.rooms;
  const roomList = document.getElementById("room-list");
  let cachedProjectChats = null;
  let cachedDisplay = null;
  let worktreeHooks = {};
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

  function projectSummaries(state) {
    const summaries = new Map();
    for (const [path, summary] of Object.entries(state.room_summaries || {})) {
      const root = common.normalizePath(path);
      if (!summaries.has(root)) summaries.set(root, summary);
    }
    return summaries;
  }

  function roomSummary(summaries, root, roomId) {
    const project = summaries.get(common.normalizePath(root || ""));
    return (project && project.rooms && project.rooms[roomId]) || null;
  }

  function roomBlockReason(summaries, root, roomId) {
    const blocked = (roomSummary(summaries, root, roomId) || {}).blocked;
    return blocked === "running" ? TEXTS.runningBlocked : blocked === "process" ? TEXTS.processUnknown : "";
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
        cachedDisplay = { active: res.active_project_root || null, display: res.active_display_root || null };
        if (common.getCurrentState()) renderRoomList(common.getCurrentState());
        if (worktreeHooks.changed) worktreeHooks.changed();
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

  function roomRunningLookup(summaries, currentProjectRoot) {
    return function (root, room) {
      const running = Boolean((roomSummary(summaries, root, room.id) || {}).running);
      return root === currentProjectRoot ? running : room.running === true || running;
    };
  }

  function withSummary(summaries, root, room) {
    const summary = roomSummary(summaries, root, room.id);
    if (!summary) return room;
    const next = Object.assign({}, room, { unread: summary.unread });
    if (Object.prototype.hasOwnProperty.call(summary, "decision")) next.decision = summary.decision;
    if (Object.prototype.hasOwnProperty.call(summary, "failure_unseen")) {
      next.failure_unseen = summary.failure_unseen === true;
    }
    return next;
  }


  function worktreeOwner(root) {
    if (!root) return null;
    for (const cp of cachedProjectChats || []) {
      const link = cp && (cp.worktree_links || []).find(function (item) {
        return item.status === "linked" && item.worktree_root === root;
      });
      if (link) return { root: cp.project_root, link: link };
    }
    return null;
  }

  function displayRootFor(root) {
    if (root && cachedDisplay && cachedDisplay.active === root && cachedDisplay.display) return cachedDisplay.display;
    const owner = worktreeOwner(root);
    return owner ? owner.root : root;
  }

  function buildProjectGroups(state, summaries = projectSummaries(state || {})) {
    const safeState = state || {};
    const activeRooms = (safeState.rooms || []).filter(function (r) { return !r.deleted_at; });
    const currentProjectRoot = common.projectRoot(safeState);
    const displayRoot = displayRootFor(currentProjectRoot);
    const currentLink = displayRoot !== currentProjectRoot ? (worktreeOwner(currentProjectRoot) || {}).link : null;
    const running = roomRunningLookup(summaries, currentProjectRoot);
    const idsByProject = new Map();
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
            worktree_links: cp.worktree_links || [],
            rooms: cpRooms.filter(function (room) {
              return (room.project_root || cp.project_root) !== currentProjectRoot;
            }).map(function (room) {
              return withSummary(summaries, room.project_root || cp.project_root, room);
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
      const roomRoot = r.project_root || currentProjectRoot;
      const root = roomRoot === currentProjectRoot ? displayRoot : roomRoot;
      if (!groups[root]) {
        groups[root] = {
          project_root: root,
          name: getProjectName(root),
          rooms: []
        };
      }
      if (!idsByProject.has(root)) idsByProject.set(root, new Set(groups[root].rooms.map(room => room.id)));
      const ids = idsByProject.get(root);
      if (ids.has(r.id)) continue;
      ids.add(r.id);
      const shown = root === roomRoot ? withSummary(summaries, root, r)
        : Object.assign({}, withSummary(summaries, roomRoot, r), { project_root: roomRoot, worktree: currentLink || r.worktree });
      groups[root].rooms.push(shown);
    }

    const currentRunning = Boolean((summaries.get(common.normalizePath(currentProjectRoot || "")) || {}).running);

    const groupKeys = Object.keys(groups);
    for (let g = 0; g < groupKeys.length; g++) {
      const root = groupKeys[g];
      const group = groups[root];
      if (root === currentProjectRoot) {
        group.test_enabled = safeState.test_enabled === true;
        group.assertion_judge_enabled = safeState.assertion_judge_enabled === true;
      }
      group.runningRoomIds = new Set(group.rooms.filter(room => running(room.project_root || root, room)).map(room => room.id));
      const hasRunningRoom = group.runningRoomIds.size > 0;
      group.groupRunning = Boolean(group.running) || hasRunningRoom || (root === currentProjectRoot && currentRunning);
      group.visible = group.computer
        ? Boolean(rooms._isComputerOpen() || root === currentProjectRoot || group.groupRunning
          || group.rooms.some(function (room) { return Boolean(rooms._roomSignal(room.project_root || root, room, null, null)); }))
        : Boolean(group.rooms.length > 0 || root === displayRoot || group.error);
    }
    return { groups: groups, groupKeys: groupKeys, currentProjectRoot: currentProjectRoot, displayRoot: displayRoot };
  }

  function folderRoomIds(root) {
    const built = buildProjectGroups(common.getCurrentState());
    const ids = new Set();
    built.groupKeys.forEach(function (key) {
      built.groups[key].rooms.forEach(function (room) {
        if ((room.project_root || key) === root) ids.add(room.id);
      });
    });
    return Array.from(ids);
  }

  function syncUnreadToggle(groups, groupKeys, currentProjectRoot, activeId) {
    const signals = [];
    groupKeys.forEach(function (root) {
      if (!groups[root]) return;
      (groups[root].rooms || []).forEach(function (room) {
        const roomRoot = room.project_root || root;
        if (rooms._isRoomArchived(common.getCurrentState(), roomRoot, room, currentProjectRoot)) return;
        const signal = rooms._roomSignal(roomRoot, room, currentProjectRoot, activeId);
        if (signal) signals.push(signal);
      });
    });
    common.setLeftPanelUnread(rooms._highestSignal(signals));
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
    const cardContext = rooms._roomCardContext(state);
    cardContext.summaries = projectSummaries(state);
    const runsByProject = cardContext.cliByProject;
    const built = buildProjectGroups(state, cardContext.summaries);

    if (currentProjectRoot) {
      lastRoomsByProject[currentProjectRoot] = activeRooms
        .filter(function (r) { return (r.project_root || currentProjectRoot) === currentProjectRoot; })
        .map(function (r) {
          return Object.assign({}, r, {
            running: built.groups[built.displayRoot].runningRoomIds.has(r.id)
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
      const cliRuns = new Map(runsByProject.get(common.normalizePath(root)));
      group.rooms.forEach(function (room) {
        if (room.project_root && room.project_root !== root) {
          const runs = rooms._cliRunsForRoom(cardContext, room.project_root, room.id);
          if (runs) cliRuns.set(room.id, runs);
        }
      });
      roomEntries.hiddenIds = [];
      const orderedRooms = group.rooms.filter(function (room) { return room.hub; })
        .concat(group.rooms.filter(function (room) { return !room.hub; }));
      for (let i = 0; i < orderedRooms.length; i++) {
        const room = orderedRooms[i];
        const roomRoot = room.project_root || root;
        const roomRuns = cliRuns.get(room.id);
        if (!showArchived && !(roomRoot === currentProjectRoot && room.id === activeId) && !roomRuns &&
            rooms._isRoomArchived(state, roomRoot, room, currentProjectRoot)) {
          roomEntries.hiddenIds.push(room.id);
          continue;
        }
        const roomRunning = group.runningRoomIds.has(room.id);
        const row = rooms._updateRoomCard(oldRooms.get(room.id), state, roomRoot, room, roomRunning,
          currentProjectRoot, activeId, roomEntries, group.computer === true, cardContext);
        roomEntries[roomEntries.length - 1].root = roomRoot;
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
  rooms._folderRoomIds = folderRoomIds;
  rooms._forgetRoom = forgetRoom;
  rooms._getCachedProjectChats = function () { return cachedProjectChats; };
  rooms._roomBlockReason = roomBlockReason;
  rooms.closeAllRoomMenus = closeAllRoomMenus;
  rooms.toggleRoomMenu = toggleRoomMenu;
  rooms.refreshProjectChats = refreshProjectChats;
  rooms.refreshConnectedProjectChats = refreshConnectedProjectChats;
  rooms.renderRoomList = renderRoomList;
  rooms.hasVisibleProjects = function () { return projectsShown; };
  rooms.configureProjectsShown = function (onChange) { projectsShownChanged = onChange; };
  rooms.configureWorktrees = function (hooks) { worktreeHooks = hooks || {}; };
  rooms.openWorktree = function (root) { if (worktreeHooks.open) worktreeHooks.open(root); };
  rooms.canOpenWorktree = function () { return Boolean(worktreeHooks.open); };
  rooms.projectChats = function () { return cachedProjectChats; };
  rooms.isComputerProject = function (root) {
    return Boolean(root) && (cachedProjectChats || []).some(function (cp) {
      return cp && cp.computer === true && cp.project_root === root;
    });
  };
})();
