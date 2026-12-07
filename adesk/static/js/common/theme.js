(function () {
  "use strict";
  const { common } = window.ADesk;
  const DAY_START = "07:00";
  const DAY_END = "19:00";
  const TIME_PATTERN = /^(?:[01][0-9]|2[0-3]):[0-5][0-9]$/;
  const isTime = value => typeof value === "string" && TIME_PATTERN.test(value);

  function appearanceSettings(settings) {
    const value = settings || {};
    let start = isTime(value.ui_theme_day_start) ? value.ui_theme_day_start : DAY_START;
    let end = isTime(value.ui_theme_day_end) ? value.ui_theme_day_end : DAY_END;
    if (start === end) {
      start = DAY_START;
      end = DAY_END;
    }
    return {
      ui_theme: ["system", "light", "dark", "auto"].includes(value.ui_theme) ? value.ui_theme : "system",
      ui_theme_day_start: start,
      ui_theme_day_end: end
    };
  }

  function resolvedTheme(appearance) {
    const { ui_theme: theme, ui_theme_day_start: start, ui_theme_day_end: end } = appearance;
    if (theme !== "auto") return theme;
    const now = new Date();
    const time = String(now.getHours()).padStart(2, "0") + ":" + String(now.getMinutes()).padStart(2, "0");
    const isDay = start < end ? start <= time && time < end : start <= time || time < end;
    return isDay ? "light" : "dark";
  }

  const root = document.documentElement;
  let appliedTheme = null;
  function applyTheme(theme) {
    if (theme === appliedTheme) return;
    if (theme === "system") root.removeAttribute("data-theme");
    else root.setAttribute("data-theme", theme);
    appliedTheme = theme;
    onAppearanceApplied();
  }

  let themeTransition = null;
  function refreshAutoTheme() {
    if (appliedAppearance.ui_theme !== "auto") return;
    const theme = resolvedTheme(appliedAppearance);
    if (theme === appliedTheme || themeTransition) return;
    if (document.hidden || typeof document.startViewTransition !== "function"
        || window.matchMedia?.("(prefers-reduced-motion: reduce)")?.matches) {
      applyTheme(theme);
      return;
    }
    const transition = document.startViewTransition(() => {
      if (themeTransition === transition) applyTheme(resolvedTheme(appliedAppearance));
    });
    themeTransition = transition;
    transition.ready.catch(() => {});
    const finish = () => {
      if (themeTransition === transition) themeTransition = null;
    };
    transition.finished.then(finish, finish);
  }

  let appliedAppearance = null;
  let autoThemeTimer = null;
  function applyAppearance(settings) {
    const value = appearanceSettings(settings);
    if (appliedAppearance && Object.keys(value).every(key => value[key] === appliedAppearance[key])) return;
    appliedAppearance = value;
    if (themeTransition) {
      themeTransition.skipTransition();
      themeTransition = null;
    }
    applyTheme(resolvedTheme(value));
    if (value.ui_theme === "auto" && autoThemeTimer === null) {
      autoThemeTimer = window.setInterval(refreshAutoTheme, 60_000);
    } else if (value.ui_theme !== "auto" && autoThemeTimer !== null) {
      window.clearInterval(autoThemeTimer);
      autoThemeTimer = null;
    }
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
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) refreshAutoTheme();
  });
})();
