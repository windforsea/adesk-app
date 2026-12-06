(function () {
  "use strict";
  const { common, texts } = window.ADesk;
  const english = { ...texts };

  function isRecord(value) {
    return value !== null && typeof value === "object" && !Array.isArray(value);
  }

  function withFallback(fallback, translation) {
    const merged = { ...fallback, ...translation };
    for (const [key, value] of Object.entries(translation)) {
      if (isRecord(value) && isRecord(fallback[key]) && value !== fallback[key]) {
        merged[key] = withFallback(fallback[key], value);
      }
    }
    return merged;
  }

  common.completeTextFallback = function () {
    delete common.completeTextFallback;
    return withFallback(english, texts);
  };
})();
