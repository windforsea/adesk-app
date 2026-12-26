(function () {
  "use strict";

  const { settings } = window.ADesk;

  let settingsTab = "screen";
  const settingsTabs = ["screen", "work", "ai", "cli", "remote", "sound"];

  function selectSettingsTab(name, focus) {
    settingsTab = name;
    settingsTabs.forEach(function (tabName) {
      const tab = document.getElementById("settings-tab-" + tabName);
      const selected = tabName === name;
      tab.setAttribute("aria-selected", String(selected));
      tab.setAttribute("tabindex", selected ? "0" : "-1");
      const panel = document.getElementById("settings-panel-" + tabName);
      panel.hidden = !selected;
      if (selected) panel.dispatchEvent(new window.Event("settings-tab-shown"));
      if (selected && focus) tab.focus();
    });
  }

  settingsTabs.forEach(function (name, index) {
    const tab = document.getElementById("settings-tab-" + name);
    tab.addEventListener("click", function () { selectSettingsTab(name, false); });
    tab.addEventListener("keydown", function (event) {
      let next;
      if (event.key === "ArrowRight") next = settingsTabs[(index + 1) % settingsTabs.length];
      else if (event.key === "ArrowLeft") next = settingsTabs[(index - 1 + settingsTabs.length) % settingsTabs.length];
      else if (event.key === "Home") next = settingsTabs[0];
      else if (event.key === "End") next = settingsTabs[settingsTabs.length - 1];
      else return;
      event.preventDefault();
      selectSettingsTab(next, true);
    });
  });

  settings._restoreSettingsTab = (name = settingsTab) => { selectSettingsTab(name, true); };
})();
