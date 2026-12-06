(function () {
  "use strict";
  const { common } = window.ADesk;

  function appearanceSettings(settings) {
    const value = settings || {};
    return {
      ui_theme: ["system", "light", "dark"].includes(value.ui_theme) ? value.ui_theme : "system"
    };
  }

  let appliedAppearance = null;
  function applyAppearance(settings) {
    const value = appearanceSettings(settings);
    if (appliedAppearance && Object.keys(value).every(key => value[key] === appliedAppearance[key])) return;
    const root = document.documentElement;
    if (value.ui_theme === "system") root.removeAttribute("data-theme");
    else root.setAttribute("data-theme", value.ui_theme);
    appliedAppearance = value;
    onAppearanceApplied();
  }

  let confirmedAppearance = appearanceSettings();
  let onAppearanceApplied = function () {};

  common.configureAppearance = function (onApplied) {
    onAppearanceApplied = onApplied;
  };
  common.getConfirmedAppearance = function () { return confirmedAppearance; };
  common.setConfirmedAppearance = function (appearance) { confirmedAppearance = appearance; };

  function syncAppearance(settings, previewAppearance) {
    confirmedAppearance = appearanceSettings(settings);
    if (previewAppearance == null) applyAppearance(confirmedAppearance);
  }

  common.appearanceSettings = appearanceSettings;
  common.applyAppearance = applyAppearance;
  common.syncAppearance = syncAppearance;
  applyAppearance(confirmedAppearance);
})();
