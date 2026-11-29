(function () {
  "use strict";

  const { common, texts, settings } = window.ADesk;

  const agentSettingsList = document.getElementById("agent-settings-list");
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

  function updateCliSetupRows(clis) {
    if (!Array.isArray(clis) || !agentSettingsList) return;
    clis.forEach(function (cli) {
      if (!cli || !cli.name) return;
      const card = agentSettingsList.querySelector('[data-cli-name="' + cli.name + '"]');
      if (!card) return;

      const statusMsg = card.querySelector(".cli-status-msg");
      if (statusMsg) {
        const msg = cli.error || cli.update_error || cli.message || "";
        statusMsg.textContent = msg;
        statusMsg.style.display = msg ? "block" : "none";
      }
      const expiryMsg = card.querySelector(".cli-expiry-msg");
      if (expiryMsg) {
        const notice = typeof cli.login_expiry_notice === "string" ? cli.login_expiry_notice : "";
        expiryMsg.textContent = notice;
        expiryMsg.style.display = notice ? "block" : "none";
      }
      const version = card.querySelector(".cli-version");
      if (version) {
        version.textContent = cli.version ? TEXTS.installedVersion(cli.version) : "";
        version.style.display = cli.version ? "block" : "none";
      }

      const btn = card.querySelector(".cli-action-btn");
      if (btn) {
        const action = cliAction(cli);
        const label = action === "login" ? TEXTS.login : TEXTS.install;

        btn.textContent = label;
        btn.setAttribute("data-action", action || "");
        btn.style.display = action === null ? "none" : "";
        btn.disabled = action === null || Boolean(cli.busy) || cliRequests.has(cli.name);
      }
    });
  }

  async function pollCliSetup() {
    if (isCliPollingActive) return;
    isCliPollingActive = true;
    try {
      const adapter = window.pywebview && window.pywebview.api;
      if (!adapter || typeof adapter.get_cli_setup !== "function") {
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
    const adapter = window.pywebview && window.pywebview.api;
    if (!adapter || typeof adapter.get_cli_setup !== "function") return;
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
    if (!btn || btn.disabled || btn.style.display === "none") return;
    cliRequests.add(name);
    btn.disabled = true;
    try {
      const res = await common.invokeBridge("run_cli_setup", name);
      if (res && res.ok && Array.isArray(res.clis)) {
        cliRequests.delete(name);
        lastCliSetup = res;
        updateCliSetupRows(res.clis);
        startCliPolling();
      } else {
        throw new Error((res && res.error) || TEXTS.actionError);
      }
    } catch (err) {
      cliRequests.delete(name);
      try {
        const adapter = window.pywebview && window.pywebview.api;
        if (adapter && typeof adapter.get_cli_setup === "function") {
          const recoverRes = await common.invokeBridge("get_cli_setup", false);
          if (recoverRes && recoverRes.ok && Array.isArray(recoverRes.clis)) {
            lastCliSetup = recoverRes;
            updateCliSetupRows(recoverRes.clis);
          } else {
            btn.disabled = false;
          }
        } else {
          btn.disabled = false;
        }
      } catch (recoverErr) {
        btn.disabled = false;
      }
      settings._showSettingsError(TEXTS.actionFailed + (err.message || String(err)));
    } finally {
      cliRequests.delete(name);
    }
  }

  function refreshInitialCliSetup() {
    if (cliSetupInitialStarted) return;
    cliSetupInitialStarted = true;
    settings.refreshCliSetup();
  }

  settings.refreshInitialCliSetup = refreshInitialCliSetup;
  settings.refreshInitialCliSetupWhenReady = function () {
    const adapter = window.pywebview && window.pywebview.api;
    if (common.isBackendReady() && adapter && typeof adapter.get_cli_setup === "function") refreshInitialCliSetup();
  };
  settings.getLastCliSetup = function () { return lastCliSetup; };
  settings._cliAction = cliAction;
  settings.refreshCliSetup = refreshCliSetup;
  settings._handleCliAction = handleCliAction;
})();
