(function () {
  "use strict";

  const { common, texts, git } = window.ADesk;
  const T = texts.worktrees;
  const REQUEST_SOURCES = { new: ["local"], linked: ["worktree"], remote: ["github", "remote"] };
  let current = null;

  function el(id) { return document.getElementById(id); }
  const statusNode = el("worktree-dialog-status");

  const { errorText, field } = common;

  const { option, button, local, existing, remoteFields } = git.worktreeSources;
  const { sourcePayload, targetPayload, openRoom, submit } = git.worktreeSubmit;
  const submitUi = { statusNode, live, ready, setBusy, close, hideMade, showMade, renderSummary };

  function lastPathName(value) {
    if (typeof value !== "string") return "";
    const trimmed = value.trim().replace(/[\\/]+$/, "");
    if (!trimmed || /^[A-Za-z]:$/.test(trimmed)) return "";
    const parts = trimmed.split(/[\\/]+/);
    const name = parts[parts.length - 1] || "";
    return /^[A-Za-z]:$/.test(name) ? "" : name;
  }

  function suggestFolderName(view) {
    const branch = (view.branch.input.value.trim() || "worktree").replace(/[^\p{L}\p{N}_.-]/gu, "-");
    const rootName = lastPathName(view.root);
    return rootName ? rootName + "-" + branch : branch;
  }

  function joinUnderParent(parent, name) {
    const sep = parent.includes("\\") ? "\\" : "/";
    const trimmed = parent.replace(/[\\/]+$/, "");
    if (!trimmed) return "/" + name;
    return trimmed + sep + name;
  }

  function pickPathUnder(view, parent) {
    const current = view.path.input.value.trim();
    const leaf = lastPathName(current) || lastPathName(view.prepared && view.prepared.path) || suggestFolderName(view);
    return joinUnderParent(parent, leaf);
  }

  function applyInputConstraints(input, technical) {
    if (!input) return;
    input.enterKeyHint = "done";
    if (technical) {
      input.setAttribute("autocapitalize", "none");
      input.setAttribute("autocorrect", "off");
      input.spellcheck = false;
    }
  }

  function applyExtraConstraints(view) {
    if (!view.extra) return;
    const refInput = view.extra.querySelector("#worktree-remote-ref");
    if (refInput) applyInputConstraints(refInput, true);
    const pullInput = view.extra.querySelector("#worktree-pull-number");
    if (pullInput) applyInputConstraints(pullInput, false);
  }

  function hasPrepareProblem(view) {
    const prepared = view.prepared;
    if (!prepared) return false;
    return Boolean(prepared.branch_problem || (view.mode !== "reuse" && prepared.path_problem));
  }

  function ready(view) {
    return Boolean(view.prepared?.commit && !hasPrepareProblem(view)
      && (view.mode === "reuse" || targetPayload(view))
      && (view.kind === "worktree" || view.branch.input.value.trim()));
  }

  function live(view, ticket) {
    return current === view && (ticket === undefined || ticket === view.ticket);
  }

  function setBusy(view, busy) {
    view.busy = busy;
    el("worktree-dialog-fields").disabled = busy;
    view.buttons.forEach(function (node) {
      node.disabled = busy || (node !== view.closeButton && !ready(view));
    });
    if (view.pickPathBtn) view.pickPathBtn.disabled = busy;
    view.closeButton.disabled = busy;
  }

  function close() {
    if (!current || current.busy) return;
    current = null;
    el("worktree-dialog-fields").replaceChildren();
    el("worktree-dialog-actions").replaceChildren();
    const dialog = el("worktree-dialog");
    if (dialog.open) dialog.close();
  }

  function allowedSources(view) {
    if (view.request) return REQUEST_SOURCES[view.request.kind] || ["local"];
    if (view.mode === "reuse") return ["local", "remote", "github"];
    return ["local", "worktree", "remote", "github"];
  }

  function sourceDisabled(view, kind) {
    const remotes = view.base.remotes || [];
    if ((kind === "remote" || kind === "github") && !remotes.length) return T.noRemote;
    if (kind === "github" && !remotes.some(function (item) { return item.github; })) return T.noGithub;
    return "";
  }

  function branchStem(view) {
    const pick = view.pick;
    if (view.kind === "local" && pick.branch) return pick.branch + "-work";
    if (view.kind === "remote" && pick.ref) return "review/" + pick.ref.replace(/^refs\//, "").replace(/[^A-Za-z0-9._/-]+/g, "-");
    if (view.kind === "remote" && pick.branch) return "review/" + pick.branch;
    if (view.kind === "github" && pick.number) return "review/pr-" + pick.number;
    return "";
  }


  function suggestBranch(view) {
    const stem = branchStem(view);
    if (!stem) return "";
    const taken = new Set(view.base.branches.map(item => item.name));
    let name = stem;
    for (let n = 2; taken.has(name); n++) name = stem + "-" + n;
    return name;
  }

  function renderTargets(view) {
    const select = view.target.input;
    const previous = view.targetEdited && select.value;
    const exclude = view.kind === "worktree" && common.pathKey(view.pick.path || "");
    if (view.targetKind === view.kind && view.targetExclude === exclude) return;
    view.targetKind = view.kind;
    view.targetExclude = exclude;
    const targets = view.base.targets.filter(item => !exclude || common.pathKey(item.path) !== exclude);
    const home = targets.find(item => common.pathKey(item.path) === common.pathKey(view.root));
    select.replaceChildren();
    if (!home && targets.length > 1) option(select, "", T.choose);
    targets.forEach(item => option(select, item.path + "\n" + item.branch, T.targetLabel(item.branch, item.path)));
    const preferred = targets.find(item => item.path + "\n" + item.branch === previous)
      || home || (targets.length === 1 && targets[0]);
    select.value = preferred ? preferred.path + "\n" + preferred.branch : "";
    view.target.row.hidden = view.mode === "reuse" || targets.length < 2;
    const parent = home ? view.advancedFields : view.basicTarget;
    if (view.target.row.parentElement !== parent) parent.appendChild(view.target.row);
    view.targetError.textContent = !targets.length && view.mode !== "reuse" ? T.noTarget : "";
  }


  function renderNewFields(view) {
    const external = view.kind === "worktree";
    const parent = view.kind === "local" ? view.basicBranch : view.advancedFields;
    if (view.branch.row.parentElement !== parent) parent.appendChild(view.branch.row);
    view.branch.row.hidden = external;
    view.path.row.hidden = external || view.mode === "reuse";
    if (!view.branchEdited) view.branch.input.value = suggestBranch(view);
    if (!view.pathEdited) view.path.input.value = "";
    if (!view.titleEdited) {
      const pull = view.pick.pull;
      view.title.input.value = pull?.title ? "#" + pull.number + " " + pull.title : view.branch.input.value.trim();
    }
  }

  function renderSourceFields(view) {
    view.sourceBox.replaceChildren();
    view.advanced.open = false;
    view.extraBox.replaceChildren();
    view.extra = common.createNode(view.extraBox, "div", null, "worktree-source-fields");
    view.pick = {};
    view.branchEdited = view.pathEdited = view.titleEdited = view.targetEdited = false;
    view.shared = new Set();
    const linked = view.kind === "worktree";
    el("worktree-dialog-title").textContent = linked ? T.sources.worktree : view.mode === "reuse" ? T.reuseTitle : T.dialogTitle;
    if (view.mode !== "reuse" && view.primary) view.primary.textContent = linked ? T.link : T.create;
    if (view.fetchOnly) view.fetchOnly.textContent = linked ? T.link : T.fetchOnly;
    if (view.startAi) view.startAi.textContent = linked ? T.linkAi : T.startAi;
    if (view.kind === "local") local(view, changed);
    else if (linked) existing(view, changed);
    else {
      remoteFields(view, changed, live);
      applyExtraConstraints(view);
      return;
    }
    changed(view);
  }

  function changed(view, check = true) {
    window.clearTimeout(view.prepareTimer);
    view.checkedInputs = null;
    view.prepared = null;
    hideMade(view);
    view.ticket++;
    view.summary.textContent = view.targetNote.textContent = view.inputError.textContent = "";
    view.branchError.textContent = view.pathError.textContent = "";
    view.deps.replaceChildren();
    view.depsRow.hidden = true;
    common.showStatus(statusNode, "");
    renderTargets(view);
    renderNewFields(view);
    setBusy(view, false);
    if (check && sourcePayload(view)) prepare(view);
  }

  function hideMade(view) {
    view.madeBox.replaceChildren();
    view.madeBox.hidden = true;
  }

  function showMade(view, made, startAi) {
    hideMade(view);
    view.madeBox.hidden = false;
    common.createNode(view.madeBox, "p", T.madeBefore(made.branch, made.path), "hub-status");
    button(view.madeBox, T.openMade, "worktree-open-made").addEventListener("click", function () {
      submit(view, startAi, true, submitUi);
    });
    button(view.madeBox, T.makeNew, "worktree-make-new").addEventListener("click", function () {
      startOver(view, made);
    });
  }

  function startOver(view, made) {
    if (!live(view) || view.busy) return;
    view.actionId = common.generateUUID().replace(/-/g, "");
    view.fresh = true;
    view.base.branches.push({ name: made.branch });
    if (view.branch.input.value.trim() === made.branch) view.branchEdited = view.pathEdited = false;
    if (common.pathKey(view.path.input.value.trim()) === common.pathKey(made.path)) view.pathEdited = false;
    changed(view);
  }

  function renderPrepared(view, result) {
    view.prepared = result;

    if (view.kind === "worktree" && !view.titleEdited) view.title.input.value = result.source.branch || "";
    if (result.path && !view.pathEdited && !view.path.row.hidden) view.path.input.value = result.path;
    const branchProblem = result.branch_problem || "";
    const pathProblem = view.mode === "reuse" ? "" : (result.path_problem || "");
    view.branchError.textContent = branchProblem;
    view.pathError.textContent = pathProblem;
    if (pathProblem) view.advanced.open = true;
    const deps = (result.dependencies || []);
    view.deps.replaceChildren();
    view.depsRow.hidden = view.mode === "reuse" || !deps.length || view.kind === "worktree";
    deps.forEach(function (item) {
      const row = common.createNode(view.deps, "label", null, "worktree-dependency");
      const box = common.createNode(row, "input");
      box.type = "checkbox";
      box.value = item.name;
      box.disabled = !item.linkable;
      box.checked = item.linkable && view.shared.has(item.name);
      box.addEventListener("change", () => box.checked ? view.shared.add(item.name) : view.shared.delete(item.name));
      common.createNode(row, "span", item.linkable ? item.name
        : item.name + " · " + (T.dependencyReasons[item.reason] || item.reason));
    });
    renderSummary(view);
  }

  function renderSummary(view) {
    setBusy(view, view.busy);
    const result = view.prepared;
    if (!result) return;
    const source = sourcePayload(view);
    const pull = view.pick.pull;
    const target = view.mode === "reuse" ? view.link.target_branch : targetPayload(view)?.branch;
    const label = source.kind === "github" ? T.pullTitle(source.number, pull?.title || "")
      : source.branch || source.ref || result.source.branch;
    const lines = [T.summary(label, String(result.commit || "").slice(0, 12), result.subject || "", target || T.choose)];
    if (source.path) lines.push(source.path);
    if (source.remote) lines.push(T.newBranch + " · " + view.branch.input.value.trim());
    if (view.mode === "reuse") lines.push(view.link.path);
    if (pull?.author) lines.push(T.author(pull.author));
    view.summary.textContent = lines.join("\n");
    view.targetNote.textContent = source.kind !== "github" ? "" : !pull?.base ? T.unknownBase
      : target && pull.base !== target ? T.targetDiffers(pull.base, target) : "";
  }

  async function prepare(view) {
    const ticket = ++view.ticket;
    const source = sourcePayload(view);
    view.checkedInputs = { branch: view.branch.input.value.trim(), path: view.path.input.value.trim() };
    common.showStatus(statusNode, T.preparing);
    try {
      const { branch, path } = view.checkedInputs;
      const payload = { project_root: view.root, kind: "prepare", source, branch };
      if (view.mode !== "reuse" && view.kind !== "worktree") {
        if (path) payload.path = path;
        if (view.request && !view.fresh) payload.request_id = view.request.message_id;
        else payload.action_id = view.actionId;
      }
      const result = await common.invokeBridge("worktree_options", payload);
      if (!live(view, ticket)) return;
      common.showStatus(statusNode, "");
      renderPrepared(view, result);
    } catch (err) {
      if (live(view, ticket)) {
        view.checkedInputs = null;
        view.advanced.open = true;
        common.showStatus(statusNode, errorText(err), true);
      }
    }
  }

  function basicFields(view, fields) {
    if (view.request) {
      const box = common.createNode(fields, "div", null, "worktree-request-summary");
      common.createNode(box, "strong", T.requestTask);
      common.createNode(box, "p", view.request.task || "-", "worktree-request-task");
    }
    view.source = field(fields, "worktree-source", T.source, "select");
    view.sourceBox = common.createNode(fields, "div", null, "worktree-source-fields");
    view.basicBranch = common.createNode(fields, "div", null, "worktree-slot");
    view.basicTarget = common.createNode(fields, "div", null, "worktree-slot");
    view.targetError = common.createNode(fields, "p", "", "hub-status is-error");
    view.summary = common.createNode(fields, "p", "", "worktree-summary");
    view.targetNote = common.createNode(fields, "p", "", "hub-status worktree-target-note");
    view.madeBox = common.createNode(fields, "div", null, "worktree-source-fields");
    view.madeBox.hidden = true;
  }

  function watchInput(view, name) {
    const input = view[name].input;
    const canPrepare = () => (name === "path" && view.kind === "worktree") || view.branch.input.value.trim();
    input.addEventListener("input", function () {
      view[name + "Edited"] = true;
      changed(view, false);
      if (!canPrepare()) {
        if (name === "branch") common.showStatus(statusNode, T.branchRequired, true);
        return;
      }
      view.prepareTimer = window.setTimeout(function () {
        if (live(view) && sourcePayload(view)) prepare(view);
      }, 350);
    });
    input.addEventListener("change", function () {
      view[name + "Edited"] = true;
      if (canPrepare() && input.value.trim() !== view.checkedInputs?.[name]) changed(view);
    });
  }

  function advancedFields(view, parent) {
    view.advanced = common.createNode(parent, "details", null, "worktree-advanced");
    common.createNode(view.advanced, "summary", T.advanced);
    const fields = common.createNode(view.advanced, "div", null, "worktree-source-fields");
    view.extraBox = common.createNode(fields, "div", null, "worktree-slot");
    view.inputError = common.createNode(fields, "p", "", "hub-status is-error");
    view.advancedFields = common.createNode(fields, "div", null, "worktree-source-fields");
    view.target = field(view.advancedFields, "worktree-target", T.target, "select");
    view.branch = field(view.basicBranch, "worktree-branch", T.newBranch);
    applyInputConstraints(view.branch.input, true);
    view.branchError = common.createNode(view.branch.row, "p", "", "hub-status is-error");
    view.path = field(fields, "worktree-path", view.request ? T.requestFolder : T.path);
    applyInputConstraints(view.path.input, true);
    view.path.row.classList.add("worktree-path-row");
    const pickLabel = texts.settingsPage.chooseFolder;
    view.pickPathBtn = button(view.path.row, pickLabel, "worktree-pick-path");
    view.pickPathBtn.classList.add("worktree-pick-path");
    view.pickPathBtn.setAttribute("aria-label", pickLabel);
    view.pickPathBtn.addEventListener("click", async function () {
      if (!live(view) || view.busy) return;
      let res;
      try {
        res = await common.invokeBridge("select_folder");
      } catch (err) {
        if (live(view)) common.showStatus(statusNode, errorText(err), true);
        return;
      }
      if (!live(view) || !res || !res.ok || typeof res.path !== "string" || !res.path.trim()) return;
      view.path.input.value = pickPathUnder(view, res.path.trim());
      view.pathEdited = true;
      changed(view);
    });
    view.pathError = common.createNode(view.path.row, "p", "", "hub-status is-error");
    view.title = field(fields, "worktree-title", T.title);
    applyInputConstraints(view.title.input, false);
    view.title.row.hidden = view.mode === "reuse";
    view.depsRow = common.createNode(fields, "div", null, "hub-field worktree-dependencies");
    common.createNode(view.depsRow, "strong", T.dependencies);
    common.createNode(view.depsRow, "p", T.dependencyNote, "hub-status");
    view.deps = common.createNode(view.depsRow, "div", null, "worktree-dependency-list");
    view.depsRow.hidden = true;
    watchInput(view, "branch");
    watchInput(view, "path");
    view.title.input.addEventListener("input", () => { view.titleEdited = true; });
    view.target.input.addEventListener("change", function () {
      view.targetEdited = true;
      renderSummary(view);
    });
  }

  function actionsFor(view, actions) {
    view.closeButton = button(actions, T.close, "worktree-close");
    view.closeButton.addEventListener("click", close);
    view.buttons.push(view.closeButton);
    if (view.request) {
      const hasTask = Boolean(view.request.task);
      const fetchOnly = button(actions, T.fetchOnly, "worktree-fetch-only", !hasTask);
      view.fetchOnly = fetchOnly;
      fetchOnly.addEventListener("click", function () { submit(view, false, false, submitUi); });
      view.buttons.push(fetchOnly);
      if (hasTask) {
        const startAi = button(actions, T.startAi, "worktree-start-ai", true);
        view.startAi = startAi;
        startAi.addEventListener("click", function () { submit(view, true, false, submitUi); });
        view.buttons.push(startAi);
      }
    } else {
      const primary = button(actions, view.mode === "reuse" ? T.reuse : T.create, "worktree-submit", true);
      primary.addEventListener("click", function () { submit(view, false, false, submitUi); });
      view.buttons.push(primary);
      view.primary = primary;
    }
    setBusy(view, false);
  }

  async function open(options) {
    const settings = options || {};
    const dialog = el("worktree-dialog");
    if (!dialog || current) return null;
    const root = settings.root || (settings.request && settings.request.project_root) || common.projectRoot();
    const mode = settings.link ? "reuse" : "create";
    const madeId = settings.request && settings.request.action_id;
    const view = { root, mode, request: settings.request || null, link: settings.link || null,
      actionId: madeId || common.generateUUID().replace(/-/g, ""), fresh: Boolean(madeId),
      ticket: 0, busy: false, prepared: null, pick: {}, buttons: [], branchEdited: false, pathEdited: false };
    current = view;
    el("worktree-dialog-title").textContent = mode === "reuse" ? T.reuseTitle : T.dialogTitle;
    const fields = el("worktree-dialog-fields");
    const actions = el("worktree-dialog-actions");
    fields.replaceChildren();
    actions.replaceChildren();
    common.showStatus(statusNode, "");
    basicFields(view, fields);
    advancedFields(view, fields);
    actionsFor(view, actions);
    dialog.showModal();
    common.showStatus(statusNode, T.checking);
    let base;
    try {
      base = await common.invokeBridge("worktree_options", { project_root: root, kind: "base" });
    } catch (err) {
      if (live(view)) common.showStatus(statusNode, errorText(err), true);
      return view;
    }
    if (!live(view)) return view;
    common.showStatus(statusNode, "");
    view.base = base;
    const allowed = allowedSources(view);
    ["local", "worktree", "remote", "github"].forEach(function (kind) {
      if (allowed.indexOf(kind) < 0) return;
      const reason = sourceDisabled(view, kind);
      option(view.source.input, kind, T.sources[kind] + (reason ? " · " + reason : ""), Boolean(reason));
    });
    const firstUsable = Array.from(view.source.input.children).find(function (node) { return !node.disabled; });
    view.source.input.value = firstUsable ? firstUsable.value : "";
    view.kind = view.source.input.value;
    view.source.input.addEventListener("change", function () {
      view.kind = view.source.input.value;
      renderSourceFields(view);
    });
    if (view.kind) renderSourceFields(view);
    else common.showStatus(statusNode, T.noRemote, true);
    const usable = Array.from(view.source.input.children).filter(node => !node.disabled);
    if (usable.length === 1) {
      view.source.input.hidden = true;
      common.createNode(view.source.row, "span", T.sources[view.kind]);
    } else view.source.input.focus();
    return view;
  }

  const form = el("worktree-dialog-form");
  if (form) form.addEventListener("submit", function (event) { event.preventDefault(); });
  const dialogNode = el("worktree-dialog");
  if (dialogNode) dialogNode.addEventListener("cancel", function (event) {
    event.preventDefault();
    close();
  });

  git._worktreeHooks = { refreshChats: async function () {}, selectRoom: async function () {},
    projectChats: function () { return []; } };
  git.configureWorktrees = function (hooks) { Object.assign(git._worktreeHooks, hooks); };
  git.openWorktreeDialog = open;
  git.openWorktreeRoom = openRoom;
})();
