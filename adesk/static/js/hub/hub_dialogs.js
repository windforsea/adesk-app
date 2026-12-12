(function () {
  "use strict";

  const { common, hub, texts } = window.ADesk;
  const t = texts.hub;
  const dialog = document.getElementById("hub-dialog");
  const form = document.getElementById("hub-dialog-form");
  const fields = document.getElementById("hub-dialog-fields");
  const actions = document.getElementById("hub-dialog-actions");
  const notice = document.getElementById("hub-dialog-notice");
  const status = document.getElementById("hub-dialog-status");
  const seenFailures = new Set();
  let current;
  let rooms = {};

  function showStatus(element, text, error = false) {
    element.textContent = text;
    element.classList.toggle("is-error", error);
    element.hidden = !text;
  }

  function button(parent, id, label, submit = false) {
    const node = common.createNode(parent, "button", label, submit ? "btn btn-primary" : "btn");
    node.id = id;
    node.type = submit ? "submit" : "button";
    return node;
  }

  function field(id, label, type = "input") {
    const row = common.createNode(fields, "div", null, "hub-field");
    const caption = common.createNode(row, "label", label);
    caption.setAttribute("for", id);
    const input = common.createNode(row, type, null, type === "select" ? "form-select" : "form-input");
    input.id = id;
    if (type === "input") {
      input.autocomplete = "off";
      input.spellcheck = false;
    }
    return { row, input };
  }

  function close() {
    current = null;
    fields.replaceChildren();
    dialog.close();
  }

  function show(title, submitLabel) {
    if (current) return null;
    document.getElementById("hub-dialog-title").textContent = title;
    fields.replaceChildren();
    actions.replaceChildren();
    showStatus(notice, "");
    showStatus(status, "");
    const cancel = button(actions, "hub-close", t.close);
    cancel.addEventListener("click", close);
    const primary = submitLabel ? button(actions, "hub-submit", submitLabel, true) : null;
    current = { cancel, primary, busy: false };
    return current;
  }

  async function run(view, label, operation) {
    if (current !== view || view.busy) return;
    view.busy = true;
    view.progressLabel = label;
    fields.disabled = view.cancel.disabled = true;
    if (view.primary) view.primary.disabled = true;
    showStatus(status, label);
    try {
      return await operation();
    } catch (error) {
      showStatus(status, error.message, true);
    } finally {
      view.busy = false;
      if (current === view) {
        fields.disabled = view.cancel.disabled = false;
        if (view.primary) view.primary.disabled = view.ready === false;
      }
    }
  }

  function branchField() {
    const branch = field("hub-branch", t.branch);
    branch.row.hidden = true;
    return branch;
  }

  function applyBranch(branch, info) {
    branch.row.hidden = !info.needs_branch;
    branch.input.value = info.needs_branch ? info.branch : "";
  }

  function branchValue(branch) {
    if (branch.row.hidden) return "";
    const value = branch.input.value.trim();
    if (!value) throw new Error(t.branchRequired);
    return value;
  }

  function finish(result) {
    close();
    if (result.warning) common.showInputError(result.warning);
  }

  async function openHost(root = common.projectRoot()) {
    const view = show(t.openHost, t.openHost);
    if (!view) return;
    const branch = branchField();
    view.ready = false;
    view.submit = () => {
      if (!view.ready) return;
      return run(view, t.hosting, async () => {
        finish(await common.invokeBridge("hub_host", { root, branch: branchValue(branch) }));
      });
    };
    dialog.showModal();
    await run(view, t.checking, async () => {
      const info = await common.invokeBridge("hub_prepare", { mode: "host", root });
      applyBranch(branch, info);
      view.ready = true;
      showStatus(status, "");
    });
    if (view.ready) (branch.row.hidden ? view.primary : branch.input).focus();
  }

  async function openConnect({ root = common.projectRoot(), cloneOnly = false, roomId, error } = {}) {
    const view = show(t.openConnect, roomId ? t.reconnect : t.checkInvite);
    if (!view) return;
    const invitation = field("hub-invite", t.invite);
    view.roomId = roomId;
    showStatus(notice, error || "", Boolean(error));
    if (roomId) {
      view.submit = () => run(view, t.connecting, async () => {
        finish(await common.invokeBridge("hub_reconnect", roomId, inviteValue(invitation.input)));
      });
      dialog.showModal();
      await run(view, t.checking, async () => {
        const saved = await common.invokeBridge("hub_invite", roomId);
        invitation.input.value = saved.invite;
        showStatus(status, "");
      });
      invitation.input.focus();
      return;
    }

    const mode = cloneOnly ? null : field("hub-mode", t.mode, "select").input;
    if (mode) {
      common.createNode(mode, "option", t.projectMode).value = "project";
      common.createNode(mode, "option", t.cloneMode).value = "clone";
      mode.value = "project";
    }
    const parent = field("hub-parent", t.parent);
    parent.input.readOnly = true;
    const picker = common.createNode(parent.row, "div", null, "hub-picker");
    picker.appendChild(parent.input);
    const pick = button(picker, "hub-pick-parent", t.pickParent);
    const folder = field("hub-folder", t.folder);
    const branch = branchField();
    const joinMode = () => cloneOnly ? "clone" : mode.value;
    let checked = false;

    function resetCheck() {
      checked = false;
      branch.row.hidden = true;
      folder.row.hidden = true;
      parent.row.hidden = joinMode() !== "clone";
      view.primary.textContent = t.checkInvite;
      showStatus(status, "");
    }
    if (mode) mode.addEventListener("change", resetCheck);
    invitation.input.addEventListener("input", resetCheck);
    pick.addEventListener("click", () => run(view, t.pickParent, async () => {
      const result = await common.invokeBridge("select_folder");
      if (!result.cancelled) parent.input.value = result.path;
      showStatus(status, "");
    }));

    view.submit = () => run(view, checked ? t.connecting : t.checking, async () => {
      const payload = { root, invite: inviteValue(invitation.input), mode: joinMode() };
      if (!checked) {
        const info = await common.invokeBridge("hub_prepare", payload);
        applyBranch(branch, info);
        folder.row.hidden = payload.mode !== "clone";
        folder.input.value = info.folder_name || "";
        checked = true;
        view.primary.textContent = t.join;
        showStatus(status, "");
        return;
      }
      payload.branch = branchValue(branch);
      if (payload.mode === "clone") {
        if (!parent.input.value) throw new Error(t.parentRequired);
        const name = folder.input.value;
        if (!name.trim() || /[\\/:\0]|[. ]$/.test(name)) throw new Error(t.folderInvalid);
        payload.parent_folder = parent.input.value;
        payload.folder_name = name;
      }
      finish(await common.invokeBridge("hub_connect", payload));
    });
    resetCheck();
    dialog.showModal();
    await run(view, t.checking, async () => {
      const state = await common.invokeBridge("hub_get_state");
      parent.input.value = state.last_clone_parent || "";
      showStatus(status, "");
    });
    invitation.input.focus();
  }

  function inviteValue(input) {
    const value = input.value.trim();
    if (!value) throw new Error(t.invalidInvite);
    return value;
  }

  function renderInvite(view, state) {
    const path = state.path === "direct" ? t.direct : state.path === "relay" ? t.relay : t.unknown;
    view.path.textContent = t.path(path);
    showStatus(notice, state.address_changed ? t.addressChanged : "");
  }

  function hasHostInvite(result) {
    const filled = value => typeof value === "string" && value.trim() !== "";
    const isRegion = item => filled(item?.code) && filled(item.name);
    return result?.ok === true && filled(result.invite) && filled(result.path)
      && typeof result.address_changed === "boolean"
      && (typeof result.region === "string" || isRegion(result.region))
      && Array.isArray(result.regions) && result.regions.every(isRegion);
  }

  async function openInvite(roomId, issued) {
    const scope = common.roomScopeKey();
    const view = show(t.invite);
    if (!view) return;
    const { input } = field("hub-invite", t.invite);
    input.readOnly = true;
    view.path = common.createNode(fields, "p", "");
    view.roomId = roomId;
    const copy = button(fields, "hub-copy", t.copy);
    const rotate = button(fields, "hub-new-code", t.newCode);
    copy.disabled = rotate.disabled = true;
    let region;

    function updateRegion(result) {
      if (!Array.isArray(result.regions)) return;
      if (!region) {
        region = field("hub-region", t.relayRegion, "select");
        region.current = common.createNode(region.row, "p", "");
        const change = button(region.row, "hub-change-region", t.changeRegion);
        change.addEventListener("click", async () => {
          if (view.busy) return;
          view.busy = true;
          try {
            if (!(await common.confirmDialog(t.confirmRegionChange))) return;
          } finally {
            view.busy = false;
          }
          return run(view, t.changingRegion, async () => {
            update(await common.invokeBridge("hub_set_region", roomId, region.input.value));
          });
        });
      }
      const value = result.region?.code || result.region;
      region.current.textContent = t.currentRegion(result.region?.name || value || t.unknown);
      region.input.replaceChildren();
      common.createNode(region.input, "option", t.measureRegion).value = "auto";
      for (const item of result.regions) {
        common.createNode(region.input, "option", item.name).value = item.code;
      }
      region.input.value = result.regions.some(item => item.code === value) ? value : "auto";
    }

    function update(result) {
      input.value = result.invite;
      renderInvite(view, result);
      updateRegion(result);
      copy.disabled = rotate.disabled = false;
      showStatus(status, "");
    }

    copy.addEventListener("click", () => run(view, "", async () => {
      if (!(await common.copyText(input.value))) throw new Error(t.copyFailed);
      showStatus(status, t.copied);
    }));
    rotate.addEventListener("click", async () => {
      if (view.busy) return;
      view.busy = true;
      try {
        if (!(await common.confirmDialog(t.confirmNewCode))) return;
      } finally {
        view.busy = false;
      }
      return run(view, t.rotating, async () => update(await common.invokeBridge("hub_new_code", roomId)));
    });
    dialog.showModal();
    await run(view, t.checking, async () => {
      const reuse = common.getCurrentState()?.active_room_id === roomId && hasHostInvite(issued);
      const result = reuse ? issued : await common.invokeBridge("hub_invite", roomId);
      if (scope !== common.roomScopeKey()) return close();
      update(result);
    });
  }

  form.addEventListener("submit", event => {
    event.preventDefault();
    if (current && !current.busy && current.submit) current.submit();
  });
  dialog.addEventListener("cancel", event => {
    event.preventDefault();
    if (current && !current.busy) close();
  });

  hub.renderState = function (state) {
    rooms = state && state.rooms || {};
    for (const roomId of seenFailures) {
      if (!rooms[roomId]?.reconnect_failed) seenFailures.delete(roomId);
    }
    if (current) {
      if (current.busy && current.progressLabel) {
        const percent = state && state.progress;
        showStatus(status, Number.isFinite(percent) ? t.downloadProgress(percent) : current.progressLabel);
      }
      if (current.path && rooms[current.roomId]) renderInvite(current, rooms[current.roomId]);
      return;
    }
    const failed = Object.keys(rooms).find(id => rooms[id].reconnect_failed && !seenFailures.has(id));
    if (failed) {
      seenFailures.add(failed);
      openConnect({ roomId: failed, error: rooms[failed].error });
    }
  };
  hub.showStatus = showStatus;
  hub.openHost = openHost;
  hub.openConnect = openConnect;
  hub.openInvite = openInvite;
})();
