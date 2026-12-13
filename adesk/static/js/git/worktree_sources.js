(function () {
  "use strict";

  const { common, texts, git } = window.ADesk;
  const T = texts.worktrees;

  function field(parent, id, label, tag = "input") {
    const row = common.createNode(parent, "div", null, "hub-field");
    const caption = common.createNode(row, "label", label);
    caption.setAttribute("for", id);
    const input = common.createNode(row, tag, null, tag === "select" ? "form-select" : "form-input");
    input.id = id;
    if (tag === "input") {
      input.autocomplete = "off";
      input.spellcheck = false;
    }
    return { row, input };
  }

  function option(select, value, label, disabled) {
    const node = common.createNode(select, "option", label);
    node.value = value;
    node.disabled = Boolean(disabled);
    return node;
  }

  function button(parent, label, action, primary) {
    const node = common.createNode(parent, "button", label, primary ? "btn btn-primary" : "btn");
    node.type = "button";
    node.setAttribute("data-action", action);
    return node;
  }


  function single(field, caption, value) {
    field.row.hidden = Boolean(value);
    if (value) common.createNode(field.row.parentElement, "div", caption + " · " + value);
  }

  function local(view, changed) {
    const names = view.base.branches.map(item => item.name);
    const current = names.includes(view.base.current) ? view.base.current : "";
    const start = field(current ? view.extra : view.sourceBox, "worktree-local-branch", T.branch, "select");
    if (!current && names.length > 1) option(start.input, "", T.choose);
    names.forEach(name => option(start.input, name, name));
    start.input.value = current || (names.length === 1 ? names[0] : "");
    view.pick.branch = start.input.value;
    start.row.hidden = names.length < 2;
    if (!names.length) common.createNode(view.sourceBox, "p", T.noBranches, "hub-status");
    start.input.addEventListener("change", function () {
      view.pick.branch = start.input.value;
      changed(view);
    });
  }

  function existing(view, changed) {
    const box = view.sourceBox;
    const folder = field(box, "worktree-existing", T.folder, "select");
    const usable = [];
    const reasons = [];
    option(folder.input, "", T.choose);
    for (const item of view.base.worktrees) {
      const reason = item.link_id ? "linked" : item.reason;
      if (reason || item.usable === false) {
        reasons.push(T.targetLabel(item.branch || "-", item.path) + " · " + (T.reasons[reason] || reason || "-"));
      } else {
        option(folder.input, item.path, item.branch);
        usable.push(item);
      }
    }
    folder.row.hidden = usable.length < 2;
    if (!usable.length) common.createNode(box, "p", T.emptyWorktrees, "hub-status");
    if (reasons.length) {
      const details = common.createNode(box, "details");
      common.createNode(details, "summary", T.unavailable);
      reasons.forEach(reason => common.createNode(details, "p", reason, "hub-status"));
    }
    folder.input.value = usable.length === 1 ? usable[0].path : "";
    view.pick.path = folder.input.value;
    folder.input.addEventListener("change", function () {
      view.pick.path = folder.input.value;
      changed(view);
    });
  }

  function remoteFields(view, changed, live) {
    const box = view.sourceBox;
    const extra = view.extra;
    const pulls = view.kind === "github";
    const remote = field(box, "worktree-remote", T.remote, "select");
    const remotes = view.base.remotes.filter(item => !pulls || item.github);
    remotes.forEach(item => option(remote.input, item.name, item.name));
    remote.input.value = remotes[0].name;
    single(remote, T.remote, remotes.length === 1 && remote.input.value);
    const list = field(box, "worktree-remote-list", pulls ? T.pull : T.remoteBranch, "select");
    const note = common.createNode(box, "p", "", "hub-status worktree-list-note");
    const more = button(box, T.morePulls, "worktree-more-pulls");
    const manual = pulls ? field(view.extra, "worktree-pull-number", T.pullNumber)
      : field(view.extra, "worktree-remote-ref", T.refInput);
    if (pulls) manual.input.inputMode = "numeric";
    let nextPage;
    let request = 0;
    let timer;

    function select() {
      window.clearTimeout(timer);
      manual.input.value = "";
      view.pick = { remote: remote.input.value };
      if (pulls) {
        view.pick.pull = view.items.find(item => String(item.number) === list.input.value);
        view.pick.number = view.pick.pull?.number;
      } else view.pick.branch = list.input.value;
      list.row.hidden = view.items.length <= 1 && Boolean(list.input.value);
      changed(view);
    }

    async function load(page) {
      const ticket = ++request;
      const active = () => live(view) && view.extra === extra && ticket === request;
      more.hidden = true;
      note.textContent = T.checking;
      note.classList.remove("is-error");
      let result;
      try {
        result = await common.invokeBridge("worktree_options", { project_root: view.root,
          kind: pulls ? "pulls" : "remote_branches", remote: remote.input.value, page });
      } catch (err) {
        result = { error: err.message || String(err) };
      }
      if (!active()) return;
      if (result.error) {
        note.textContent = (pulls ? T.pullsFailed : T.branchesFailed)(result.error) + " " + T.manualHint;
        note.classList.add("is-error");
        more.hidden = !nextPage;
        return;
      }
      nextPage = result.next_page;
      more.hidden = !nextPage;
      for (const item of result.items || []) {
        view.items.push(item);
        if (pulls) option(list.input, String(item.number), T.pullLabel(item.number, item.title, item.base));
        else option(list.input, item.name, item.name);
      }
      note.textContent = view.items.length ? "" : (pulls ? T.emptyPulls : T.emptyBranches) + " " + T.manualHint;
      list.row.hidden = !view.items.length;
      if (view.items.length === 1 && !manual.input.value && !list.input.value && !view.busy) {
        list.input.value = list.input.children[1].value;
        select();
      }
    }

    function reset() {
      view.pick = { remote: remote.input.value };
      view.items = [];
      nextPage = null;
      window.clearTimeout(timer);
      manual.input.value = "";
      list.input.replaceChildren();
      option(list.input, "", T.choose);
      list.input.value = "";
      list.row.hidden = true;
      changed(view);
      load(1);
    }

    list.input.addEventListener("change", select);
    remote.input.addEventListener("change", reset);
    more.addEventListener("click", () => load(nextPage));

    function applyManual() {
      window.clearTimeout(timer);
      if (!live(view) || view.extra !== extra || view.busy) return;
      const value = manual.input.value.trim();
      list.input.value = "";
      list.row.hidden = !view.items.length;
      view.pick = { remote: remote.input.value };
      if (!pulls) view.pick.ref = value;
      else if (/^[0-9]+$/.test(value) && Number.isSafeInteger(Number(value))) view.pick.number = Number(value);
      changed(view);
      if (pulls && value && !view.pick.number) view.inputError.textContent = T.invalidNumber;
    }
    manual.input.addEventListener("input", function () {
      list.input.value = "";
      list.row.hidden = !view.items.length;
      view.pick = { remote: remote.input.value };
      changed(view, false);
      window.clearTimeout(timer);
      timer = window.setTimeout(applyManual, 400);
    });
    manual.input.addEventListener("change", function () {
      if (!view.pick.ref && !view.pick.number || list.input.value) applyManual();
    });
    reset();
  }

  git.worktreeSources = { field, option, button, local, existing, remoteFields };
})();
