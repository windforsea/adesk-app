(function () {
  "use strict";

  const { common, texts, chat } = window.ADesk;
  const TEXTS = texts.imageViewer;
  let closeViewer = null;

  function openImageViewer(item) {
    if (closeViewer) closeViewer();
    const previousFocus = item.returnFocus || document.activeElement;
    const overlay = common.createNode(null, "div", null, "image-viewer");
    overlay.setAttribute("role", "dialog");
    overlay.setAttribute("aria-modal", "true");
    overlay.setAttribute("aria-label", TEXTS.label(item.name));
    const panel = common.createNode(overlay, "div", null, "image-viewer-panel");
    const close = common.createNode(panel, "button", TEXTS.close, "btn image-viewer-close");
    close.type = "button";
    common.createNode(panel, "div", item.name, "image-viewer-title");
    const image = common.createNode(panel, "img", null, "image-viewer-image");
    image.src = item.src;
    image.alt = item.name;
    common.createNode(panel, "div", item.expired ? TEXTS.expired : "", "image-viewer-status");

    function onKey(event) {
      if (event.key === "Escape") {
        event.preventDefault();
        event.stopPropagation();
        dismiss();
      } else if (event.key === "Tab") {
        event.preventDefault();
        close.focus();
      }
    }

    function dismiss() {
      document.removeEventListener("keydown", onKey, true);
      overlay.remove();
      closeViewer = null;
      if (previousFocus && document.body.contains(previousFocus)) previousFocus.focus();
    }

    close.addEventListener("click", dismiss);
    overlay.addEventListener("click", function (event) {
      if (event.target === overlay) dismiss();
    });
    document.addEventListener("keydown", onKey, true);
    document.body.appendChild(overlay);
    closeViewer = dismiss;
    close.focus();
  }

  chat.openImageViewer = openImageViewer;
})();
