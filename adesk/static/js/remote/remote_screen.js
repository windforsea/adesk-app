(function () {
  "use strict";

  const { common, texts, remote } = window.ADesk;
  if (!common.isRemoteScreen()) return;

  const notice = document.getElementById("remote-notice");

  const KEYBOARD_PX = 120;
  const PANEL_SAFE = ["#panel-left", "#blackboard-wrap", "#btn-toggle-left", "#btn-toggle-right",
    "#plan-workspace-container", "dialog", ".modal-backdrop", ".plan-detail-overlay", ".image-viewer",
    "#remote-viewer"];
  const barButtons = ["btn-git-push", "btn-toggle-right"].map(function (id) {
    const node = document.getElementById(id);
    return node?.parentElement && { node: node, parent: node.parentElement, next: node.nextElementSibling };
  }).filter(Boolean);
  let inBar = false;
  let viewportWidth = 0;
  let fullHeight = 0;

  function arrangeTitlebar(narrow) {
    const bar = document.querySelector(".window-titlebar-right");
    if (!bar || narrow === inBar) return;
    inBar = narrow;
    barButtons.forEach(function (item) {
      if (narrow) bar.appendChild(item.node);
      else item.parent.insertBefore(item.node, item.next);
    });
  }

  function syncViewport() {
    const height = Math.round(window.visualViewport?.height || window.innerHeight || 0);
    if (window.innerWidth !== viewportWidth) {
      viewportWidth = window.innerWidth;
      fullHeight = height;
    }
    fullHeight = Math.max(fullHeight, height);
    const narrow = Boolean(common.isNarrowRemote?.());
    arrangeTitlebar(narrow);
    const style = document.documentElement.style;
    const value = narrow && height ? height + "px" : "";
    if (style.getPropertyValue("--remote-height") !== value) {
      if (value) style.setProperty("--remote-height", value);
      else style.removeProperty("--remote-height");
    }
    const focused = document.activeElement?.id === "chat-textarea";
    document.body.classList.toggle("remote-typing", narrow && focused && fullHeight - height > KEYBOARD_PX);
  }

  function closeOutsidePanels(event) {
    if (!common.isNarrowRemote?.()) return;
    const open = ["left", "right"].filter(side => !common.isPanelCollapsed(side));
    const target = event.target;
    if (!open.length || !target?.closest) return;
    if (PANEL_SAFE.some(selector => target.closest(selector))) return;
    open.forEach(side => common.setPanelCollapsed(side, true));
    if (target.closest("#window-titlebar")) return;
    event.preventDefault();
    event.stopPropagation();
  }

  function click(id) {
    document.getElementById(id)?.click();
    return true;
  }

  function closeWindow() {
    const dialog = Array.from(document.querySelectorAll("dialog")).find(node => node.open);
    if (dialog) {
      dialog.close();
      return true;
    }
    const button = document.querySelector(".plan-detail-overlay .retry-dialog-close")
      || document.querySelector(".image-viewer .image-viewer-close");
    if (button) {
      button.click();
      return true;
    }
    if (document.getElementById("usage-statusbar")?.classList.contains("open")) {
      document.dispatchEvent(new window.KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
      return true;
    }
    return false;
  }

  remote.handleBack = function () {
    if (document.body.classList.contains("view-open")) return click("btn-remote-viewer-close");
    if (common.isNarrowRemote()) {
      if (document.body.classList.contains("plan-open")) return click("btn-close-plan-workspace");
      if (!common.isPanelCollapsed("right")) return click("btn-toggle-right");
      if (!common.isPanelCollapsed("left")) return click("btn-toggle-left");
    }
    return closeWindow();
  };

  document.addEventListener("DOMContentLoaded", syncViewport);
  window.addEventListener("resize", syncViewport);
  window.visualViewport?.addEventListener("resize", syncViewport);
  document.addEventListener("focusin", syncViewport);
  document.addEventListener("focusout", function () { window.setTimeout(syncViewport, 0); });
  document.addEventListener("click", closeOutsidePanels, true);
  document.addEventListener("mousedown", function (event) {
    if (document.activeElement?.id === "chat-textarea" && event.target?.closest?.("#btn-send-message")) {
      event.preventDefault();
    }
  });

  remote.showConnection = function (status) {
    if (!notice) return;
    notice.hidden = status === "connected";
    notice.textContent = status === "connected" ? "" : texts.remote[status];
  };
})();
