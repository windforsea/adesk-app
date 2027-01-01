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

  const left = document.getElementById("btn-toggle-left");
  const panel = document.getElementById("panel-left");
  if (common.isRemotePhone() && left && panel && typeof MutationObserver === "function") {
    const syncLeft = () => left.setAttribute("aria-expanded", String(!panel.classList.contains("collapsed")));
    new MutationObserver(syncLeft).observe(panel, { attributes: true, attributeFilter: ["class"] });
    syncLeft();
  }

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

  function closeDialog() {
    const open = Array.from(document.querySelectorAll("dialog")).filter(node => node.open);
    const dialog = open.find(node => node.id === "confirm-dialog") || open[open.length - 1];
    if (dialog) {
      if (dialog.dispatchEvent(new window.Event("cancel", { cancelable: true }))) dialog.close();
      return true;
    }
    if (document.getElementById("state-recovery-dialog")) return click("state-recovery-cancel");
    if (document.getElementById("older-state-dialog")) return true;
    const settingsModal = document.getElementById("modal-settings");
    if (settingsModal && (settingsModal.style.display === "flex" || settingsModal.style.display === "block")) {
      return click("btn-close-settings-modal");
    }
    const discussion = document.getElementById("modal-discussion");
    if (discussion && (discussion.style.display === "flex" || discussion.style.display === "block")) {
      document.getElementById("btn-close-discussion-modal")?.click();
      return true;
    }
    return false;
  }

  function closeMenus() {
    const open = Array.from(document.querySelectorAll(".room-menu-dropdown"))
      .filter(node => node.style.display !== "none");
    open.forEach(node => { node.style.display = "none"; });
    const sendMenu = document.getElementById("send-menu");
    if (sendMenu && !sendMenu.hidden) {
      const event = typeof window.KeyboardEvent === "function"
        ? new window.KeyboardEvent("keydown", { key: "Escape", bubbles: true })
        : Object.assign(new window.Event("keydown", { bubbles: true }), { key: "Escape" });
      document.dispatchEvent(event);
      return true;
    }
    return open.length > 0;
  }

  function closeWindow() {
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
    if (!window.dispatchEvent(new window.Event("adesk-reorder-back", { cancelable: true }))) return true;
    if (closeDialog() || closeMenus()) return true;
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
