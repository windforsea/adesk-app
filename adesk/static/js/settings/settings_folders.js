(function () {
  "use strict";

  const { common, settings: settingsUI } = window.ADesk;
  const folders = [
    ["start", "computer_start_folder", ""],
    ["memory", "desk_memory_dir", "records/memory/"],
    ["skills", "desk_skills_dir", "records/skills/"]
  ];
  let values;

  function render(name, key, fallback) {
    const path = document.getElementById("folder-" + name);
    path.textContent = values[key] || fallback;
    path.title = path.textContent;
    if (fallback) document.getElementById("btn-default-" + name).hidden = !values[key];
  }

  for (const [name, key, fallback] of folders) {
    function setPath(path) {
      values[key] = path.trim();
      render(name, key, fallback);
    }
    if (fallback) document.getElementById("btn-default-" + name).addEventListener("click", () => setPath(""));
    document.getElementById("btn-choose-" + name).addEventListener("click", async () => {
      const opened = values;
      try {
        const result = await common.invokeBridge("select_folder");
        if (opened === values && result && !result.cancelled && result.ok !== false &&
            typeof result.path === "string") setPath(result.path);
      } catch (err) {
        if (opened === values) settingsUI._showSettingsError(err.message || String(err));
      }
    });
  }

  settingsUI._fillFolders = function (settings) {
    values = {};
    for (const [name, key, fallback] of folders) {
      values[key] = (settings[key] || "").trim();
      render(name, key, fallback);
    }
  };

  settingsUI._folderChanges = function (settings) {
    const changes = { ...values };
    if (changes.computer_start_folder === (settings.computer_start_folder || "")) delete changes.computer_start_folder;
    return changes;
  };
})();
