(function () {
  "use strict";

  const { common, texts, rooms, cli, hub } = window.ADesk;

  const TEXTS = texts.roomTree;
  const DEFAULT_ROOM_TITLES = ["새 대화", "New chat"];

  function isDefaultRoomTitle(title) {
    return DEFAULT_ROOM_TITLES.includes(title);
  }

  function roomCliKey(root, roomId) {
    return JSON.stringify([common.normalizePath(root), roomId]);
  }

  function roomCardContext(state) {
    const cliByRoom = new Map();
    (state.cli_runs || []).forEach(function (run) {
      if (!run) return;
      const key = roomCliKey(run.project_root || run.project_id, run.room_id);
      if (!cliByRoom.has(key)) cliByRoom.set(key, []);
      cliByRoom.get(key).push(run);
    });
    return { quoteCounts: rooms._chatHooks.quoteSelectionCounts(common.getCurrentState() || state), cliByRoom: cliByRoom };
  }

  function roomCliEntries(runs) {
    const items = [];
    runs.forEach(function (run, idx) {
      const request = cli.cliPanelTree.requestEntry(run, idx);
      items.push(request);
      request.children.forEach(function (child) { items.push(child); });
    });
    return items;
  }

  function roomUnread(root, room, currentProjectRoot, activeId) {
    if (root === currentProjectRoot && room.id === activeId) return 0;
    return Number.isInteger(room.unread) && room.unread > 0 ? room.unread : 0;
  }

  function hubStatus(state, room) {
    const value = common.hubLive(state, room.id);
    const live = "connected" in value ? value : null;
    return {
      role: room.hub.role,
      base: room.hub.base,
      connected: live ? live.connected === true : room.hub.connected === true,
      participants: live ? (live.participants || []).filter(function (member) { return member && member.online; }).length
        : room.hub.participants || 0,
      path: live ? live.path : "",
      reconnecting: Boolean(live && live.reconnecting)
    };
  }

  function hubTooltip(info) {
    const t = texts.hub;
    if (!info.connected) return info.reconnecting ? t.reconnecting : t.disconnected;
    const parts = [info.role === "host" ? t.host : t.client, t.participants(info.participants)];
    if (info.path === "direct") parts.push(t.direct);
    if (info.path === "relay") parts.push(t.relay);
    if (info.base) parts.push(t.base(info.base));
    return parts.join(" · ");
  }

  function hubAction(name, room, info) {
    return common.invokeBridge(name, room.id).then(function (res) {
      if (res && res.warning) common.showInputError(res.warning);
    }).catch(function (err) {
      if (name === "hub_reconnect" && info.role === "client" && err.result) {
        hub.openConnect({ roomId: room.id, error: err.message });
      } else common.showInputError(err);
    });
  }

  function appendHubRoomItems(dropdownEl, room, info, running) {
    const t = texts.hub;
    const offline = info.connected ? "" : info.reconnecting ? t.reconnecting : t.disconnected;
    const items = [];
    if (info.role === "host") {
      items.push([t.invite, "btn-hub-invite", offline, function () { hub.openInvite(room.id); }]);
      items.push([t.newCode, "btn-hub-new-code", offline, function () {
        if (!window.confirm(t.confirmNewCode)) return;
        common.invokeBridge("hub_new_code", room.id).then(function () { hub.openInvite(room.id); }).catch(common.showInputError);
      }]);
    }
    if (!info.connected) items.push([t.reconnect, "btn-hub-reconnect", "", function () { hubAction("hub_reconnect", room, info); }]);
    items.push(info.role === "host"
      ? [t.closeRoom, "btn-hub-close", running ? t.aiRunning : "", function () { hubAction("hub_stop_host", room, info); }]
      : [t.disconnect, "btn-hub-disconnect", running ? t.aiRunning : "", function () { hubAction("hub_disconnect", room, info); }]);
    items.forEach(function ([label, className, blocked, run]) {
      const item = document.createElement("button");
      item.type = "button";
      item.className = "menu-item " + className;
      item.setAttribute("data-room-id", room.id);
      const text = document.createElement("span");
      text.className = "menu-label";
      text.textContent = label;
      item.appendChild(text);
      if (blocked) {
        item.disabled = true;
        item.setAttribute("data-tooltip", blocked);
      }
      item.addEventListener("click", function (e) {
        e.stopPropagation();
        dropdownEl.style.display = "none";
        if (!item.disabled) run();
      });
      dropdownEl.appendChild(item);
    });
    const sep = document.createElement("div");
    sep.className = "menu-sep";
    sep.setAttribute("role", "separator");
    dropdownEl.appendChild(sep);
  }

  function createRoomCard(state, root, room, roomRunning, currentProjectRoot, activeId, roomEntries, computer, context) {
    const card = document.createElement("div");
    const pending = typeof rooms.getPendingChatSelection === "function" ? rooms.getPendingChatSelection() : null;
    const isHighlighted = pending
      ? (root === pending.projectRoot && room.id === pending.roomId)
      : (root === currentProjectRoot && room.id === activeId);
    card.className = "room-item-card" + (isHighlighted ? " active" : "");
    if (roomRunning) card.classList.add("is-running");
    card.setAttribute("role", "button");
    card.setAttribute("tabindex", "0");
    card.setAttribute("data-room-id", room.id);
    const hubInfo = room.hub ? hubStatus(state, room) : null;
    if (hubInfo) card.classList.add("is-hub-room");
    roomEntries.push({ id: room.id, element: card, pinned: Boolean(hubInfo) });
    rooms._bindReorder(card, card, roomEntries, room.id, root);

    const rowEl = document.createElement("div");
    rowEl.className = "room-item-row";

    const rTitleEl = document.createElement("div");
    rTitleEl.className = "room-item-title";
    rTitleEl.textContent = isDefaultRoomTitle(room.title) ? "" : room.title || texts.rooms.defaultRoom;

    const menuBtn = document.createElement("button");
    menuBtn.type = "button";
    menuBtn.className = "btn btn-icon btn-xs btn-room-menu";
    menuBtn.setAttribute("aria-label", TEXTS.roomMenu);
    menuBtn.setAttribute("data-room-id", room.id);
    menuBtn.textContent = "⋮";

    const dropdownEl = document.createElement("div");
    dropdownEl.className = "menu room-menu-dropdown";
    dropdownEl.setAttribute("role", "menu");
    dropdownEl.style.display = "none";
    dropdownEl.addEventListener("click", function (e) {
      if (e && typeof e.stopPropagation === "function") e.stopPropagation();
    });

    const delBtn = document.createElement("button");
    delBtn.type = "button";
    delBtn.className = "menu-item menu-item-danger btn-delete-room";
    delBtn.setAttribute("data-room-id", room.id);
    const delLabel = document.createElement("span");
    delLabel.className = "menu-label";
    delLabel.textContent = TEXTS.delete;
    delBtn.appendChild(delLabel);

    const otherProject = root !== currentProjectRoot;
    const hubBlocked = hubInfo && hubInfo.connected ? texts.hub.disconnectBeforeDelete : "";
    const blocked = hubBlocked || (otherProject ? "" : rooms.deletionBlockReason(state, room.id, { allowInactiveProposals: true }));
    if (blocked) {
      delBtn.disabled = true;
      delBtn.setAttribute("data-tooltip", blocked);
    }

    const archived = rooms._isRoomArchived(state, root, room, currentProjectRoot);
    if (hubInfo) appendHubRoomItems(dropdownEl, room, hubInfo, roomRunning);
    if (!computer) {
      const archiveBtn = document.createElement("button");
      archiveBtn.type = "button";
      archiveBtn.className = "menu-item btn-archive-room";
      archiveBtn.setAttribute("data-room-id", room.id);
      const archiveLabel = document.createElement("span");
      archiveLabel.className = "menu-label";
      archiveLabel.textContent = archived ? TEXTS.unarchive : TEXTS.archive;
      archiveBtn.appendChild(archiveLabel);
      const archiveBlocked = archived ? "" : hubBlocked || (otherProject ? "" : rooms._roomBlockReason(state, root, room.id));
      if (archiveBlocked) {
        archiveBtn.disabled = true;
        archiveBtn.setAttribute("data-tooltip", archiveBlocked);
      }
      archiveBtn.addEventListener("click", async function (e) {
        if (e && typeof e.stopPropagation === "function") e.stopPropagation();
        dropdownEl.style.display = "none";
        if (archiveBtn.disabled) return;
        try {
          await common.invokeBridge("set_room_archived", room.id, !archived, root);
          const updated = await common.invokeBridge("get_state");
          if (updated) rooms.applyState(updated);
          await rooms.refreshProjectChats();
          const current = common.getCurrentState();
          if (archived || rooms.getPendingChatSelection() || !current ||
            common.projectRoot(current) !== root || current.active_room_id !== room.id) return;
          const next = (current.rooms || []).find(function (r) {
            return r && r.id !== room.id && !r.deleted_at && r.archived !== true && (r.project_root || root) === root;
          });
          if (next) await rooms.handleSelectProjectChat(root, next.id);
        } catch (err) {
          common.showInputError(err);
        }
      });
      dropdownEl.appendChild(archiveBtn);
      const roomSep = document.createElement("div");
      roomSep.className = "menu-sep";
      roomSep.setAttribute("role", "separator");
      dropdownEl.appendChild(roomSep);
    }
    dropdownEl.appendChild(delBtn);
    rowEl.appendChild(rTitleEl);
    const isCurrentRoom = common.normalizePath(root) === common.normalizePath(currentProjectRoot) && room.id === activeId;
    const byRoom = context.quoteCounts && context.quoteCounts.byRoom;
    const quoteCount = isCurrentRoom ? 0
      : byRoom ? ((byRoom[roomCliKey(root, room.id)] && byRoom[roomCliKey(root, room.id)].count) || 0)
      : (root === currentProjectRoot ? context.quoteCounts[room.id] || 0 : 0);
    if (quoteCount) {
      const mark = document.createElement("span");
      mark.className = "room-quote-mark";
      mark.textContent = "✓";
      mark.setAttribute("data-tooltip", TEXTS.quoteCount(quoteCount));
      mark.setAttribute("aria-label", mark.getAttribute("data-tooltip"));
      rowEl.appendChild(mark);
    }
    const unread = roomUnread(root, room, currentProjectRoot, activeId);
    if (unread) {
      card.classList.add("has-unread");
      common.markSignalPhase(card);
    }
    rowEl.appendChild(cli.fillCollapsedStatusDots(document.createElement("span"),
      roomCliEntries(context.cliByRoom.get(roomCliKey(root, room.id)) || [])));
    rowEl.appendChild(menuBtn);

    const metaEl = document.createElement("div");
    metaEl.className = "room-item-meta";
    const shownAt = room.last_message_at || room.created_at;
    const timeStr = shownAt ? new Date(shownAt).toLocaleDateString() : "";
    const toggles = document.createElement("span");
    if (hubInfo) {
      const hubBadge = document.createElement("span");
      hubBadge.className = "room-toggle-badge hub-badge" + (hubInfo.connected ? "" : " is-disconnected");
      hubBadge.textContent = "Hub";
      hubBadge.setAttribute("data-tooltip", hubTooltip(hubInfo));
      toggles.appendChild(hubBadge);
    }
    const stateRoom = root === currentProjectRoot
      ? common.findRoom(common.getCurrentState() || state, room.id) : null;
    [["executor_auto", "Auto"], ["task_session_auto_reset", "Reset"]].forEach(function (entry) {
      const enabled = root === currentProjectRoot
        ? common.roomToggle(entry[0], stateRoom || room) : room[entry[0]] === true;
      if (!enabled) return;
      const badge = document.createElement("span");
      badge.className = "room-toggle-badge";
      badge.textContent = entry[1];
      if (entry[0] === "executor_auto") badge.setAttribute("data-tooltip", TEXTS.autoHint);
      toggles.appendChild(badge);
    });
    if (archived) {
      const keep = document.createElement("span");
      keep.className = "room-toggle-badge";
      keep.textContent = "Keep";
      keep.setAttribute("data-tooltip", TEXTS.archivedHint);
      toggles.appendChild(keep);
    }
    metaEl.appendChild(toggles);
    const date = document.createElement("span");
    date.textContent = timeStr;
    metaEl.appendChild(date);

    card.appendChild(rowEl);
    card.appendChild(metaEl);
    card.appendChild(dropdownEl);

    menuBtn.addEventListener("click", function (e) {
      if (e && typeof e.stopPropagation === "function") e.stopPropagation();
      const isOpen = dropdownEl.style.display !== "none";
      rooms.closeAllRoomMenus();
      if (!isOpen) {
        dropdownEl.style.display = "block";
      }
    });

    delBtn.addEventListener("click", function (e) {
      if (e && typeof e.stopPropagation === "function") e.stopPropagation();
      dropdownEl.style.display = "none";
      const confirmed = window.confirm(texts.confirm.deleteRoom);
      if (!confirmed) return;
      common.invokeBridge("delete_room", room.id, false, root).then(function (res) {
        if (!res || res.needs_confirmation !== true) return res;
        const count = typeof res.pending_count === "number" ? res.pending_count : 0;
        const runningCount = typeof res.running_count === "number" ? res.running_count : 0;
        const text = res.message || (runningCount > 0
          ? TEXTS.deleteRunning
          : TEXTS.deletePending(count));
        if (!window.confirm(text)) return null;
        return common.invokeBridge("delete_room", room.id, true, root);
      }).then(function (finalRes) {
        if (!finalRes || finalRes.ok !== true || finalRes.needs_confirmation === true) return;
        return rooms._handleAfterRoomDeleted(root, room.id);
      }).catch(common.showInputError);
    });

    card.addEventListener("click", function () {
      const pending = typeof rooms.getPendingChatSelection === "function" ? rooms.getPendingChatSelection() : null;
      const selectedRoot = pending ? pending.projectRoot : currentProjectRoot;
      const selectedRoomId = pending ? pending.roomId : common.getCurrentState().active_room_id;
      if (root !== selectedRoot || room.id !== selectedRoomId) {
        rooms.handleSelectProjectChat(root, room.id);
      }
    });
    return card;
  }

  rooms._roomCardContext = roomCardContext;
  rooms._roomCliKey = roomCliKey;
  rooms._roomCliEntries = roomCliEntries;
  rooms._createRoomCard = createRoomCard;
  rooms._roomUnread = roomUnread;
  rooms.isDefaultRoomTitle = isDefaultRoomTitle;
})();
