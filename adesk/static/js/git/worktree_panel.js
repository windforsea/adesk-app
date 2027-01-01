(function () {
  "use strict";

  const { common, texts, git } = window.ADesk;
  const T = texts.worktrees;
  let panelBusy = false;
  let panelResult = null;
  let panelKey = null;
  let statusRoot = "";
  let lastStatus = null;

  function el(id) { return document.getElementById(id); }

  const { errorText } = common;

  function findLink(root) {
    if (!root) return null;
    const key = common.pathKey(root);
    for (const cp of git._worktreeHooks.projectChats() || []) {
      const link = (cp && cp.worktree_links || []).find(function (item) { return common.pathKey(item.worktree_root) === key; });
      if (link) return { owner: cp, link: link };
    }
    return null;
  }

  function findMissing(root) {
    const key = common.pathKey(root);
    const owner = (git._worktreeHooks.projectChats() || []).find(function (cp) { return cp && common.pathKey(cp.project_root) === key; });
    return ((owner && owner.worktree_links) || []).filter(function (link) { return link.missing; })
      .map(function (link) { return { owner: owner, link: link }; });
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
      if (common.pathKey(common.projectRoot()) !== common.pathKey(root)) common.showInputError(err);
      panelResult = { root: root, action: action, lines: [errorText(err)], error: true };
    } finally {
      panelBusy = false;
      try {
        await git._worktreeHooks.refreshChats();
      } catch (err) {
        common.showInputError(err);
      }
      if (git.refreshGitPush) git.refreshGitPush(false, true);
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
      if (result.status === "dirty" || result.status === "in_progress") {
        return { lines: [result.message || T.mergeProblem(preview.target.path)], files: result.files || [], error: true };
      }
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

  function buildCleanupConfirm(plan, changed) {
    if (plan.missing) return (changed ? T.cleanupChanged : "") + T.forgetConfirm(plan.path, plan.branch);
    let text = (changed ? T.cleanupChanged : "") + (plan.leftover ? T.cleanupLeftover(plan.path, plan.branch)
      : T.cleanupPreview(plan.path, plan.branch, plan.target_branch));
    if (plan.unmerged) text += T.cleanupUnmerged(plan.branch);
    if (plan.records_destination) text += T.cleanupRecords(plan.records_destination);
    if ((plan.dependencies || []).length) text += T.cleanupDependencies(plan.dependencies.join(", "));
    if (plan.leftover) return text + T.cleanupConfirm;
    text += T.cleanupScope(plan.modified_count || 0, plan.untracked_count || 0, plan.ignored_count || 0,
      plan.files || [], plan.file_count || (plan.files || []).length);
    return text + T.cleanupConfirm;
  }

  function cleanup(found) {
    return runPanel("cleanup", async function () {
      const ownerRoot = found.owner.project_root;
      const linkId = found.link.link_id;
      let plan = await common.invokeBridge("worktree_cleanup", { link_id: linkId });
      let changed = false;
      while (true) {
        if (plan.status === "blocked") {
          return { lines: [T.cleanupBlocked(cleanupReasons(plan))], files: plan.files || [], error: true };
        }
        if (!(await common.confirmDialog(buildCleanupConfirm(plan, changed)))) return null;
        if (common.pathKey(common.projectRoot()) === common.pathKey(found.link.worktree_root)) {
          const targetRoom = ownerRoom(found.owner);
          if (!targetRoom) return { lines: [T.cleanupBlocked(T.cleanupReasons.unavailable)], error: true };
          await git._worktreeHooks.selectRoom(ownerRoot, targetRoom);
          if (common.pathKey(common.projectRoot()) === common.pathKey(found.link.worktree_root)) return null;
        }
        const result = await common.invokeBridge("worktree_cleanup", {
          link_id: linkId, confirm: true, path: plan.path, branch: plan.branch,
          commit: plan.commit, scope_hash: plan.scope_hash,
          records_destination: plan.records_destination || null
        });
        if (result.status === "forgotten") {
          common.showInputError(T.forgetDone(result.path));
          return null;
        }
        if (result.status === "removed") {
          common.showInputError(T.cleanupDone(result.path));
          return null;
        }
        if (result.status === "partial") {
          common.showInputError(T.cleanupPartial(result.path, result.records_destination));
          return null;
        }
        if (result.status === "changed") {
          plan = result;
          changed = true;
          continue;
        }
        const lines = [T.cleanupBlocked(cleanupReasons(result))];
        if (result.records_preserved) lines.push(T.cleanupPreserved(result.records_preserved));
        if (common.pathKey(common.projectRoot()) !== common.pathKey(found.link.worktree_root)) common.showInputError(lines.join("\n"));
        return { lines: lines, files: result.files || [], error: true };
      }
    });
  }

  function mergeButtonState(link, direction, status) {
    const help = T.buttonHelp[direction];
    if (!status || status.state === "loading") {
      return { disabled: true, tooltip: help + "\n" + T.mergeDisabled.loading };
    }
    if (status.state === "error") {
      return { disabled: true, tooltip: help + "\n" + T.mergeDisabled.error };
    }
    const data = status.data;
    const dir = data && data.link_id === link.link_id ? data[direction] : null;
    if (!dir) {
      return { disabled: true, tooltip: help + "\n" + T.mergeDisabled.unavailable };
    }
    if (dir.can_run) {
      return { disabled: false, tooltip: help };
    }
    const reasonKey = dir.reason === "no_commits" ? direction + "_no_commits" : dir.reason;
    const reason = T.mergeDisabled[reasonKey] || T.mergeDisabled.unavailable;
    return { disabled: true, tooltip: help + "\n" + reason };
  }

  function renderPanel(status) {
    const section = el("git-worktree");
    if (!section) return;
    const root = common.projectRoot();
    if (status !== undefined) {
      statusRoot = root;
      lastStatus = status;
    }
    const currentStatus = common.pathKey(statusRoot) === common.pathKey(root) ? lastStatus : { state: "loading", data: null };
    const found = findLink(root);
    const result = panelResult && common.pathKey(panelResult.root) === common.pathKey(root) ? panelResult : null;
    const link = found && found.link;
    const linked = Boolean(link && link.status === "linked" && !link.missing);
    const pullState = linked ? mergeButtonState(link, "pull", currentStatus) : null;
    const pushState = linked ? mergeButtonState(link, "push", currentStatus) : null;
    const missing = found ? [] : findMissing(root);
    const key = JSON.stringify([root, link, missing.map(function (item) { return item.link; }), panelBusy,
      pullState, pushState, result, T.mergeMine, T.buttonHelp]);
    if (key === panelKey) return;
    panelKey = key;
    section.replaceChildren();
    section.hidden = !found && !missing.length;
    if (section.hidden) return;
    if (!found) {
      renderMissing(section, missing);
      renderResult(section, result);
      return;
    }
    common.createNode(section, "strong", T.panelTitle(link.branch), "git-worktree-title");
    common.createNode(section, "p", link.missing ? T.folderMissing(link.path) : T.panelPath(link.path), "git-worktree-path");
    common.createNode(section, "p", T.panelTarget(link.target_branch || "", found.owner.project_root), "git-worktree-target");
    if (link.status !== "linked") common.createNode(section, "p", T.panelUnlinked, "git-hub-notice");
    const actions = common.createNode(section, "div", null, "git-hub-actions");
    function add(label, action, handler, tooltip, disabled) {
      const isDisabled = panelBusy || Boolean(disabled);
      const wrap = git._actionButton(actions, label, action, tooltip, isDisabled, () => handler(found));
      if (isDisabled) wrap.tabIndex = 0;
    }
    if (linked) {
      add(T.pullMine, "worktree-pull", function (item) { merge(item, "pull"); }, pullState.tooltip, pullState.disabled);
      add(T.mergeMine, "worktree-push", function (item) { merge(item, "push"); }, pushState.tooltip, pushState.disabled);
      if (link.created_by === "app") add(T.reuse, "worktree-reuse", function (item) {
        git.openWorktreeDialog({ root: item.owner.project_root, link: item.link });
      }, T.buttonHelp.reuse, false);
      add(T.unlink, "worktree-unlink", unlink, T.buttonHelp.unlink, false);
    } else if (link.status !== "linked") {
      add(T.relink, "worktree-relink", relink, T.buttonHelp.relink, false);
    }
    if (link.created_by === "app") add(T.cleanup, "worktree-cleanup", cleanup, T.buttonHelp.cleanup, false);
    renderResult(section, result);
  }

  function renderMissing(section, missing) {
    common.createNode(section, "strong", T.missingTitle, "git-worktree-title");
    missing.forEach(function (item) {
      const link = item.link;
      common.createNode(section, "p", T.missingEntry(link.branch, link.path), "git-worktree-path");
      const actions = common.createNode(section, "div", null, "git-hub-actions");
      const wrap = git._actionButton(actions, T.forget, "worktree-forget", T.buttonHelp.forget, panelBusy,
        () => cleanup(item));
      wrap.querySelector("button").setAttribute("aria-label", T.forgetLabel(link.branch, link.path));
      if (panelBusy) wrap.tabIndex = 0;
    });
  }

  function renderResult(section, result) {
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
        git.openWorktreeDialog({ request: { project_root: root, room_id: msg.room_id, message_id: msg.id, kind: request.kind,
          task: request.task, action_id: request.action_id } });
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
    if (git.refreshGitPush) git.refreshGitPush(false, true);
  }

  git.renderWorktreePanel = renderPanel;
  git.showWorktreeResult = showResult;
  git.createWorktreeRequest = createRequest;
})();
