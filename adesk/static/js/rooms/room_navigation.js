(function () {
  "use strict";

  const { common, texts, rooms, web } = window.ADesk;

  const cache = rooms.roomViewCache;
  let selecting = false;
  let pending = null;
  let next = null;
  let promise = null;

  function highlight() {
    if (common.getCurrentState()) rooms.renderRoomList(common.getCurrentState());
  }

  function handleSelectProjectChat(projectRoot, roomId) {
    if (selecting) {
      next = { projectRoot: projectRoot, roomId: roomId };
      pending = next;
      highlight();
      return promise;
    }
    const initial = cache.confirmed();
    if (initial && roomId === initial.active_room_id && projectRoot === common.projectRoot(initial)) return Promise.resolve();
    selecting = true;
    pending = { projectRoot: projectRoot, roomId: roomId };
    highlight();
    promise = (async function () {
      let target = pending;
      try {
        while (target) {
          const prevRoot = common.projectRoot(cache.confirmed());
          rooms._chatHooks.saveCurrentDraft();
          try {
            await rooms._chatHooks.waitRecipientSaves();
            const temporary = !next && cache.preview(cache.confirmed(), target.projectRoot, target.roomId);
            if (temporary) common.renderUI(temporary, { temporary: true });
            const adapter = window.pywebview && window.pywebview.api;
            const res = (adapter && typeof adapter.select_project_chat === "function")
              ? await common.invokeBridge("select_project_chat", { project_root: target.projectRoot, room_id: target.roomId })
              : await common.invokeBridge("select_room", target.roomId);
            if (!res || !res.ok) throw new Error((res && res.error) || texts.rooms.selectFailed);
            const state = res.state || await common.invokeBridge("get_state");
            cache.remember(state);
            const confirmed = cache.confirmed();
            if (!next || (next.projectRoot === common.projectRoot(confirmed) && next.roomId === confirmed.active_room_id)) {
              pending = null;
              const current = common.getCurrentState();
              const sameVersion = current && (confirmed.publish_seq != null
                ? confirmed.publish_seq === current.publish_seq
                : confirmed.revision != null && confirmed.revision === current.revision);
              const alreadyRendered = !temporary && res.state && current && sameVersion && common.projectRoot(confirmed) === common.projectRoot(current) &&
                confirmed.active_room_id === current.active_room_id;
              if (alreadyRendered) highlight();
              else common.renderUI(confirmed);
              if (!temporary && !cache.isStale(state)) rooms._chatHooks.restoreDraft(common.projectRoot(confirmed), confirmed.active_room_id);
            }
            const nextRoot = common.projectRoot(confirmed);
            if (nextRoot !== prevRoot && adapter && typeof adapter.list_project_chats === "function") {
              await rooms.refreshProjectChats(nextRoot ? [nextRoot] : null);
            }
          } catch (err) {
            pending = next;
            const confirmed = cache.confirmed();
            if (!next || (next.projectRoot === common.projectRoot(confirmed) && next.roomId === confirmed.active_room_id)) {
              common.renderUI(confirmed);
            }
            common.showInputError(err);
          }
          target = null;
          while (next) {
            const candidate = next;
            next = null;
            const confirmed = cache.confirmed();
            if (!confirmed || candidate.roomId !== confirmed.active_room_id || candidate.projectRoot !== common.projectRoot(confirmed)) {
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
        promise = null;
        highlight();
      }
    })();
    return promise;
  }

  function applyState(state) {
    if (rooms.roomViewCache.isStale(state)) return;
    const pending = rooms.getPendingChatSelection();
    if (pending && (pending.projectRoot !== common.projectRoot(state) ||
        pending.roomId !== state.active_room_id)) {
      rooms.roomViewCache.remember(state);
      return;
    }
    const prevRoot = common.projectRoot();
    const nextRoot = common.projectRoot(state);
    if (prevRoot !== nextRoot && web.artifactPreview) web.artifactPreview.reset(false);
    common.renderUI(state);
    if (prevRoot !== nextRoot && web.artifactPreview) web.updateWebWorkspaceLayout();
    if (prevRoot !== nextRoot) rooms.refreshConnectedProjectChats(nextRoot ? [nextRoot] : null);
  }

  rooms.configureChat = function (hooks) { rooms._chatHooks = hooks; };
  rooms.applyState = applyState;
  rooms.getPendingChatSelection = function () { return pending; };
  rooms.handleSelectProjectChat = handleSelectProjectChat;
})();
