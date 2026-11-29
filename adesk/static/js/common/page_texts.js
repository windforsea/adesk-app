(function () {
  "use strict";

  const { texts } = window.ADesk;

  const PAGE_TEXT_ATTRIBUTES = {
    "data-text-label": "aria-label",
    "data-text-placeholder": "placeholder",
    "data-text-tooltip": "data-tooltip"
  };

  function pageText(key) {
    const value = String(key || "").split(".").reduce(function (node, part) {
      return node && typeof node === "object" ? node[part] : undefined;
    }, texts);
    return typeof value === "string" ? value : null;
  }

  function applyPageTexts(root) {
    root.querySelectorAll("[data-text]").forEach(function (el) {
      const value = pageText(el.getAttribute("data-text"));
      if (value !== null) el.textContent = value;
    });
    Object.keys(PAGE_TEXT_ATTRIBUTES).forEach(function (source) {
      root.querySelectorAll("[" + source + "]").forEach(function (el) {
        const value = pageText(el.getAttribute(source));
        if (value !== null) el.setAttribute(PAGE_TEXT_ATTRIBUTES[source], value);
      });
    });
  }

  applyPageTexts(document);
})();
