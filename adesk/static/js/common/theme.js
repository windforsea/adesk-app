(function () {
  "use strict";
  const { common } = window.ADesk;

  function appearanceSettings(settings) {
    const value = settings || {};
    return {
      ui_theme: ["system", "light", "dark"].includes(value.ui_theme) ? value.ui_theme : "system",
      glass_opacity: typeof value.glass_opacity === "number" && Number.isFinite(value.glass_opacity)
        && value.glass_opacity >= 0.2 && value.glass_opacity <= 0.9 ? value.glass_opacity : 0.35,
      glass_blur: typeof value.glass_blur === "number" && Number.isFinite(value.glass_blur)
        && value.glass_blur >= 0 && value.glass_blur <= 20 ? value.glass_blur : 5,
      glass_enabled: typeof value.glass_enabled === "boolean" ? value.glass_enabled : true
    };
  }

  let appliedAppearance = null;
  function applyAppearance(settings) {
    const value = appearanceSettings(settings);
    if (appliedAppearance && Object.keys(value).every(key => value[key] === appliedAppearance[key])) return;
    const root = document.documentElement;
    if (value.ui_theme === "system") root.removeAttribute("data-theme");
    else root.setAttribute("data-theme", value.ui_theme);
    root.setAttribute("data-glass", value.glass_enabled ? "on" : "off");
    root.style.setProperty("--glass-opacity", String(value.glass_opacity));
    root.style.setProperty("--glass-blur", value.glass_blur + "px");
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
