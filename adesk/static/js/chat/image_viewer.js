(function () {
  "use strict";

  const { texts, chat } = window.ADesk;
  const TEXTS = texts.imageViewer;
  let closeViewer = null;

  function openImageViewer(item) {
    if (closeViewer) closeViewer();
    const previousFocus = item.returnFocus || document.activeElement;
    const overlay = document.createElement("div");
    overlay.className = "image-viewer";
    overlay.setAttribute("role", "dialog");
    overlay.setAttribute("aria-modal", "true");
    overlay.setAttribute("aria-label", TEXTS.label(item.name));
    const panel = document.createElement("div");
    panel.className = "image-viewer-panel";
    const close = document.createElement("button");
    close.type = "button";
    close.className = "btn image-viewer-close";
    close.textContent = TEXTS.close;
    const title = document.createElement("div");
    title.className = "image-viewer-title";
    title.textContent = item.name;
    const image = document.createElement("img");
    image.className = "image-viewer-image";
    image.src = item.src;
    image.alt = item.name;
    const status = document.createElement("div");
    status.className = "image-viewer-status";
    status.textContent = item.expired ? TEXTS.expired : "";
    panel.appendChild(close);
    panel.appendChild(title);
    panel.appendChild(image);
    panel.appendChild(status);
    overlay.appendChild(panel);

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
