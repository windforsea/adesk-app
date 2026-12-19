(function () {
  "use strict";

  const { common, texts, settings: settingsUI } = window.ADesk;

  const TEXTS = texts.settings;
  const PAGE_TEXTS = texts.settingsPage;

  const unsupportedRow = document.getElementById("extension-unsupported-row");
  const enableRow = document.getElementById("extension-enable-row");
  const selectedRow = document.getElementById("extension-selected-row");
  const chromeRow = document.getElementById("extension-chrome-row");
  const chromeEmptyRow = document.getElementById("extension-chrome-empty-row");
  const folderRow = document.getElementById("extension-folder-row");
  const enableSwitch = document.getElementById("input-extension-panel-enabled");
  const selectedSummary = document.getElementById("extension-selected-summary");
  const statusError = document.getElementById("extension-status-error");
  const chromeSelect = document.getElementById("input-extension-chrome-select");
  const dirInput = document.getElementById("input-extension-panel-dir");
  const pickFolderBtn = document.getElementById("btn-extension-pick-folder");

  let supported = true;
  let chromeExtensions = [];
  let draftEnabled = false;
  let draftDir = "";
  let savedDir = "";
  let draftSelected = null;
  let pendingChrome = null;
  let loadVersion = 0;

  function hasApi(name) {
    const adapter = window.pywebview && window.pywebview.api;
    return Boolean(adapter && typeof adapter[name] === "function");
  }

  function formatExtensionLabel(info) {
    if (!info || !info.name) return PAGE_TEXTS.extensionNone;
    return info.version ? info.name + " (v" + info.version + ")" : info.name;
  }

  function formatSelectedSummary(info) {
    const label = formatExtensionLabel(info);
    const update = info && info.auto_update;
    if (!update || update.state !== "on") return label;
    return label + " · " + TEXTS.extensionAutoUpdate + " (" + update.browser + " · " + update.profile + ")";
  }

  function isUpdateHeld(info) {
    return Boolean(info && info.auto_update && info.auto_update.state === "held");
  }

  function setStatusError(msg) {
    if (!statusError) return;
    statusError.textContent = msg || "";
    statusError.hidden = !msg;
  }

  function isSelectable(ext) {
    return Boolean(ext && ext.selectable === true);
  }

  function unselectableReason(ext) {
    if (ext && ext.has_side_panel !== false && ext.has_tabs_permission === false) {
      return { tag: TEXTS.extensionNoTabsPermissionTag, message: TEXTS.extensionNoTabsPermission };
    }
    return { tag: TEXTS.extensionNoSidePanelTag, message: TEXTS.extensionNoSidePanel };
  }

  function renderChromeOptions(selectedId) {
    if (!chromeSelect) return;
    chromeSelect.replaceChildren();
    const emptyOpt = document.createElement("option");
    emptyOpt.value = "";
    emptyOpt.textContent = TEXTS.extensionSelectPlaceholder;
    chromeSelect.appendChild(emptyOpt);

    for (let i = 0; i < chromeExtensions.length; i++) {
      const ext = chromeExtensions[i];
      if (!ext || !ext.id) continue;
      const opt = document.createElement("option");
      const label = formatExtensionLabel(ext) + (ext.browser ? " · " + ext.browser : "");
      if (isSelectable(ext)) {
        opt.value = ext.id;
        opt.textContent = label;
      } else {
        opt.value = "";
        opt.disabled = true;
        opt.textContent = label + " — " + unselectableReason(ext).tag;
      }
      chromeSelect.appendChild(opt);
    }
    chromeSelect.value = selectedId || "";
  }

  function renderExtensionUI() {
    if (unsupportedRow) unsupportedRow.hidden = supported;
    if (enableRow) enableRow.hidden = !supported;
    if (selectedRow) selectedRow.hidden = !supported;
    if (folderRow) folderRow.hidden = !supported;
    if (!supported) {
      if (chromeRow) chromeRow.hidden = true;
      if (chromeEmptyRow) chromeEmptyRow.hidden = true;
      if (enableSwitch) enableSwitch.disabled = true;
      return;
    }
    if (enableSwitch) {
      enableSwitch.disabled = false;
      enableSwitch.setAttribute("aria-checked", String(draftEnabled));
    }
    if (selectedSummary) {
      selectedSummary.textContent = formatSelectedSummary(draftSelected);
    }
    if (dirInput) {
      dirInput.value = draftDir;
    }
    if (chromeRow) chromeRow.hidden = chromeExtensions.length === 0;
    if (chromeEmptyRow) chromeEmptyRow.hidden = chromeExtensions.length > 0;
  }

  function findMatchedChromeId(selectedInfo, currentDir) {
    if (!chromeExtensions.length) return "";
    const targetId = selectedInfo && selectedInfo.id ? String(selectedInfo.id).toLowerCase() : "";
    if (targetId) {
      const byId = chromeExtensions.find(function (ext) {
        return isSelectable(ext) && String(ext.id || "").toLowerCase() === targetId;
      });
      if (byId) return byId.id;
    }
    const normalizedDir = String(currentDir || "").replace(/\\/g, "/").replace(/\/+$/, "");
    const folderName = normalizedDir ? normalizedDir.split("/").pop().toLowerCase() : "";
    if (folderName) {
      const byFolder = chromeExtensions.find(function (ext) {
        return isSelectable(ext) && String(ext.id || "").toLowerCase() === folderName;
      });
      if (byFolder) return byFolder.id;
    }
    return "";
  }

  function beginExtensionEdit(settings) {
    const version = ++loadVersion;
    supported = true;
    chromeExtensions = [];
    draftEnabled = settings.extension_panel_enabled === true;
    savedDir = typeof settings.extension_panel_dir === "string" ? settings.extension_panel_dir : "";
    draftDir = savedDir;
    draftSelected = null;
    pendingChrome = null;
    setStatusError("");
    renderChromeOptions("");
    renderExtensionUI();

    if (!hasApi("list_chrome_extensions")) return;
    common.invokeBridge("list_chrome_extensions", draftDir).then(function (res) {
      if (version !== loadVersion || !res || res.ok === false) return;
      supported = res.supported !== false;
      chromeExtensions = Array.isArray(res.extensions) ? res.extensions : [];
      if (res.selected && res.selected.ok) {
        draftSelected = res.selected;
        if (res.selected.has_side_panel === false || res.selected.has_tabs_permission === false) {
          setStatusError(unselectableReason(res.selected).message);
        } else if (isUpdateHeld(res.selected)) {
          setStatusError(TEXTS.extensionUpdateHeld);
        }
      } else if (res.selected && res.selected.error && draftDir) {
        setStatusError(res.selected.error);
      }
      renderChromeOptions(isUpdateHeld(draftSelected) ? "" : findMatchedChromeId(draftSelected, draftDir));
      renderExtensionUI();
    }).catch(function () {});
  }

  function resetExtensionEdit() {
    loadVersion += 1;
    pendingChrome = null;
    setStatusError("");
  }

  async function checkExtensionFolder(path) {
    const selected = await common.invokeBridge("select_chrome_extension", { mode: "folder", path });
    if (!selected || selected.ok === false) {
      return { ok: false, error: (selected && selected.error) || TEXTS.extensionFolderInvalid };
    }
    return { ok: true, dir: selected.dir || path, selected };
  }

  async function commitExtensionEdit() {
    if (!supported) {
      return { ok: true, fields: {} };
    }
    let finalDir = dirInput ? dirInput.value.trim() : draftDir;
    if (pendingChrome) {
      if (hasApi("select_chrome_extension")) {
        const selection = pendingChrome;
        const copied = await common.invokeBridge("select_chrome_extension", {
          mode: "chrome",
          id: pendingChrome.id,
          source_dir: pendingChrome.source_dir
        });
        if (!copied || copied.ok === false) {
          return { ok: false, error: (copied && copied.error) || TEXTS.extensionCopyFailed };
        }
        finalDir = copied.dir || finalDir;
        if (pendingChrome === selection) {
          draftDir = finalDir;
          draftSelected = copied;
          pendingChrome = null;
          renderExtensionUI();
        }
      }
    } else if (draftEnabled && finalDir && finalDir !== savedDir && hasApi("select_chrome_extension")) {
      const checked = await checkExtensionFolder(finalDir);
      if (!checked.ok) return checked;
      finalDir = checked.dir;
      draftDir = finalDir;
      draftSelected = checked.selected;
    }

    if (draftEnabled && !finalDir) {
      return { ok: false, error: TEXTS.extensionDirRequired };
    }
    return {
      ok: true,
      fields: {
        extension_panel_enabled: draftEnabled,
        extension_panel_dir: finalDir
      }
    };
  }

  if (enableSwitch) {
    enableSwitch.addEventListener("click", function () {
      if (enableSwitch.disabled) return;
      draftEnabled = enableSwitch.getAttribute("aria-checked") !== "true";
      enableSwitch.setAttribute("aria-checked", String(draftEnabled));
    });
  }

  if (chromeSelect) {
    chromeSelect.addEventListener("change", function () {
      setStatusError("");
      const chosenId = chromeSelect.value;
      if (!chosenId) {
        pendingChrome = null;
        return;
      }
      const ext = chromeExtensions.find(function (item) {
        return isSelectable(item) && item.id === chosenId;
      });
      if (!ext) {
        pendingChrome = null;
        return;
      }
      pendingChrome = {
        id: ext.id,
        source_dir: ext.source_dir,
        name: ext.name,
        version: ext.version
      };
      draftSelected = {
        id: ext.id,
        name: ext.name,
        version: ext.version,
        has_side_panel: true,
        has_tabs_permission: true,
        selectable: true
      };
      draftDir = ext.source_dir || "";
      renderExtensionUI();
    });
  }

  if (dirInput) {
    dirInput.addEventListener("input", function () {
      pendingChrome = null;
      draftDir = dirInput.value.trim();
      if (chromeSelect) chromeSelect.value = "";
      setStatusError("");
      if (!draftDir) {
        draftSelected = null;
        if (selectedSummary) selectedSummary.textContent = formatExtensionLabel(null);
      }
    });
  }

  if (pickFolderBtn) {
    pickFolderBtn.addEventListener("click", async function () {
      if (!hasApi("select_folder")) return;
      setStatusError("");
      try {
        const picked = await common.invokeBridge("select_folder");
        if (!picked || !picked.ok || !picked.path) return;
        if (hasApi("select_chrome_extension")) {
          const checked = await checkExtensionFolder(picked.path);
          if (!checked.ok) {
            setStatusError(checked.error);
            return;
          }
          pendingChrome = null;
          draftDir = checked.dir;
          draftSelected = checked.selected;
          if (chromeSelect) chromeSelect.value = "";
          renderExtensionUI();
          return;
        }
        pendingChrome = null;
        draftDir = picked.path;
        draftSelected = null;
        if (chromeSelect) chromeSelect.value = "";
        renderExtensionUI();
      } catch (err) {
        setStatusError((err && err.message) || TEXTS.extensionFolderInvalid);
      }
    });
  }

  settingsUI._beginExtensionEdit = beginExtensionEdit;
  settingsUI._resetExtensionEdit = resetExtensionEdit;
  settingsUI._commitExtensionEdit = commitExtensionEdit;
})();
