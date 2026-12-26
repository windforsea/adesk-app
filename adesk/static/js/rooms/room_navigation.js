(function () {
  "use strict";

  const { common, texts, rooms, web } = window.ADesk;

  const cache = rooms.roomViewCache;
  let selecting = false;
  let pending = null;
  let next = null;
  let promise = null;
  let eventProjectRefresh = null;

  function isConfirmedTarget(target) {
    const confirmed = cache.confirmed();
    return Boolean(confirmed) && target.roomId === confirmed.active_room_id && target.projectRoot === common.projectRoot(confirmed);
  }

  function highlight() {
    if (common.getCurrentState()) rooms.renderRoomList(common.getCurrentState());
  }

  function renderWithProjectReset(state, options) {
    const prevRoot = common.projectRoot();
    const nextRoot = common.projectRoot(state);
    const changed = prevRoot !== nextRoot;
    if (changed && web.artifactPreview) web.artifactPreview.reset(false);
    common.renderUI(state, changed ? undefined : options);
    if (changed && web.artifactPreview) web.updateWebWorkspaceLayout();
    return changed;
  }

  function handleSelectProjectChat(projectRoot, roomId) {
    const selected = selectProjectChat(projectRoot, roomId);
    if (!common.isNarrowRemote()) return selected;
    return selected.then(function () { common.setPanelCollapsed("left", true); });
  }

  function selectProjectChat(projectRoot, roomId) {
    if (selecting) {
      next = { projectRoot: projectRoot, roomId: roomId };
      pending = next;
      highlight();
      return promise;
    }
    if (isConfirmedTarget({ projectRoot: projectRoot, roomId: roomId })) return Promise.resolve();
    selecting = true;
    pending = { projectRoot: projectRoot, roomId: roomId };
    highlight();
    promise = (async function () {
      let target = pending;
      try {
        while (target) {
          eventProjectRefresh = null;
          const prevRoot = common.projectRoot(cache.confirmed());
          rooms._chatHooks.saveCurrentDraft();
          try {
            await rooms._chatHooks.waitRecipientSaves();
            const temporary = !next && cache.preview(cache.confirmed(), target.projectRoot, target.roomId);
            if (temporary) renderWithProjectReset(temporary, { temporary: true });
            const adapter = window.pywebview && window.pywebview.api;
            const res = (adapter && typeof adapter.select_project_chat === "function")
              ? await common.invokeBridge("select_project_chat", { project_root: target.projectRoot, room_id: target.roomId })
              : await common.invokeBridge("select_room", target.roomId);
            if (!res || !res.ok) throw new Error((res && res.error) || texts.rooms.selectFailed);
            const state = res.state || await common.invokeBridge("get_state");
            cache.remember(state);
            const confirmed = cache.confirmed();
            if (!next || isConfirmedTarget(next)) {
              pending = null;
              const current = common.getCurrentState();
              const sameVersion = current && (confirmed.publish_seq != null
                ? confirmed.publish_seq === current.publish_seq
                : confirmed.revision != null && confirmed.revision === current.revision);
              const alreadyRendered = !temporary && res.state && current && sameVersion && common.projectRoot(confirmed) === common.projectRoot(current) &&
                confirmed.active_room_id === current.active_room_id;
              if (alreadyRendered) highlight();
              else renderWithProjectReset(confirmed);
            }
            const nextRoot = common.projectRoot(confirmed);
            if (nextRoot !== prevRoot && adapter && typeof adapter.list_project_chats === "function") {
              await (eventProjectRefresh?.root === nextRoot
                ? eventProjectRefresh.pending : rooms.refreshProjectChats(nextRoot ? [nextRoot] : null));
            }
          } catch (err) {
            pending = next;
            const confirmed = cache.confirmed();
            if (!next || isConfirmedTarget(next)) {
              renderWithProjectReset(confirmed);
            }
            common.showInputError(err);
          }
          target = null;
          while (next) {
            const candidate = next;
            next = null;
            if (!isConfirmedTarget(candidate)) {
              target = candidate;
              pending = candidate;
              highlight();
              break;
            }
          }
        }
      } finally {
        pending = null;
        next = null;
        selecting = false;
        eventProjectRefresh = null;
        promise = null;
        highlight();
      }
    })();
    return promise;
  }

  function applyState(state, options) {
    if (rooms.roomViewCache.isStale(state)) return;
    const pending = rooms.getPendingChatSelection();
    if (pending && (pending.projectRoot !== common.projectRoot(state) ||
        pending.roomId !== state.active_room_id)) {
      rooms.roomViewCache.remember(state);
      return;
    }
    const nextRoot = common.projectRoot(state);
    const changed = renderWithProjectReset(state, options);
    if (changed) {
      const refresh = rooms.refreshConnectedProjectChats(nextRoot ? [nextRoot] : null);
      if (selecting && refresh) eventProjectRefresh = { root: nextRoot, pending: refresh };
    }
  }

  rooms.configureChat = function (hooks) { rooms._chatHooks = hooks; };
  rooms.applyState = applyState;
  rooms.getPendingChatSelection = function () { return pending; };
  rooms.handleSelectProjectChat = handleSelectProjectChat;
})();
