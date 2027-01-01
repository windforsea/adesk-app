(function () {
  "use strict";

  const { common, texts, git } = window.ADesk;
  const T = texts.worktrees;

  function sourcePayload(view) {
    const pick = view.pick;
    if (view.kind === "local") return pick.branch ? { kind: "local", branch: pick.branch } : null;
    if (view.kind === "worktree") return pick.path ? { kind: "worktree", path: pick.path } : null;
    if (view.kind === "remote" && pick.remote && pick.ref) return { kind: "remote", remote: pick.remote, ref: pick.ref };
    if (view.kind === "remote") return pick.remote && pick.branch ? { kind: "remote", remote: pick.remote, branch: pick.branch } : null;
    if (view.kind === "github") return pick.remote && pick.number ? { kind: "github", remote: pick.remote, number: pick.number } : null;
    return null;
  }

  function targetPayload(view) {
    const value = view.target.input.value;
    if (!value) return null;
    const parts = value.split("\n");
    return { path: parts[0], branch: parts[1] };
  }

  function createPayload(view) {
    const payload = { source: sourcePayload(view), commit: view.prepared.commit };
    if (view.kind !== "worktree") {
      const branch = view.branch.input.value.trim();
      if (!branch) throw new Error(T.branchRequired);
      payload.branch = branch;
    }
    if (view.mode === "reuse") return payload;
    payload.target = targetPayload(view);
    if (view.kind !== "worktree") {
      const path = view.path.input.value.trim();
      if (path) payload.path = path;
      payload.dependencies = Array.from(view.deps.querySelectorAll("input[type=checkbox]:checked")).map(function (node) { return node.value; });
    }
    const title = view.title.input.value.trim();
    if (title) payload.title = title;
    return payload;
  }

  async function openRoom(root, roomId) {
    await git._worktreeHooks.refreshChats();
    if (root && roomId) await git._worktreeHooks.selectRoom(root, roomId);
  }

  async function finishRequestResult(result, ui) {
    const request = result.request;
    const target = request && request.target;
    if (["opened", "started", "failed"].includes(result.status) && target && target.room_id) {
      ui.close();
      try {
        await openRoom(target.project_root, target.room_id);
      } catch (err) {
        common.showInputError(err);
      }
      if (result.status === "failed") common.showInputError(T.requestFailed(request.error || ""));
      return;
    }
    common.showStatus(ui.statusNode, T.requestPhases[result.status] || result.status, result.status !== "opened");
    if (result.status === "expired" || result.status === "cancelled") window.setTimeout(ui.close, 0);
  }

  async function submit(view, startAi, openExisting, ui) {
    if (!ui.live(view) || view.busy || !ui.ready(view)) return;
    let payload;
    try {
      payload = createPayload(view);
      if (openExisting) {
        payload.open_existing = true;
        if (!view.titleEdited) delete payload.title;
      }
      if (view.request && view.fresh) payload.action_id = view.actionId;
    } catch (err) {
      view.advanced.open = true;
      common.showStatus(ui.statusNode, common.errorText(err), true);
      return;
    }
    ui.hideMade(view);
    ui.setBusy(view, true);
    common.showStatus(ui.statusNode, view.mode === "reuse" ? T.reusing : view.kind === "worktree" ? T.linking : T.creating);
    let result;
    try {
      if (view.request) {
        result = await common.invokeBridge("worktree_request_start", {
          project_root: view.request.project_root, room_id: view.request.room_id,
          message_id: view.request.message_id, create: payload, start_ai: startAi === true });
      } else if (view.mode === "reuse") {
        result = await common.invokeBridge("worktree_reuse", Object.assign({ link_id: view.link.link_id }, payload));
      } else {
        result = await common.invokeBridge("worktree_create", Object.assign({ project_root: view.root, action_id: view.actionId }, payload));
      }
    } catch (err) {
      ui.setBusy(view, false);
      view.advanced.open = true;
      if (ui.live(view)) common.showStatus(ui.statusNode, common.errorText(err), true);
      return;
    }
    ui.setBusy(view, false);
    if (!ui.live(view)) return;
    if (result.status === "changed") {
      view.prepared = Object.assign({}, view.prepared, { commit: result.commit, subject: result.subject || "", source: result.source || view.prepared.source });
      ui.renderSummary(view);
      common.showStatus(ui.statusNode, T.changed, true);
      return;
    }
    if (result.status === "exists") {
      common.showStatus(ui.statusNode, "");
      ui.showMade(view, result, startAi);
      return;
    }
    if (view.mode === "reuse") {
      if (result.status !== "reused") {
        common.showStatus(ui.statusNode, result.message || result.status, true);
        return;
      }
      ui.close();
      await git._worktreeHooks.refreshChats();
      if (git.showWorktreeResult) git.showWorktreeResult([T.reuseDone(result.previous_branch, result.link.branch)]);
      return;
    }
    if (view.request && !result.request_phase) {
      await finishRequestResult(result, ui);
      return;
    }
    ui.close();
    const notes = (result.notes || []).slice();
    if ((result.skipped || []).length) notes.push(T.skipped(result.skipped.map(function (item) { return item.name; }).join(", ")));
    if (result.request_phase === "failed") notes.push(T.requestFailed(result.error || ""));
    try {
      await openRoom(result.project_root, result.room_id);
    } catch (err) {
      common.showInputError(err);
    }
    if (notes.length) common.showInputError(notes.join("\n"));
  }

  git.worktreeSubmit = { sourcePayload, targetPayload, createPayload, openRoom, submit };
})();
