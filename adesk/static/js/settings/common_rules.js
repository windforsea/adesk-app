(function () {
  "use strict";

  const { common, texts, settings: settingsUI } = window.ADesk;

  const TEXTS = texts.settingsPage;
  const row = document.getElementById("settings-common-rules");
  const button = document.getElementById("btn-open-common-rules");
  const warning = document.getElementById("common-rules-warning");
  let openVersion = 0;

  settingsUI._openCommonRules = async function () {
    const version = ++openVersion;
    button.hidden = typeof window.pywebview?.api?.open_common_rules !== "function";
    row.hidden = typeof window.pywebview?.api?.get_common_rules !== "function";
    if (row.hidden) return;
    try {
      const result = await common.invokeBridge("get_common_rules");
      if (version !== openVersion) return;
      warning.hidden = !result.truncated;
      warning.textContent = result.truncated
        ? TEXTS.commonRulesTruncated.replaceAll("{limit}", result.limit.toLocaleString("en-US")) : "";
    } catch (err) {
      if (version === openVersion) settingsUI._showSettingsError(TEXTS.commonRulesLoadFailed + (err.message || String(err)));
    }
  };

  window.addEventListener("focus", () => {
    if (settingsUI.isSettingsOpen()) settingsUI._openCommonRules();
  });

  button.addEventListener("click", async () => {
    try {
      await common.invokeBridge("open_common_rules");
    } catch (err) {
      settingsUI._showSettingsError(TEXTS.commonRulesOpenFailed + (err.message || String(err)));
    }
  });
})();
