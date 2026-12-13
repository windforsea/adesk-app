(function () {
  "use strict";

  const { common, texts, git } = window.ADesk;
  const T = texts.worktrees;
  let panelBusy = false;
  let panelResult = null;
  let panelKey = null;

  function el(id) { return document.getElementById(id); }

  function errorText(err) {
    return err && err.message ? err.message : String(err || "");
  }

  function findLink(root) {
    if (!root) return null;
    for (const cp of git._worktreeHooks.projectChats() || []) {
      const link = (cp && cp.worktree_links || []).find(function (item) { return item.worktree_root === root; });
      if (link) return { owner: cp, link: link };
    }
    return null;
  }

  function ownerRoom(owner) {
    const roomsList = (owner.rooms || []).filter(function (room) { return !room.worktree && !room.deleted_at; });
    return (roomsList.find(function (room) { return !room.hub; }) || roomsList[0] || {}).id;
  }

  async function runPanel(action, operation) {
    if (panelBusy) return;
    const root = common.projectRoot();
    panelBusy = true;
    panelResult = null;
    renderPanel();
    try {
      const lines = await operation();
      if (lines) panelResult = Object.assign({ root: root, action: action }, lines);
    } catch (err) {
      panelResult = { root: root, action: action, lines: [errorText(err)], error: true };
    } finally {
      panelBusy = false;
      try {
        await git._worktreeHooks.refreshChats();
      } catch (err) {
        common.showInputError(err);
      }
      if (git.refreshGitPush) git.refreshGitPush(false);
      renderPanel();
    }
  }

  function short(commit) { return String(commit || "").slice(0, 7); }

  function merge(found, direction) {
    return runPanel(direction, async function () {
      const linkId = found.link.link_id;
      const preview = await common.invokeBridge("worktree_merge", { link_id: linkId, direction: direction });
      if (preview.problem) return { lines: [T.mergeProblem(preview.target.path)], files: preview.target_files || [], error: true };
      if (preview.contained) return { lines: [T.mergeContained] };
      const sourceFiles = (preview.source_files || []).slice(0, 20);
      const sourceCount = preview.source_file_count || sourceFiles.length;
      const sourceNote = sourceFiles.length ? T.mergeSourceFiles(sourceCount, sourceFiles) : "";
      const text = T.mergePreview(preview.source.branch, preview.source.path, short(preview.source.commit),
        preview.source.subject || "", preview.target.branch, preview.target.path, short(preview.target.commit))
        + "\n" + T.localOnly + sourceNote + T.mergeConfirm;
      if (!(await common.confirmDialog(text))) return null;
      const result = await common.invokeBridge("worktree_merge", { link_id: linkId, direction: direction, confirm: true,
        source_commit: preview.source.commit, target_commit: preview.target.commit });
      if (result.status === "merged") return { lines: [T.mergeDone(result.target.branch, short(result.commit))] };
      if (result.status === "current") return { lines: [T.mergeCurrent(result.target.branch)] };
      if (result.status === "dirty") return { lines: [result.message || T.mergeProblem(preview.target.path)], files: result.files || [], error: true };
      if (result.status === "conflict") return { lines: [T.mergeConflict(result.target.branch)], files: result.files || [], error: true };
      return { lines: [result.message || T.changed], error: true };
    });
  }

  function unlink(found) {
    return runPanel("unlink", async function () {
      if (!(await common.confirmDialog(T.unlinkConfirm))) return null;
      await common.invokeBridge("worktree_unlink", { link_id: found.link.link_id });
      return null;
    });
  }

  function relink(found) {
    return runPanel("relink", async function () {
      await common.invokeBridge("worktree_relink", { link_id: found.link.link_id });
      return null;
    });
  }

  function cleanupReasons(plan) {
    return (plan.blockers || []).map(function (key) { return T.cleanupReasons[key] || key; }).join(", ");
  }

  function cleanup(found) {
    return runPanel("cleanup", async function () {
      const linkId = found.link.link_id;
      const plan = await common.invokeBridge("worktree_cleanup", { link_id: linkId });
      if (plan.status === "blocked") return { lines: [T.cleanupBlocked(cleanupReasons(plan))], files: plan.files || [], error: true };
      let text = T.cleanupPreview(plan.path, plan.branch, plan.target_branch);
      if (plan.records_destination) text += T.cleanupRecords(plan.records_destination);
      if ((plan.dependencies || []).length) text += T.cleanupDependencies(plan.dependencies.join(", "));
      if (!(await common.confirmDialog(text + T.cleanupConfirm))) return null;
      if (common.projectRoot() === found.link.worktree_root) {
        await git._worktreeHooks.selectRoom(found.owner.project_root, ownerRoom(found.owner));
      }
      const result = await common.invokeBridge("worktree_cleanup", { link_id: linkId, confirm: true });
      if (result.status === "removed") {
        common.showInputError(T.cleanupDone(result.path));
        return null;
      }
      return { lines: [T.cleanupBlocked(cleanupReasons(result))], files: result.files || [], error: true };
    });
  }

  function renderPanel() {
    const section = el("git-worktree");
    if (!section) return;
    const root = common.projectRoot();
    const found = findLink(root);
    const result = panelResult && panelResult.root === root ? panelResult : null;
    const key = JSON.stringify([root, found && found.link, panelBusy, result, T.mergeMine]);
    if (key === panelKey) return;
    panelKey = key;
    section.replaceChildren();
    section.hidden = !found;
    if (!found) return;
    const link = found.link;
    common.createNode(section, "strong", T.panelTitle(link.branch), "git-worktree-title");
    common.createNode(section, "p", link.missing ? T.folderMissing(link.path) : T.panelPath(link.path), "git-worktree-path");
    common.createNode(section, "p", T.panelTarget(link.target_branch || "", found.owner.project_root), "git-worktree-target");
    const linked = link.status === "linked" && !link.missing;
    if (link.status !== "linked") common.createNode(section, "p", T.panelUnlinked, "git-hub-notice");
    const actions = common.createNode(section, "div", null, "git-hub-actions");
    function add(label, action, handler) {
      const node = common.createNode(actions, "button", label, "btn btn-secondary btn-sm");
      node.type = "button";
      node.setAttribute("data-action", action);
      node.disabled = panelBusy;
      node.addEventListener("click", function () { handler(found); });
    }
    if (linked) {
      add(T.pullMine, "worktree-pull", function (item) { merge(item, "pull"); });
      add(T.mergeMine, "worktree-push", function (item) { merge(item, "push"); });
      if (link.created_by === "app") add(T.reuse, "worktree-reuse", function (item) {
        git.openWorktreeDialog({ root: item.owner.project_root, link: item.link });
      });
      add(T.unlink, "worktree-unlink", unlink);
    } else if (link.status !== "linked") {
      add(T.relink, "worktree-relink", relink);
    }
    if (link.created_by === "app") add(T.cleanup, "worktree-cleanup", cleanup);
    if (result) {
      result.lines.forEach(function (text) {
        const node = common.createNode(section, "p", text, "git-hub-result");
        node.classList.toggle("is-error", Boolean(result.error));
      });
      if ((result.files || []).length) {
        const list = common.createNode(section, "ul", null, "git-hub-files");
        result.files.forEach(function (file) { common.createNode(list, "li", file); });
      }
    }
  }

  function createRequest(msg, state) {
    const request = msg && msg.worktree_request;
    if (!request || typeof request !== "object") return null;
    const box = document.createElement("div");
    box.className = "worktree-request";
    box.setAttribute("data-worktree-request", request.phase || "");
    common.createNode(box, "strong", T.requestTitle(T.requestKinds[request.kind] || request.kind));
    if (request.task) common.createNode(box, "p", request.task, "worktree-request-task");
    const root = common.projectRoot(state);
    if (request.phase === "pending") {
      const actions = common.createNode(box, "div", null, "worktree-request-actions");
      const choose = common.cardButton(actions, T.requestChoose, "data-worktree-action", "choose", true, function () {
        git.openWorktreeDialog({ request: { project_root: root, room_id: msg.room_id, message_id: msg.id, kind: request.kind, task: request.task } });
      });
      const cancel = common.cardButton(actions, T.requestCancel, "data-worktree-action", "cancel", false, async function () {
        choose.disabled = cancel.disabled = true;
        try {
          await common.invokeBridge("worktree_request_cancel", { project_root: root, room_id: msg.room_id, message_id: msg.id });
        } catch (err) {
          common.showInputError(err);
          choose.disabled = cancel.disabled = false;
        }
      });
      return box;
    }
    const text = request.phase === "failed" ? T.requestFailed(request.error || "") : T.requestPhases[request.phase];
    if (text) common.createNode(box, "p", text, "worktree-request-phase");
    const target = request.target;
    if (target && target.room_id) {
      const actions = common.createNode(box, "div", null, "worktree-request-actions");
      common.cardButton(actions, T.openRoom, "data-worktree-action", "open", false, function () {
        git.openWorktreeRoom(target.project_root, target.room_id).catch(common.showInputError);
      });
    }
    return box;
  }

  function showResult(lines) {
    panelResult = { root: common.projectRoot(), lines: lines };
    renderPanel();
  }

  git.renderWorktreePanel = renderPanel;
  git.showWorktreeResult = showResult;
  git.createWorktreeRequest = createRequest;
})();
