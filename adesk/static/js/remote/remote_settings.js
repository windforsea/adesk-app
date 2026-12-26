(function () {
  "use strict";

  const { common, texts } = window.ADesk;
  if (common.isRemoteScreen()) return;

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
  let listKey = null;
  let targetKey = null;
  let connecting = false;
  let version = 0;
  let regionVersion = 0;
  let regionBusy = false;
  let regionDirty = false;
  let lastStatus = null;
  let errorRegionLoaded = false;
  let tabRegionNeeded = false;
  const clientName = element("remote-client-name");
  const invite = element("remote-invite");
  const targets = element("remote-target-list");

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
  }

  function act(method, ...args) {
    showError("");
    return update(method, ...args);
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

  function deviceRow(device) {
    const row = common.createNode(list, "div", null, "settings-row");
    const info = common.createNode(row, "div", null, "settings-row-info");
    const name = common.createNode(info, "input", null, "form-input settings-input-mid");
    name.type = "text";
    name.maxLength = 60;
    name.value = device.name;
    name.setAttribute("aria-label", labels.name);
    name.addEventListener("change", () => {
      listKey = null;
      act("remote_rename_device", device.id, name.value);
    });
    const details = [labels[device.kind], device.connected ? labels.connected : labels.offline];
    if (device.last_seen_at) {
      const when = new Date(device.last_seen_at * 1000).toLocaleString(document.documentElement.lang || undefined);
      details.push(labels.lastSeen(when));
    }
    common.createNode(info, "span", details.filter(Boolean).join(" · "), "settings-row-desc");
    const controls = common.createNode(row, "div", null, "settings-ctl");
    const revoke = common.createNode(controls, "button", labels.revoke, "btn btn-secondary btn-sm");
    revoke.type = "button";
    revoke.addEventListener("click", () => {
      listKey = null;
      act("remote_revoke_device", device.id);
    });
  }

  function renderDevices(devices) {
    const key = JSON.stringify(devices);
    if (key === listKey || (listKey !== null && list.contains(document.activeElement))) return;
    listKey = key;
    list.textContent = "";
    if (!devices.length) common.createNode(list, "span", labels.empty, "settings-row-desc");
    devices.forEach(deviceRow);
  }

  function renderConnecting(busy) {
    connecting = busy;
    element("remote-client-status").textContent = busy ? labels.connecting : "";
    element("remote-connect").disabled = busy;
    targets.querySelectorAll("button").forEach(button => { button.disabled = busy; });
  }

  async function connect(method, value) {
    if (connecting) return false;
    showError("");
    renderConnecting(true);
    const current = ++version;
    const state = await request(method, value);
    targetKey = null;
    renderConnecting(false);
    if (state && current === version) render(state);
    return Boolean(state);
  }

  function targetRow(target) {
    const row = common.createNode(targets, "div", null, "settings-row");
    const info = common.createNode(row, "div", null, "settings-row-info");
    common.createNode(info, "span", target.name, "settings-row-label");
    const status = target.revoked ? labels.targetRevoked : target.connected ? labels.connected : labels.offline;
    common.createNode(info, "span", status, "settings-row-desc");
    const controls = common.createNode(row, "div", null, "settings-ctl");
    const open = common.createNode(controls, "button", labels.open, "btn btn-secondary btn-sm");
    open.type = "button";
    open.disabled = connecting;
    open.addEventListener("click", () => connect("remote_open_target", target.id));
    const remove = common.createNode(controls, "button", labels.remove, "btn btn-secondary btn-sm");
    remove.type = "button";
    remove.disabled = connecting;
    remove.addEventListener("click", () => {
      targetKey = null;
      act("remote_remove_target", target.id);
    });
  }

  function renderClient(client) {
    if (!client) return;
    if (document.activeElement !== clientName) clientName.value = client.name;
    const key = JSON.stringify(client.targets);
    if (key === targetKey) return;
    targetKey = key;
    targets.textContent = "";
    targets.hidden = !client.targets.length;
    client.targets.forEach(targetRow);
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
    renderClient(state.client);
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
    renderDevices(state.devices);
  }

  function tick() {
    if (!visible()) {
      window.clearInterval(timer);
      timer = null;
      return;
    }
    ticks += 1;
    if (pairing) renderPairing();
    if (ticks % 2 === 0 && !regionBusy) update("remote_get_state");
  }

  panel.addEventListener("settings-tab-shown", function () {
    showError("");
    listKey = null;
    targetKey = null;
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
    if (!await common.confirmDialog(labels.regionConfirm)) return;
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

  toggle.addEventListener("click", function () {
    act("remote_set_enabled", toggle.getAttribute("aria-checked") !== "true");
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

  element("remote-revoke-all").addEventListener("click", async function () {
    if (!await common.confirmDialog(labels.revokeAllConfirm)) return;
    listKey = null;
    act("remote_revoke_all");
  });
})();
