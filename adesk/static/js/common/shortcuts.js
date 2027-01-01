(function () {
  "use strict";

  const { common } = window.ADesk;

  function isMacPlatform(nav) {
    const target = nav || (typeof window !== "undefined" && window.navigator)
      || (typeof navigator !== "undefined" ? navigator : null);
    if (!target) return false;
    const platform = (target.userAgentData && target.userAgentData.platform)
      || target.platform || target.userAgent || "";
    return /mac/i.test(String(platform));
  }

  function hasExactBaseModifier(event, isMac) {
    if (!event) return false;
    if (isMac) return Boolean(event.ctrlKey && event.altKey && !event.metaKey);
    const altGraph = typeof event.getModifierState === "function" && event.getModifierState("AltGraph");
    return Boolean(event.altKey && !event.ctrlKey && !event.metaKey && !altGraph);
  }

  function isFindShortcut(event, isMac) {
    if (event.code !== "KeyF" || event.shiftKey || event.altKey) return false;
    if (isMac) return Boolean(event.metaKey && !event.ctrlKey);
    return Boolean(event.ctrlKey && !event.metaKey);
  }

  function matchAction(event, nav) {
    if (!event || !event.code) return null;
    const isMac = isMacPlatform(nav);
    if (isFindShortcut(event, isMac)) return "findMessages";
    if (!hasExactBaseModifier(event, isMac)) return null;
    const code = event.code;
    if (event.shiftKey) {
      if (code === "ArrowUp") return "effortUp";
      if (code === "ArrowDown") return "effortDown";
      return null;
    }
    if (code === "ArrowUp") return "roomPrev";
    if (code === "ArrowDown") return "roomNext";
    if (code === "ArrowLeft") return "cardPrev";
    if (code === "ArrowRight") return "cardNext";
    if (code === "End") return "jumpBottom";
    return null;
  }

  function isRoomModifierKey(event, nav) {
    if (!event) return false;
    const code = event.code || "";
    if (code === "AltLeft" || code === "AltRight") return true;
    if (!code && event.key === "Alt") return true;
    if (!isMacPlatform(nav)) return false;
    if (code === "ControlLeft" || code === "ControlRight") return true;
    return !code && event.key === "Control";
  }

  function keyLabels(nav) {
    const mac = isMacPlatform(nav);
    const mod = mac ? "Ctrl+Option" : "Alt";
    return {
      roomMove: mod + "+↑↓",
      cardSelect: mod + "+←→",
      effort: mod + "+Shift+↑↓",
      jumpBottom: mod + "+End",
      find: mac ? "Cmd+F" : "Ctrl+F"
    };
  }

  common.shortcuts = {
    isMacPlatform,
    keyLabels,
    matchAction,
    isRoomModifierKey
  };
})();
