(function () {
  "use strict";

  const { common, texts, settings } = window.ADesk;

  const agentSettingsList = document.getElementById("agent-settings-list");
  if (common.isRemoteScreen() && !common.isRemotePhone()) {
    const notice = document.createElement("p");
    notice.className = "field-hint";
    notice.textContent = texts.remote.cliLoginNotice;
    document.getElementById("settings-panel-cli").appendChild(notice);
  }
  let lastCliSetup;
  const TEXTS = texts.settingsCli;

  let cliPollTimer = null;
  let isCliPollingActive = false;
  const cliRequests = new Set();
  let cliSetupInitialStarted = false;

  function cliAction(cli) {
    if (cli.action !== undefined) return cli.action === "update" ? null : cli.action;
    return !cli.installed ? "install" : cli.logged_in === true ? null : "login";
  }

  function cliActionLabel(action) {
    return action === "login" ? TEXTS.login : TEXTS.install;
  }

  function hasCliSetupApi() {
    const adapter = window.pywebview && window.pywebview.api;
    return Boolean(adapter && typeof adapter.get_cli_setup === "function");
  }

  function updateCliSetupRows(clis) {
    if (!Array.isArray(clis) || !agentSettingsList) return;
    clis.forEach(function (cli) {
      if (!cli || !cli.name) return;
      const card = agentSettingsList.querySelector('[data-cli-name="' + cli.name + '"]');
      if (!card) return;

      updateCliCard(card, cli);
    });
  }

  function updateCliCard(card, cli) {
    const status = card.querySelector(".cli-status-msg");
    const message = cli.error || cli.update_error || cli.message || "";
    if (status) {
      status.textContent = message;
      status.style.display = message ? "block" : "none";
    }
    const capability = card.querySelector(".cli-capability-msg");
    if (capability) {
      const agent = (common.getCurrentState()?.settings?.agents || []).find(function (a) { return a && a.name === cli.name; });
      const rawNote = cli.capability_note !== undefined ? cli.capability_note : (agent && agent.capability_note) || "";
      const note = rawNote && rawNote !== message ? rawNote : "";
      capability.textContent = note;
      capability.style.display = note ? "block" : "none";
    }
    const expiry = card.querySelector(".cli-expiry-msg");
    if (expiry) {
      const notice = typeof cli.login_expiry_notice === "string" ? cli.login_expiry_notice : "";
      expiry.textContent = notice;
      expiry.style.display = notice ? "block" : "none";
    }
    const version = card.querySelector(".cli-version");
    if (version) {
      version.textContent = cli.version ? TEXTS.installedVersion(cli.version) : "";
      version.style.display = cli.version ? "block" : "none";
    }

    const btn = card.querySelector(".cli-action-btn");
    if (btn) {
      const action = cliAction(cli);
      btn.textContent = cliActionLabel(action);
      btn.setAttribute("data-action", action || "");
      btn.style.display = action === null ? "none" : "";
      btn.disabled = action === null || Boolean(cli.busy) || cliRequests.has(cli.name);
    }
  }

  async function pollCliSetup() {
    if (isCliPollingActive) return;
    isCliPollingActive = true;
    try {
      if (!hasCliSetupApi()) {
        stopCliPolling();
        return;
      }
      const res = await common.invokeBridge("get_cli_setup", false);
      if (res && res.ok && Array.isArray(res.clis)) {
        lastCliSetup = res;
        updateCliSetupRows(res.clis);

        const allNotBusy = res.clis.every(function (c) { return !c.busy; });
        if (!res.checking && allNotBusy) {
          stopCliPolling();
          return;
        }
      }
    } catch (err) {
    } finally {
      isCliPollingActive = false;
    }

    if (cliPollTimer !== null) {
      cliPollTimer = setTimeout(pollCliSetup, 1000);
    }
  }

  function startCliPolling() {
    if (cliPollTimer !== null) return;
    cliPollTimer = setTimeout(pollCliSetup, 1000);
  }

  function stopCliPolling() {
    if (cliPollTimer !== null) {
      clearTimeout(cliPollTimer);
      cliPollTimer = null;
    }
    isCliPollingActive = false;
  }

  async function refreshCliSetup() {
    if (!hasCliSetupApi()) return;
    try {
      const res = await common.invokeBridge("get_cli_setup", true);
      if (!res || !res.ok || !Array.isArray(res.clis)) return;
      lastCliSetup = res;
      updateCliSetupRows(res.clis);
      if (res.checking || res.clis.some(function (c) { return c.busy; })) startCliPolling();
    } catch (err) {
    }
  }

  async function handleCliAction(name, btn) {
    if (cliRequests.has(name) || !btn || btn.disabled || btn.style.display === "none") return;
    cliRequests.add(name);
    btn.disabled = true;
    try {
      const res = await common.invokeBridge("run_cli_setup", name);
      if (res && res.ok && Array.isArray(res.clis)) {
        lastCliSetup = res;
        updateCliSetupRows(res.clis);
        startCliPolling();
      } else {
        throw new Error((res && res.error) || TEXTS.actionError);
      }
    } catch (err) {
      try {
        if (hasCliSetupApi()) {
          const recoverRes = await common.invokeBridge("get_cli_setup", false);
          if (recoverRes && recoverRes.ok && Array.isArray(recoverRes.clis)) {
            lastCliSetup = recoverRes;
          }
        }
      } catch (recoverErr) {
      }
      settings._showSettingsError(TEXTS.actionFailed + (err.message || String(err)));
    } finally {
      cliRequests.delete(name);
      const row = lastCliSetup?.clis?.find(cli => cli.name === name);
      if (row) {
        updateCliSetupRows([row]);
        if (row.busy) startCliPolling();
      } else {
        const card = agentSettingsList.querySelector('[data-cli-name="' + name + '"]');
        const currentButton = card?.querySelector(".cli-action-btn");
        if (currentButton) currentButton.disabled = currentButton.style.display === "none";
      }
    }
  }

  function refreshInitialCliSetup() {
    if (cliSetupInitialStarted) return;
    cliSetupInitialStarted = true;
    settings.refreshCliSetup();
  }

  settings.refreshInitialCliSetup = refreshInitialCliSetup;
  settings.refreshInitialCliSetupWhenReady = function () {
    if (common.isBackendReady() && hasCliSetupApi()) refreshInitialCliSetup();
  };
  settings.getLastCliSetup = function () { return lastCliSetup; };
  settings._updateCliCard = updateCliCard;
  settings.refreshCliSetup = refreshCliSetup;
  settings._handleCliAction = handleCliAction;
})();
