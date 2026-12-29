(function () {
  "use strict";

  const { common, texts, rooms, cli, hub } = window.ADesk;

  const TEXTS = texts.roomTree;
  const DEFAULT_ROOM_TITLES = ["새 대화", "New chat"];

  function isDefaultRoomTitle(title) {
    return DEFAULT_ROOM_TITLES.includes(title);
  }

  let timeFormatter;
  let timeOffset;
  function formatRoomTimestamp(shownAt) {
    if (!shownAt) return "";
    const date = new Date(shownAt);
    if (Number.isNaN(date.getTime())) return "";
    const now = new Date();
    const isToday = date.getFullYear() === now.getFullYear() &&
      date.getMonth() === now.getMonth() &&
      date.getDate() === now.getDate();
    if (!isToday) return date.toLocaleDateString();
    const offset = now.getTimezoneOffset();
    if (!timeFormatter || timeOffset !== offset) {
      timeFormatter = new Intl.DateTimeFormat(undefined, { hour: "2-digit", minute: "2-digit" });
      timeOffset = offset;
    }
    return timeFormatter.format(date);
  }

  function roomCliKey(root, roomId) {
    return JSON.stringify([common.normalizePath(root), roomId]);
  }

  function roomCardContext(state) {
    const cliByProject = new Map();
    (state.cli_runs || []).forEach(function (run) {
      if (!run) return;
      const root = common.normalizePath(run.project_root || run.project_id);
      const roomId = run.room_id ?? null;
      if (!cliByProject.has(root)) cliByProject.set(root, new Map());
      const runsByRoom = cliByProject.get(root);
      if (!runsByRoom.has(roomId)) runsByRoom.set(roomId, []);
      runsByRoom.get(roomId).push(run);
    });
    return { quoteCounts: rooms._chatHooks.quoteSelectionCounts(common.getCurrentState() || state), cliByProject };
  }

  function cliRunsForRoom(context, root, roomId) {
    return context.cliByProject.get(common.normalizePath(root))?.get(roomId ?? null);
  }

  function roomCliEntries(runs) {
    const items = [];
    runs.forEach(function (run, idx) {
      const request = cli.cliPanelTree.requestEntry(run, idx);
      const entries = [request].concat(request.children);
      const waves = [run].concat(run.children || []).map(source => source?.wave);
      const delegating = request.children.some((child, i) => !waves[i + 1] && child.status !== cli.cliStatus.STATUS.ENDED);
      items.push(...entries.filter((_, i) => !(delegating && waves[i]?.phase === "delegate")));
    });
    return items;
  }

  const SIGNAL_ORDER = ["failure", "decision", "unread"];
  const DECISION_KINDS = new Set(["question", "boundary", "plan"]);

  function roomUnread(root, room, currentProjectRoot, activeId) {
    if (root === currentProjectRoot && room.id === activeId) return 0;
    return Number.isInteger(room.unread) && room.unread > 0 ? room.unread : 0;
  }

  function roomDecisionKind(room) {
    return room && DECISION_KINDS.has(room.decision) ? room.decision : "";
  }

  function roomSignal(root, room, currentProjectRoot, activeId) {
    if (!room || (root === currentProjectRoot && room.id === activeId)) return "";
    if (room.failure_unseen === true) return "failure";
    if (roomDecisionKind(room)) return "decision";
    if (roomUnread(root, room, currentProjectRoot, activeId) > 0) return "unread";
    return "";
  }

  function highestSignal(signals) {
    for (const kind of SIGNAL_ORDER) {
      if (signals.includes(kind)) return kind;
    }
    return "";
  }

  function roomSignalReason(room, signal) {
    if (signal === "failure") return TEXTS.signalFailure;
    if (signal === "decision") {
      const kind = roomDecisionKind(room);
      if (kind === "question") return TEXTS.signalQuestion;
      if (kind === "boundary") return TEXTS.signalBoundary;
      if (kind === "plan") return TEXTS.signalPlan;
    }
    return "";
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

  function createMenuItem(label, className) {
    const item = document.createElement("button");
    item.type = "button";
    item.className = "menu-item " + className;
    const text = document.createElement("span");
    text.className = "menu-label";
    text.textContent = label;
    item.appendChild(text);
    return item;
  }

  function createRoomMenuItem(room, label, className) {
    const item = createMenuItem(label, className);
    item.setAttribute("data-room-id", room.id);
    return item;
  }

  function createMenuDropdown(className, display) {
    const dropdown = document.createElement("div");
    dropdown.className = "menu room-menu-dropdown" + (className ? " " + className : "");
    dropdown.setAttribute("role", "menu");
    dropdown.style.display = display;
    dropdown.addEventListener("click", function (e) {
      if (e && typeof e.stopPropagation === "function") e.stopPropagation();
    });
    return dropdown;
  }

  function appendMenuAction(dropdown, item, disabled, tooltip, run) {
    item.disabled = disabled;
    if (tooltip) item.setAttribute("data-tooltip", tooltip);
    item.addEventListener("click", function (e) {
      e.stopPropagation();
      dropdown.style.display = "none";
      if (!item.disabled) run();
    });
    dropdown.appendChild(item);
  }

  function appendMenuSeparator(parent) {
    const sep = document.createElement("div");
    sep.className = "menu-sep";
    sep.setAttribute("role", "separator");
    parent.appendChild(sep);
  }

  function appendHubRoomItems(dropdownEl, room, info, running) {
    const t = texts.hub;
    const offline = info.connected ? "" : info.reconnecting ? t.reconnecting : t.disconnected;
    const items = [];
    if (info.role === "host") {
      items.push([t.invite, "btn-hub-invite", offline, function () { hub.openInvite(room.id); }]);
      let rotating = false;
      items.push([t.newCode, "btn-hub-new-code", offline, async function () {
        if (rotating) return;
        rotating = true;
        const scope = common.roomScopeKey();
        const changed = () => rooms.getPendingChatSelection() || common.roomScopeKey() !== scope;
        try {
          if (!(await common.confirmDialog(t.confirmNewCode)) || changed()) return;
          const result = await common.invokeBridge("hub_new_code", room.id);
          if (!changed()) hub.openInvite(room.id, result);
        } catch (err) {
          common.showInputError(err);
        } finally {
          rotating = false;
        }
      }]);
    }
    if (!info.connected) items.push([t.reconnect, "btn-hub-reconnect", "", function () { hubAction("hub_reconnect", room, info); }]);
    items.push(info.role === "host"
      ? [t.closeRoom, "btn-hub-close", running ? t.aiRunning : "", function () { hubAction("hub_stop_host", room, info); }]
      : [t.disconnect, "btn-hub-disconnect", running ? t.aiRunning : "", function () { hubAction("hub_disconnect", room, info); }]);
    items.forEach(function ([label, className, blocked, run]) {
      appendMenuAction(dropdownEl, createRoomMenuItem(room, label, className), Boolean(blocked), blocked, run);
    });
    appendMenuSeparator(dropdownEl);
  }

  function updateRoomCard(previous, state, root, room, roomRunning, currentProjectRoot, activeId, roomEntries, computer, context) {
    const pending = rooms.getPendingChatSelection && rooms.getPendingChatSelection();
    const highlighted = pending
      ? root === pending.projectRoot && room.id === pending.roomId
      : root === currentProjectRoot && room.id === activeId;
    const archived = rooms._isRoomArchived(state, root, room, currentProjectRoot);
    const hubInfo = room.hub ? hubStatus(state, room) : null;
    const otherProject = root !== currentProjectRoot;
    const settings = (otherProject ? null : common.findRoom(common.getCurrentState() || state, room.id)) || room;
    const auto = otherProject ? room.executor_auto === true : common.roomToggle("executor_auto", settings);
    const reset = otherProject ? room.task_session_auto_reset === true : common.roomToggle("task_session_auto_reset", settings);
    const menuSignature = JSON.stringify([computer, archived, hubInfo && hubInfo.role,
      hubInfo && hubInfo.connected, hubInfo && hubInfo.reconnecting, Boolean(hubInfo && roomRunning)]);
    const card = previous ? previous.card : document.createElement("div");
    roomEntries.push({ id: room.id, element: card, pinned: Boolean(hubInfo) });
    if (!previous) {
      card.className = "room-item-card";
      card.setAttribute("role", "button");
      card.setAttribute("tabindex", "0");
      card.setAttribute("data-room-id", room.id);
      card.setAttribute("data-overflow-tooltip-card", "");
      rooms._bindReorder(card, card, roomEntries, room.id, root);
      card.addEventListener("click", function () {
        const selection = rooms.getPendingChatSelection && rooms.getPendingChatSelection();
        const current = common.getCurrentState();
        const selectedRoot = selection ? selection.projectRoot : common.projectRoot(current);
        const selectedRoomId = selection ? selection.roomId : current.active_room_id;
        if (root !== selectedRoot || room.id !== selectedRoomId) rooms.handleSelectProjectChat(root, room.id);
        else if (common.isNarrowRemote()) common.setPanelCollapsed("left", true);
      });
    }
    const parts = previous || createRoomContents(card, room.id);
    if (parts.menuSignature !== menuSignature) {
      updateRoomMenu(parts, root, room, roomRunning, hubInfo, archived, computer);
      parts.menuSignature = menuSignature;
    }
    const badgeSignature = JSON.stringify([hubInfo, settings.split_damaged === true, auto, reset, archived]);
    if (parts.badgeSignature !== badgeSignature) {
      updateRoomBadges(parts, hubInfo, settings.split_damaged === true, auto, reset, archived);
      parts.badgeSignature = badgeSignature;
    }
    updateWorktreeBadge(parts, room.worktree);
    const title = isDefaultRoomTitle(room.title) ? "" : room.title || texts.rooms.defaultRoom;
    if (parts.title.textContent !== title) parts.title.textContent = title;
    const shownAt = room.last_message_at || room.created_at;
    const dateText = formatRoomTimestamp(shownAt);
    if (parts.date.textContent !== dateText) parts.date.textContent = dateText;
    const hubBlocked = hubInfo && hubInfo.connected ? texts.hub.disconnectBeforeDelete : "";
    const archiveBlocked = archived ? "" : hubBlocked || (otherProject ? "" : rooms._roomBlockReason(context.summaries, root, room.id));
    if (parts.archiveButton && parts.archiveBlocked !== archiveBlocked) {
      parts.archiveButton.disabled = Boolean(archiveBlocked);
      if (archiveBlocked) parts.archiveButton.setAttribute("data-tooltip", archiveBlocked);
      else parts.archiveButton.removeAttribute("data-tooltip");
      parts.archiveBlocked = archiveBlocked;
    }
    const signal = roomSignal(root, room, currentProjectRoot, activeId);
    const reason = roomSignalReason(room, signal);
    const reasonLabel = reason ? (title ? title + " · " + reason : reason) : "";
    const titleTip = reason ? reasonLabel : title;
    if (titleTip) {
      if (parts.title.getAttribute("data-overflow-tooltip") !== titleTip) {
        parts.title.setAttribute("data-overflow-tooltip", titleTip);
      }
    } else if (parts.title.getAttribute("data-overflow-tooltip") !== null) {
      parts.title.removeAttribute("data-overflow-tooltip");
    }
    if (reasonLabel) {
      if (card.getAttribute("data-tooltip") !== reasonLabel) card.setAttribute("data-tooltip", reasonLabel);
      if (card.getAttribute("aria-label") !== reasonLabel) card.setAttribute("aria-label", reasonLabel);
    } else {
      if (card.getAttribute("data-tooltip") !== null) card.removeAttribute("data-tooltip");
      if (card.getAttribute("aria-label") !== null) card.removeAttribute("aria-label");
    }
    common.setSignalClasses(card, signal);
    [["active", highlighted], ["is-running", roomRunning], ["is-hub-room", Boolean(hubInfo)], ["reorder-item", !hubInfo]]
      .forEach(function ([name, enabled]) {
        if (card.classList.contains(name) !== enabled) card.classList.toggle(name, enabled);
      });
    const key = roomCliKey(root, room.id);
    const isCurrentRoom = common.normalizePath(root) === common.normalizePath(currentProjectRoot) && room.id === activeId;
    const quoteCount = isCurrentRoom ? 0 : context.quoteCounts[key]?.count || 0;
    if (parts.quoteCount !== quoteCount) {
      if (quoteCount) {
        if (!parts.quote.parentElement) parts.row.insertBefore(parts.quote, parts.dots);
        const tip = TEXTS.quoteCount(quoteCount);
        parts.quote.setAttribute("data-tooltip", tip);
        parts.quote.setAttribute("aria-label", tip);
      } else parts.quote.remove();
      parts.quoteCount = quoteCount;
    }
    cli.fillCollapsedStatusDots(parts.dots, roomCliEntries(cliRunsForRoom(context, root, room.id) || []));
    return parts;
  }

  function createRoomContents(card, roomId) {
    const rowEl = document.createElement("div");
    rowEl.className = "room-item-row";

    const rTitleEl = document.createElement("div");
    rTitleEl.className = "room-item-title";

    const menuBtn = document.createElement("button");
    menuBtn.type = "button";
    menuBtn.className = "btn btn-icon btn-xs btn-room-menu";
    menuBtn.setAttribute("aria-label", TEXTS.roomMenu);
    menuBtn.setAttribute("data-room-id", roomId);
    menuBtn.textContent = "⋮";

    rowEl.appendChild(rTitleEl);
    const quote = document.createElement("span");
    quote.className = "room-quote-mark";
    quote.textContent = "\u2713";
    const dots = document.createElement("span");
    rowEl.appendChild(dots);
    rowEl.appendChild(menuBtn);

    const metaEl = document.createElement("div");
    metaEl.className = "room-item-meta";
    const toggles = document.createElement("span");
    metaEl.appendChild(toggles);
    const date = document.createElement("span");
    metaEl.appendChild(date);

    const activeBar = document.createElement("span");
    activeBar.className = "room-active-bar";
    activeBar.setAttribute("aria-hidden", "true");
    card.appendChild(activeBar);
    card.appendChild(rowEl);
    card.appendChild(metaEl);

    const parts = { card: card, row: rowEl, title: rTitleEl, date: date, quote: quote, dots: dots,
      toggles: toggles, badges: new Map() };
    menuBtn.addEventListener("click", function (e) {
      if (e && typeof e.stopPropagation === "function") e.stopPropagation();
      rooms.toggleRoomMenu(parts.dropdown);
    });

    return parts;
  }

  function updateRoomMenu(parts, root, room, roomRunning, hubInfo, archived, computer) {
    const previous = parts.dropdown;
    const menuDisplay = previous ? previous.style.display : "none";
    const dropdownEl = createMenuDropdown("", menuDisplay);

    const delBtn = createRoomMenuItem(room, TEXTS.delete, "menu-item-danger btn-delete-room");

    if (hubInfo && hubInfo.connected) {
      delBtn.disabled = true;
      delBtn.setAttribute("data-tooltip", texts.hub.disconnectBeforeDelete);
    }

    let archiveBtn = null;
    if (hubInfo) appendHubRoomItems(dropdownEl, room, hubInfo, roomRunning);
    if (!computer) {
      archiveBtn = createRoomMenuItem(room, archived ? TEXTS.unarchive : TEXTS.archive, "btn-archive-room");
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
      appendMenuSeparator(dropdownEl);
    }
    dropdownEl.appendChild(delBtn);
    let deletingRoom = false;
    delBtn.addEventListener("click", async function (e) {
      if (e && typeof e.stopPropagation === "function") e.stopPropagation();
      dropdownEl.style.display = "none";
      if (deletingRoom) return;
      deletingRoom = true;
      try {
        const confirmed = await common.confirmDialog(texts.confirm.deleteRoom);
        if (!confirmed) return;
        let finalRes = await common.invokeBridge("delete_room", room.id, false, root);
        if (finalRes && finalRes.needs_confirmation === true) {
          const count = typeof finalRes.pending_count === "number" ? finalRes.pending_count : 0;
          const runningCount = typeof finalRes.running_count === "number" ? finalRes.running_count : 0;
          const text = finalRes.message || (runningCount > 0
            ? TEXTS.deleteRunning
            : TEXTS.deletePending(count));
          if (!(await common.confirmDialog(text))) return;
          finalRes = await common.invokeBridge("delete_room", room.id, true, root);
        }
        if (!finalRes || finalRes.ok !== true || finalRes.needs_confirmation === true) return;
        await rooms._handleAfterRoomDeleted(root, room.id);
      } catch (err) {
        common.showInputError(err);
      } finally {
        deletingRoom = false;
      }
    });

    if (previous) previous.remove();
    parts.card.appendChild(dropdownEl);
    parts.dropdown = dropdownEl;
    parts.archiveButton = archiveBtn;
    parts.archiveBlocked = undefined;
  }

  function updateRoomBadges(parts, hubInfo, damaged, auto, reset, archived) {
    const states = [["Hub", Boolean(hubInfo)], ["damaged", damaged], ["Auto", auto], ["Reset", reset], ["Keep", archived]];
    let index = 0;
    states.forEach(function ([key, visible]) {
      let badge = parts.badges.get(key);
      if (!visible) {
        if (badge) badge.remove();
        return;
      }
      if (!badge) {
        badge = createRoomBadge(key);
        parts.badges.set(key, badge);
      }
      if (parts.toggles.children[index] !== badge) {
        parts.toggles.insertBefore(badge, parts.toggles.children[index] || null);
      }
      index++;
      if (key === "Hub") {
        const disconnected = !hubInfo.connected;
        if (badge.classList.contains("is-disconnected") !== disconnected) {
          badge.classList.toggle("is-disconnected", disconnected);
        }
        const tip = hubTooltip(hubInfo);
        if (badge.getAttribute("data-tooltip") !== tip) badge.setAttribute("data-tooltip", tip);
      }
    });
  }

  function updateWorktreeBadge(parts, link) {
    const signature = link ? JSON.stringify([link.branch, link.path, link.status, link.missing]) : "";
    if (parts.worktreeSignature === signature) return;
    parts.worktreeSignature = signature;
    if (!link) {
      if (parts.worktreeBadge) parts.worktreeBadge.remove();
      parts.card.classList.remove("is-worktree-room");
      return;
    }
    const badge = parts.worktreeBadge || document.createElement("span");
    badge.className = "room-toggle-badge room-worktree-badge";
    badge.textContent = "\u2442 " + link.branch;
    const words = texts.worktrees;
    badge.setAttribute("data-tooltip", link.missing ? words.folderMissing(link.path)
      : link.status !== "linked" ? words.unlinkedTip(link.path) : words.roomTip(link.branch, link.path));
    badge.classList.toggle("is-unlinked", link.status !== "linked" || link.missing === true);
    parts.worktreeBadge = badge;
    parts.toggles.appendChild(badge);
    parts.card.classList.add("is-worktree-room");
  }

  function createRoomBadge(key) {
    const badge = document.createElement("span");
    badge.className = "room-toggle-badge";
    if (key === "damaged") {
      badge.setAttribute("role", "img");
      badge.setAttribute("aria-label", TEXTS.splitDamagedHint);
      badge.setAttribute("data-tooltip", TEXTS.splitDamagedHint);
      badge.appendChild(common.icon("folder-slash", { size: 12 }));
    } else {
      badge.textContent = key;
      if (key === "Hub") badge.classList.add("hub-badge");
      if (key === "Auto") badge.setAttribute("data-tooltip", TEXTS.autoHint);
      if (key === "Keep") badge.setAttribute("data-tooltip", TEXTS.archivedHint);
    }
    return badge;
  }

  rooms._roomCardContext = roomCardContext;
  rooms._createMenuItem = createMenuItem;
  rooms._appendMenuSeparator = appendMenuSeparator;
  rooms._appendMenuAction = appendMenuAction;
  rooms._createMenuDropdown = createMenuDropdown;
  rooms._cliRunsForRoom = cliRunsForRoom;
  rooms._roomCliEntries = roomCliEntries;
  rooms._updateRoomCard = updateRoomCard;
  rooms._roomSignal = roomSignal;
  rooms._highestSignal = highestSignal;
  rooms.isDefaultRoomTitle = isDefaultRoomTitle;
})();
