(function () {
  "use strict";

  const { common, texts, web, pet, settings: settingsUI } = window.ADesk;

  const TEXTS = texts.settings;

  const inputTextScale = document.getElementById("input-text-scale");
  const modalSettings = document.getElementById("modal-settings");
  const settingsErrorBar = document.getElementById("settings-error-bar");
  const inputOperatorName = document.getElementById("input-operator-name");
  const inputWebUrlRight = document.getElementById("input-web-url-right");
  const agentSettingsList = document.getElementById("agent-settings-list");
  let appliedTextScale = 1;
  let confirmedTextScale = 1;
  let previewTextScale = null;
  let previewAppearance = null;
  let textScalePending = 0;
  let isSavingSettings = false;
  let settingsOpenVersion = 0;

  const TEXT_SCALES = [0.9, 1, 1.15, 1.3, 1.5];
  let textScaleSaveQueue = Promise.resolve();
  let textScaleSaveVersion = 0;
  let pageZoomQueue = Promise.resolve();
  let pageZoomAvailable = true;

  function isSwitchOn(id, fallback = false) {
    const el = document.getElementById(id);
    return el ? el.getAttribute("aria-checked") === "true" : fallback;
  }

  function bindSwitchButton(el, onChange) {
    if (!el || el.getAttribute("data-switch-bound") === "1") return;
    el.setAttribute("data-switch-bound", "1");
    el.addEventListener("click", function () {
      if (el.disabled) return;
      const next = el.getAttribute("aria-checked") !== "true";
      el.setAttribute("aria-checked", String(next));
      if (onChange) onChange(next);
    });
  }

  function syncGlassSlidersDisabled(enabled) {
    const controls = document.querySelector(".glass-controls");
    if (controls) controls.classList.toggle("is-disabled", !enabled);
    ["input-glass-opacity", "input-glass-blur"].forEach(function (id) {
      const slider = document.getElementById(id);
      if (slider) slider.disabled = !enabled;
    });
  }

  function applyTextScale(value) {
    const scale = TEXT_SCALES.indexOf(value) === -1 ? 1 : value;
    appliedTextScale = scale;
    if (inputTextScale) inputTextScale.value = String(scale);
    pageZoomQueue = pageZoomQueue.then(async function () {
      if (!pageZoomAvailable) return;
      if (common.isBackendWaiting()) return;
      try {
        const result = await common.invokeBridge("set_page_zoom", scale);
        if (!result || result.ok !== true) throw new Error((result && result.error) || TEXTS.zoomUnsupported);
      } catch (err) {
        pageZoomAvailable = false;
        if (inputTextScale) inputTextScale.disabled = true;
        const description = document.getElementById("text-scale-description");
        if (description) description.textContent = TEXTS.zoomUnavailable + (err.message || String(err));
      }
    });
    return pageZoomQueue;
  }

  function closeSettingsModal() {
    pet.setPreviewPet(null);
    pet.updatePet(common.getCurrentState());
    previewAppearance = null;
    common.applyAppearance(common.getConfirmedAppearance());
    previewTextScale = null;
    applyTextScale(confirmedTextScale);
    modalSettings.style.display = "none";
    if (settingsErrorBar) settingsErrorBar.style.display = "none";
  }

  function handleTextScaleKey(e) {
    if (!e.ctrlKey || e.altKey || e.metaKey || ["=", "+", "-", "0"].indexOf(e.key) === -1) return;
    e.preventDefault();
    if (!pageZoomAvailable) return;
    const index = TEXT_SCALES.indexOf(appliedTextScale);
    const scale = e.key === "0" ? 1 : TEXT_SCALES[Math.max(0, Math.min(TEXT_SCALES.length - 1,
      index + (e.key === "-" ? -1 : 1)))];
    applyTextScale(scale);
    if (previewTextScale !== null) previewTextScale = scale;
    const version = ++textScaleSaveVersion;
    textScalePending++;
    textScaleSaveQueue = textScaleSaveQueue.then(async function () {
      try {
        const res = await common.invokeBridge("save_text_scale", scale);
        if (!res || res.ok !== true) throw new Error((res && res.error) || TEXTS.textScaleSaveError);
        confirmedTextScale = scale;
      } catch (err) {
        common.showInputError(TEXTS.textScaleSaveFailed + (err.message || String(err)));
      } finally {
        textScalePending--;
        if (version === textScaleSaveVersion) {
          if (previewTextScale !== null && previewTextScale !== scale) {
            applyTextScale(previewTextScale);
          } else {
            if (previewTextScale !== null) previewTextScale = confirmedTextScale;
            applyTextScale(confirmedTextScale);
          }
        }
      }
    });
  }

  function showSettingsError(msg) {
    if (settingsErrorBar) {
      settingsErrorBar.textContent = msg;
      settingsErrorBar.style.display = "block";
      const form = document.getElementById("form-settings");
      form.scrollTop = form.scrollHeight;
    } else {
      alert(msg);
    }
  }

  function openSettingsModal() {
    if (!common.getCurrentState() || !common.getCurrentState().settings) return;
    settingsOpenVersion += 1;
    const settings = common.getCurrentState().settings;
    fillAppearanceControls(settings);
    fillStepAndDeskSettings(settings);
    fillOperatorAndWebSettings(settings);
    renderAgentSettings(settings);

    modalSettings.style.display = "flex";
    settingsUI._restoreSettingsTab();

    settingsUI.refreshCliSetup();
  }

  function screenLanguage(settings) {
    return settings.ui_language || document.documentElement.getAttribute("lang");
  }

  function fillAppearanceControls(settings) {
    document.getElementById("input-ui-language").value = screenLanguage(settings);
    pet.setPreviewPet(settings.pet_choice || "none");
    document.getElementById("input-pet-choice").value = pet.getPreviewPet();
    previewAppearance = common.appearanceSettings(settings);
    document.getElementById("input-ui-theme").value = previewAppearance.ui_theme;
    document.getElementById("input-glass-opacity").value = String(previewAppearance.glass_opacity);
    document.getElementById("input-glass-blur").value = String(previewAppearance.glass_blur);
    const glassSwitch = document.getElementById("input-glass-enabled");
    glassSwitch.setAttribute("aria-checked", String(previewAppearance.glass_enabled));
    syncGlassSlidersDisabled(previewAppearance.glass_enabled);
    updateAppearancePreview();
  }

  function fillStepAndDeskSettings(settings) {
    const antigravitySwitch = document.getElementById("input-antigravity-allowed");
    antigravitySwitch.setAttribute("aria-checked", String(settings.antigravity_allowed === true));
    const apiSwitch = document.getElementById("input-claude-api-fallback");
    apiSwitch.setAttribute("aria-checked", String(settings.claude_api_fallback === true));
    const keyHint = document.getElementById("claude-api-key-hint");
    keyHint.hidden = common.getCurrentState().claude_api_key_present === true;
    keyHint.style.display = keyHint.hidden ? "none" : "";
    [
      ["step_continue_five_hour", 20],
      ["task_no_output_alert_seconds", 600],
      ["task_review_interval_seconds", 1800],
      ["delegation_max_running", 5]
    ].forEach(function ([key, fallback]) {
      const input = document.getElementById("input-" + key);
      if (input) input.value = settings[key] === undefined ? fallback : settings[key];
    });
    const guideSwitch = document.getElementById("input-desk-delegation-guide");
    if (guideSwitch) {
      guideSwitch.setAttribute("aria-checked", String(settings.desk_delegation_guide !== false));
      bindSwitchButton(guideSwitch);
    }
    const memorySwitch = document.getElementById("input-desk-memory");
    if (memorySwitch) {
      memorySwitch.setAttribute("aria-checked", String(settings.desk_memory === true));
      bindSwitchButton(memorySwitch);
    }
    const memoryDirInput = document.getElementById("input-desk-memory-dir");
    if (memoryDirInput) memoryDirInput.value = settings.desk_memory_dir || "";
  }

  function fillOperatorAndWebSettings(settings) {
    previewTextScale = confirmedTextScale;
    applyTextScale(previewTextScale);

    const opName = settings.operator_name || settings.worker || "";
    if (inputOperatorName) {
      inputOperatorName.value = opName;
      inputOperatorName.disabled = false;
    }
    const attentionSwitch = document.getElementById("input-attention-flash");
    if (attentionSwitch) {
      attentionSwitch.setAttribute("aria-checked", String(settings.attention_flash !== false));
      bindSwitchButton(attentionSwitch);
    }
    const retainSwitch = document.getElementById("input-retain-plan-files");
    if (retainSwitch) {
      retainSwitch.setAttribute("aria-checked", String(settings.retain_plan_files === true));
      bindSwitchButton(retainSwitch);
    }
    const retentionInput = document.getElementById("input-runtime-retention-days");
    if (retentionInput) {
      retentionInput.value = String(settings.runtime_retention_days === undefined ? 14 : settings.runtime_retention_days);
      updateRuntimeRetentionHint();
    }
    document.getElementById("input-computer-start-folder").value = settings.computer_start_folder || "";
    document.getElementById("input-context-warn-tokens").value = String(settings.context_warn_tokens ?? common.CONTEXT_WARN_DEFAULT);

    const currentUrls = settings.web_urls || web.getConfirmedWebUrls() || web.DEFAULT_WEB_URLS;
    if (inputWebUrlRight) {
      inputWebUrlRight.value = currentUrls.right || "";
    }

    if (settingsErrorBar) {
      settingsErrorBar.style.display = "none";
      settingsErrorBar.textContent = "";
    }
  }

  function renderAgentSettings(settings) {
    agentSettingsList.replaceChildren();
    const lastCliSetup = settingsUI.getLastCliSetup();
    const agents = settings.agents || [];
    for (let i = 0; i < agents.length; i++) {
      const a = agents[i];
      const card = document.createElement("div");
      card.className = "cli-card";
      card.setAttribute("data-cli-name", a.name);

      const cachedCli = (lastCliSetup && Array.isArray(lastCliSetup.clis))
        ? lastCliSetup.clis.find(function (c) { return c && c.name === a.name; })
        : null;

      const isInstalled = cachedCli ? Boolean(cachedCli.installed) : Boolean(a.installed);
      const isLoggedIn = cachedCli ? cachedCli.logged_in : null;

      const action = settingsUI._cliAction(cachedCli || {installed: isInstalled, logged_in: isLoggedIn});
      const btnLabel = settingsUI._cliActionLabel(action);

      const infoEl = document.createElement("div");
      infoEl.className = "cli-card-info";

      const nameRow = document.createElement("div");
      nameRow.className = "cli-name-row";
      const nameStrong = document.createElement("strong");
      nameStrong.textContent = a.name;
      nameRow.appendChild(nameStrong);
      infoEl.appendChild(nameRow);
      const versionRow = document.createElement("div");
      versionRow.className = "cli-version-row";
      const versionEl = document.createElement("span");
      versionEl.className = "cli-version";
      versionEl.textContent = cachedCli && cachedCli.version ? texts.settingsCli.installedVersion(cachedCli.version) : "";
      versionEl.style.display = versionEl.textContent ? "block" : "none";
      versionRow.appendChild(versionEl);
      infoEl.appendChild(versionRow);

      const statusMsgEl = document.createElement("div");
      statusMsgEl.className = "cli-status-msg";
      const initMsg = cachedCli ? (cachedCli.error || cachedCli.update_error || cachedCli.message || "") : "";
      statusMsgEl.textContent = initMsg;
      statusMsgEl.style.display = initMsg ? "block" : "none";

      const expiryMsgEl = document.createElement("div");
      expiryMsgEl.className = "cli-expiry-msg";
      const initExpiry = cachedCli && typeof cachedCli.login_expiry_notice === "string" ? cachedCli.login_expiry_notice : "";
      expiryMsgEl.textContent = initExpiry;
      expiryMsgEl.style.display = initExpiry ? "block" : "none";

      const capabilityMsgEl = document.createElement("div");
      capabilityMsgEl.className = "cli-capability-msg";
      capabilityMsgEl.textContent = a.capability_note || "";
      capabilityMsgEl.style.display = a.capability_note ? "block" : "none";

      const footerEl = document.createElement("div");
      footerEl.className = "cli-card-footer";

      const actionBtn = document.createElement("button");
      actionBtn.type = "button";
      actionBtn.className = "btn btn-xs btn-secondary cli-action-btn";
      actionBtn.textContent = btnLabel;
      actionBtn.setAttribute("data-action", action || "");
      actionBtn.setAttribute("data-cli-name", a.name);
      actionBtn.style.display = action === null ? "none" : "";
      actionBtn.disabled = action === null || Boolean(cachedCli && cachedCli.busy) || settingsUI._hasCliRequest(a.name);
      actionBtn.addEventListener("click", function () {
        settingsUI._handleCliAction(a.name, actionBtn);
      });
      footerEl.appendChild(actionBtn);
      footerEl.appendChild(statusMsgEl);
      footerEl.appendChild(expiryMsgEl);
      footerEl.appendChild(capabilityMsgEl);

      card.appendChild(infoEl);
      card.appendChild(footerEl);
      agentSettingsList.appendChild(card);
    }
  }

  async function handleSaveSettings() {
    if (isSavingSettings) return;
    if (settingsErrorBar) {
      settingsErrorBar.style.display = "none";
      settingsErrorBar.textContent = "";
    }

    const operatorName = inputOperatorName ? inputOperatorName.value.trim() : "";
    const existingWorker = common.workerName(common.getCurrentState());

    const settings = (common.getCurrentState() && common.getCurrentState().settings) || {};
    const currentUrls = settings.web_urls || web.getConfirmedWebUrls() || web.DEFAULT_WEB_URLS;
    const rightRaw = inputWebUrlRight ? inputWebUrlRight.value : "";

    const rightCheck = common.validateWebUrl(rightRaw, web.DEFAULT_WEB_URLS.right);
    if (!rightCheck.valid) {
      showSettingsError(TEXTS.rightUrlError + rightCheck.error);
      return;
    }

    const webUrlsPayload = {
      left: currentUrls.left ?? web.DEFAULT_WEB_URLS.left,
      right: rightCheck.url
    };

    const retentionEl = document.getElementById("input-runtime-retention-days");
    const retentionRaw = retentionEl ? String(retentionEl.value).trim() : "14";
    const retentionDays = retentionRaw === "" ? NaN : Number(retentionRaw);
    if (!Number.isInteger(retentionDays) || retentionDays < 0) {
      showSettingsError(TEXTS.retentionInvalid);
      return;
    }

    const computerStartFolder = document.getElementById("input-computer-start-folder").value.trim();
    const contextWarnRaw = document.getElementById("input-context-warn-tokens").value.trim();
    const contextWarnTokens = contextWarnRaw === "" ? NaN : Number(contextWarnRaw);
    if (!Number.isInteger(contextWarnTokens) || contextWarnTokens < 0) {
      showSettingsError(TEXTS.contextWarnInvalid);
      return;
    }

    const maxRunningRaw = String(document.getElementById("input-delegation_max_running").value).trim();
    const delegationMaxRunning = maxRunningRaw === "" ? NaN : Number(maxRunningRaw);
    if (!Number.isInteger(delegationMaxRunning) || delegationMaxRunning < 1) {
      showSettingsError(TEXTS.delegationMaxRunningInvalid);
      return;
    }

    isSavingSettings = true;
    const saveButton = document.getElementById("btn-save-settings");
    saveButton.disabled = true;
    const openVersion = settingsOpenVersion;
    const isSameWindow = () => openVersion === settingsOpenVersion && settingsUI.isSettingsOpen();
    try {
      const requestedTextScale = Number(inputTextScale.value);
      const requestedAppearance = readAppearanceControls();
      const requestedPet = document.getElementById("input-pet-choice").value;
      const payload = {
        ...requestedAppearance,
        ui_language: document.getElementById("input-ui-language").value,
        pet_choice: requestedPet,
        pet_enabled: requestedPet !== "none",
        operator_name: operatorName,
        worker: operatorName || existingWorker,
        retain_plan_files: isSwitchOn("input-retain-plan-files"),
        attention_flash: isSwitchOn("input-attention-flash"),
        runtime_retention_days: retentionDays,
        context_warn_tokens: contextWarnTokens,
        ...(computerStartFolder !== (settings.computer_start_folder || "") ? { computer_start_folder: computerStartFolder } : {}),
        step_continue_five_hour: Number(document.getElementById("input-step_continue_five_hour").value),
        task_no_output_alert_seconds: Number(document.getElementById("input-task_no_output_alert_seconds").value),
        task_review_interval_seconds: Number(document.getElementById("input-task_review_interval_seconds").value),
        delegation_max_running: delegationMaxRunning,
        claude_api_fallback: isSwitchOn("input-claude-api-fallback"),
        antigravity_allowed: isSwitchOn("input-antigravity-allowed"),
        web_urls: webUrlsPayload,
        text_scale: requestedTextScale,
        desk_delegation_guide: isSwitchOn("input-desk-delegation-guide"),
        desk_memory: isSwitchOn("input-desk-memory"),
        desk_memory_dir: document.getElementById("input-desk-memory-dir").value.trim()
      };
      await textScaleSaveQueue;
      const res = await common.invokeBridge("save_settings", payload);

      const isNativeErrorOnly = res && res.global_saved === true && res.error_stage === "native_web_apply";
      if (res && res.ok === false && !isNativeErrorOnly) {
        throw new Error(res.error || TEXTS.saveError);
      }

      common.getCurrentState().settings.pet_choice = requestedPet;
      common.getCurrentState().settings.pet_enabled = requestedPet !== "none";
      const closeSavedWindow = isSameWindow();
      if (closeSavedWindow) pet.setPreviewPet(null);
      pet.updatePet(common.getCurrentState());
      confirmedTextScale = requestedTextScale;
      common.setConfirmedAppearance(requestedAppearance);
      if (closeSavedWindow || !settingsUI.isSettingsOpen()) {
        previewAppearance = null;
        common.applyAppearance(common.getConfirmedAppearance());
        applyTextScale(confirmedTextScale);
        previewTextScale = null;
      }
      if (closeSavedWindow) modalSettings.style.display = "none";
      if (isNativeErrorOnly) {
        common.showInputError(TEXTS.nativeWebApplyError + (res.error || ""));
      }
      if (res && res.screen_reload === true) return;
      const freshState = await common.invokeBridge("get_state");
      if (freshState && freshState.settings) {
        common.setCurrentState(freshState);
        common.renderUI(freshState);
        web.updateWebWorkspaceUrlsAndIcons(freshState.settings.web_urls);
      }
    } catch (err) {
      if (isSameWindow()) showSettingsError(TEXTS.saveFailed + (err.message || String(err)));
    } finally {
      isSavingSettings = false;
      saveButton.disabled = false;
    }
  }
  function readAppearanceControls() {
    return {
      ui_theme: document.getElementById("input-ui-theme").value,
      glass_opacity: Number(document.getElementById("input-glass-opacity").value),
      glass_blur: Number(document.getElementById("input-glass-blur").value),
      glass_enabled: isSwitchOn("input-glass-enabled", true)
    };
  }

  function updateAppearancePreview() {
    if (previewAppearance === null) return;
    previewAppearance = readAppearanceControls();
    syncGlassSlidersDisabled(previewAppearance.glass_enabled);
    const opacity = document.getElementById("input-glass-opacity");
    const percent = Math.round(previewAppearance.glass_opacity * 100) + "%";
    opacity.setAttribute("aria-valuenow", opacity.value);
    opacity.setAttribute("aria-valuetext", percent);
    document.getElementById("glass-opacity-value").textContent = percent;
    const blur = document.getElementById("input-glass-blur");
    const pixels = previewAppearance.glass_blur + "px";
    blur.setAttribute("aria-valuenow", blur.value);
    blur.setAttribute("aria-valuetext", pixels);
    document.getElementById("glass-blur-value").textContent = pixels;
    common.applyAppearance(previewAppearance);
  }

  ["input-ui-theme", "input-glass-opacity", "input-glass-blur"].forEach(function (id) {
    const input = document.getElementById(id);
    input.addEventListener(id === "input-glass-opacity" || id === "input-glass-blur" ? "input" : "change", updateAppearancePreview);
  });
  bindSwitchButton(document.getElementById("input-glass-enabled"), updateAppearancePreview);
  bindSwitchButton(document.getElementById("input-retain-plan-files"));
  bindSwitchButton(document.getElementById("input-attention-flash"));
  bindSwitchButton(document.getElementById("input-desk-delegation-guide"));
  bindSwitchButton(document.getElementById("input-desk-memory"));
  bindSwitchButton(document.getElementById("input-claude-api-fallback"));
  bindSwitchButton(document.getElementById("input-antigravity-allowed"));
  document.getElementById("btn-claude-api-help").addEventListener("click", function () {
    common.showAppHelp(this, TEXTS.claudeApiHelp);
  });

  document.getElementById("input-pet-choice").addEventListener("change", function () {
    pet.setPreviewPet(this.value);
    pet.updatePet(common.getCurrentState());
  });

  function updateRuntimeRetentionHint() {
    const input = document.getElementById("input-runtime-retention-days");
    const hint = document.getElementById("runtime-retention-days-hint");
    if (!input || !hint) return;
    const raw = String(input.value).trim();
    const isZero = raw !== "" && Number(raw) === 0;
    hint.textContent = isZero ? TEXTS.noRetention : "";
    hint.style.display = isZero ? "" : "none";
    const attachmentHint = document.getElementById("attachment-retention-days-hint");
    if (attachmentHint) attachmentHint.style.display = isZero ? "" : "none";
  }

  const runtimeRetentionInput = document.getElementById("input-runtime-retention-days");
  if (runtimeRetentionInput) {
    runtimeRetentionInput.addEventListener("input", updateRuntimeRetentionHint);
    runtimeRetentionInput.addEventListener("change", updateRuntimeRetentionHint);
  }

  settingsUI.setupSettingsHandlers = function () {
    document.getElementById("btn-open-settings").addEventListener("click", openSettingsModal);
    document.getElementById("btn-close-settings-modal").addEventListener("click", closeSettingsModal);
    document.getElementById("btn-cancel-settings").addEventListener("click", closeSettingsModal);
    document.getElementById("btn-save-settings").addEventListener("click", handleSaveSettings);
    inputTextScale.addEventListener("change", function () {
      previewTextScale = Number(inputTextScale.value);
      applyTextScale(previewTextScale);
    });
    document.addEventListener("keydown", handleTextScaleKey);
  };
  settingsUI.isSettingsOpen = function () {
    return modalSettings && (modalSettings.style.display === "flex" || modalSettings.style.display === "block");
  };
  settingsUI.syncTextScale = function (settings) {
    confirmedTextScale = TEXT_SCALES.includes(settings.text_scale) ? settings.text_scale : 1;
    if (previewTextScale === null && textScalePending === 0) applyTextScale(confirmedTextScale);
  };
  settingsUI.getPreviewAppearance = function () { return previewAppearance; };
  settingsUI.setPreviewAppearance = function (appearance) { previewAppearance = appearance; };
  settingsUI.syncWebSettings = function (settings) {
    if (settings.web_urls && !isSavingSettings) web.updateWebWorkspaceUrlsAndIcons(settings.web_urls);
  };
  settingsUI.closeSettingsModal = closeSettingsModal;
  settingsUI._showSettingsError = showSettingsError;
})();
