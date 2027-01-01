(function () {
  "use strict";

  const { common, texts } = window.ADesk;
  const remoteScreen = common.isRemoteScreen();

  const labels = texts.remote.settings;
  const hubLabels = texts.hub;
  const element = id => document.getElementById(id);
  const panel = element("settings-panel-remote");
  const list = element("remote-device-list");
  const toggle = element("remote-enabled");
  const regionRow = element("remote-region-row");
  const regionCurrent = element("remote-region-current");
  const regionSelect = element("remote-region-select");
  const regionChange = element("remote-region-change");
  let timer = null;
  let ticks = 0;
  let pairing = null;
  let pcKeyExpires = null;
  let pcKeyInvite = null;
  let listKey = null;
  let deviceState = null;
  let connecting = null;
  let version = 0;
  let regionVersion = 0;
  let regionBusy = false;
  let regionDirty = false;
  let lastStatus = null;
  let errorRegionLoaded = false;
  let tabRegionNeeded = false;
  const clientName = element("remote-client-name");
  const invite = element("remote-invite");

  function visible() {
    return !panel.hidden && element("modal-settings").style.display !== "none";
  }

  function showError(message) {
    const bar = element("remote-settings-error");
    bar.textContent = message;
    bar.hidden = !message;
  }

  async function request(method, ...args) {
    try {
      return await common.invokeBridge(method, ...args);
    } catch (error) {
      showError(error.message || String(error));
      return null;
    }
  }

  async function update(method, ...args) {
    const current = ++version;
    const state = await request(method, ...args);
    if (state && current === version) render(state);
    return state;
  }

  function act(method, ...args) {
    showError("");
    return update(method, ...args);
  }

  async function keepsConnection(message) {
    if (!remoteScreen) return common.confirmDialog(message);
    return common.confirmDialog([labels.disconnectWarning, message].filter(Boolean).join("\n\n"));
  }

  function renderPairing() {
    const seconds = pairing ? Math.max(0, Math.ceil((pairing.deadline - Date.now()) / 1000)) : 0;
    if (!seconds) pairing = null;
    element("remote-code").hidden = !pairing;
    element("remote-copy").hidden = !pairing;
    element("remote-copy").textContent = labels.copy;
    element("remote-code-time").textContent = pairing
      ? labels.remaining(Math.floor(seconds / 60) + ":" + String(seconds % 60).padStart(2, "0"))
      : "";
    const image = element("remote-qr");
    image.hidden = !(pairing && pairing.qr);
    if (pairing && pairing.qr) image.setAttribute("src", pairing.qr);
    else image.removeAttribute("src");
    element("remote-qr-missing").hidden = !pairing || Boolean(pairing.qr);
  }

  function renderPcKey() {
    const minutes = pcKeyExpires ? Math.max(0, Math.ceil((pcKeyExpires * 1000 - Date.now()) / 60000)) : 0;
    if (!minutes) {
      pcKeyExpires = null;
      pcKeyInvite = null;
    }
    element("remote-pc-key-copy").hidden = !pcKeyInvite;
    element("remote-pc-key-copy").textContent = labels.copy;
    element("remote-pc-key-cancel").hidden = !minutes;
    element("remote-pc-key-time").textContent = minutes
      ? labels.remaining(labels.duration(Math.floor(minutes / 1440), Math.floor(minutes / 60) % 24, minutes % 60))
      : "";
  }

  function showPcKey(expires) {
    if (expires === pcKeyExpires) return;
    pcKeyExpires = expires;
    pcKeyInvite = null;
    renderPcKey();
  }

  function deviceRow(device, target) {
    const row = common.createNode(list, "div", null, "settings-row");
    const info = common.createNode(row, "div", null, "settings-row-info");
    const kind = device ? labels[device.kind] : labels.pc;
    const label = (device ? device.name : target.name)?.trim() || kind;
    common.createNode(info, "span", label, "settings-row-label");
    const connected = device?.connected || target?.connected;
    const details = [kind];
    if (target && connecting === target.id) details.push(labels.connecting);
    else details.push(connected ? labels.connected : labels.offline);
    if (target?.revoked) details.push(labels.targetRevoked);
    if (device?.last_seen_at) {
      const when = new Date(device.last_seen_at * 1000).toLocaleString(document.documentElement.lang || undefined);
      details.push(labels.lastSeen(when));
    }
    common.createNode(info, "span", details.filter(Boolean).join(" · "), "settings-row-desc");
    const controls = common.createNode(row, "div", null, "settings-ctl");
    if (!remoteScreen && target && !target.revoked) {
      const open = common.createNode(controls, "button", labels.open, "btn btn-secondary btn-sm");
      open.type = "button";
      open.addEventListener("click", () => connect("remote_open_target", target.id));
    }
    const revoke = common.createNode(controls, "button", labels.revoke, "btn btn-secondary btn-sm");
    revoke.type = "button";
    revoke.addEventListener("click", async () => {
      if (remoteScreen && !await keepsConnection()) return;
      if (device) act("remote_revoke_device", device.id);
      else act("remote_remove_target", target.id);
    });
  }

  function renderDevices(devices, saved = []) {
    const key = JSON.stringify([devices, saved, connecting]);
    if (key === listKey) return;
    listKey = key;
    list.textContent = "";
    const remaining = new Map(saved.map(target => [target.id, target]));
    for (const device of devices) {
      deviceRow(device, remaining.get(device.target_id));
      remaining.delete(device.target_id);
    }
    if (!remoteScreen) remaining.forEach(target => deviceRow(null, target));
    if (!list.children.length) common.createNode(list, "span", labels.empty, "settings-row-desc");
    lockButtons();
  }

  function lockButtons() {
    const busy = connecting !== null;
    element("remote-connect").disabled = busy;
    list.querySelectorAll("button").forEach(button => { button.disabled = busy; });
  }

  function renderConnecting(id) {
    connecting = id;
    element("remote-client-status").textContent = id === "" ? labels.connecting : "";
    lockButtons();
    if (deviceState) renderDevices(deviceState.devices, deviceState.client?.targets);
  }

  async function connect(method, value) {
    if (connecting !== null) return false;
    showError("");
    renderConnecting(method === "remote_open_target" ? value : "");
    const current = ++version;
    const state = await request(method, value);
    renderConnecting(null);
    if (state && current === version) render(state);
    return Boolean(state);
  }

  function renderRegionControls(status) {
    const locked = regionBusy || status === "opening";
    regionSelect.disabled = locked;
    regionChange.disabled = locked;
    regionChange.textContent = regionBusy ? hubLabels.changingRegion : hubLabels.changeRegion;
  }

  async function loadRegion() {
    const current = ++regionVersion;
    const result = await request("remote_get_region");
    if (!result || current !== regionVersion) return;
    const preserve = regionDirty || document.activeElement === regionSelect;
    const selected = regionSelect.value;
    common.fillRegion(regionSelect, regionCurrent, result);
    if (preserve && Array.from(regionSelect.children).some(opt => opt.value === selected)) {
      regionSelect.value = selected;
    }
  }

  function render(state) {
    deviceState = state;
    if (!remoteScreen && state.client && document.activeElement !== clientName) clientName.value = state.client.name;
    toggle.setAttribute("aria-checked", String(state.enabled));
    const status = !state.enabled ? "off" : state.running ? state.status : "error";
    element("remote-status").textContent = state.enabled && state.error
      ? labels[status] + ": " + state.error
      : labels[status];
    element("remote-pairing").hidden = status !== "ready";
    if (status !== "ready" || !state.code_active) pairing = null;
    regionRow.hidden = !state.enabled;
    renderRegionControls(status);
    if (!state.enabled) {
      regionVersion += 1;
      regionDirty = false;
      tabRegionNeeded = false;
      errorRegionLoaded = false;
    } else {
      const shouldLoad = tabRegionNeeded
        || (status === "ready" && lastStatus !== "ready")
        || (status === "error" && !errorRegionLoaded);
      if (shouldLoad) {
        tabRegionNeeded = false;
        if (status === "error") errorRegionLoaded = true;
        loadRegion();
      }
    }
    lastStatus = status;
    renderPairing();
    showPcKey(state.pc_key_expires_at || null);
    renderDevices(state.devices, state.client?.targets);
  }

  function tick() {
    if (!visible()) {
      window.clearInterval(timer);
      timer = null;
      return;
    }
    ticks += 1;
    if (pairing) renderPairing();
    if (pcKeyExpires && ticks % 60 === 0) renderPcKey();
    if (ticks % 2 === 0 && !regionBusy) update("remote_get_state");
  }

  element("remote-client-name-row").hidden = remoteScreen;
  element("remote-client").hidden = remoteScreen;

  panel.addEventListener("settings-tab-shown", function () {
    showError("");
    listKey = null;
    pcKeyInvite = null;
    renderPcKey();
    regionDirty = false;
    lastStatus = null;
    errorRegionLoaded = false;
    tabRegionNeeded = true;
    regionVersion += 1;
    update("remote_get_state");
    if (timer === null) timer = window.setInterval(tick, 1000);
  });

  regionSelect.addEventListener("change", function () {
    regionDirty = true;
  });

  regionChange.addEventListener("click", async function () {
    if (regionBusy || !regionSelect.value) return;
    const value = regionSelect.value;
    if (!await keepsConnection(labels.regionConfirm)) return;
    showError("");
    regionBusy = true;
    renderRegionControls(lastStatus);
    const current = ++version;
    const state = await request("remote_set_region", value);
    regionBusy = false;
    if (state && current === version) {
      regionDirty = false;
      pairing = null;
      listKey = null;
      if (state.status === "ready") lastStatus = null;
      render(state);
    } else {
      renderRegionControls(lastStatus);
    }
  });

  clientName.addEventListener("change", function () {
    act("remote_set_client_name", clientName.value);
  });

  element("remote-connect").addEventListener("click", async function () {
    const value = invite.value.trim();
    if (value && await connect("remote_connect", value)) invite.value = "";
  });

  toggle.addEventListener("click", async function () {
    const enable = toggle.getAttribute("aria-checked") !== "true";
    if (remoteScreen && !enable && !await keepsConnection()) return;
    act("remote_set_enabled", enable);
  });

  element("remote-new-code").addEventListener("click", async function () {
    showError("");
    const result = await request("remote_new_code");
    if (!result) return;
    version += 1;
    pairing = { invite: result.invite, qr: result.qr, deadline: Date.now() + result.expires_in * 1000 };
    renderPairing();
  });

  element("remote-copy").addEventListener("click", async function () {
    if (!pairing) return;
    if (await common.copyText(pairing.invite)) element("remote-copy").textContent = labels.copied;
    else showError(labels.copyFailed);
  });

  element("remote-pc-key-new").addEventListener("click", async function () {
    showError("");
    const result = await request("remote_new_pc_key");
    if (!result) return;
    version += 1;
    pcKeyExpires = result.expires_at;
    pcKeyInvite = result.invite;
    renderPcKey();
  });

  element("remote-pc-key-copy").addEventListener("click", async function () {
    if (!pcKeyInvite) return;
    if (await common.copyText(pcKeyInvite)) element("remote-pc-key-copy").textContent = labels.copied;
    else showError(labels.copyFailed);
  });

  element("remote-pc-key-cancel").addEventListener("click", function () {
    act("remote_discard_pc_key");
  });

  element("remote-revoke-all").addEventListener("click", async function () {
    if (!await keepsConnection(labels.revokeAllConfirm)) return;
    listKey = null;
    act("remote_revoke_all");
  });
})();
