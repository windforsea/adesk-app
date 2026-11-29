(function () {
  "use strict";

  const { common, web } = window.ADesk;

  function setupWebDragHandlers() {
    const drag = common.createDragGesture();
    let dragStartY = 0;
    let dragStartHeightPercent = 65;
    let dragStartActiveServices = new Set();
    let activeDragService = null;
    let rafPending = false;
    let dragCloseLinePercent = 0;
    let gestureGeneration = 0;

    function getEventClientY(e) {
      if (e.clientY !== undefined) return e.clientY;
      if (e.touches && e.touches[0] && e.touches[0].clientY !== undefined) return e.touches[0].clientY;
      return 0;
    }

    function resolveServiceFromEvent(e, defaultService) {
      if (e.target && e.target.closest) {
        const trigger = e.target.closest(".web-trigger-btn");
        if (trigger) {
          const s = (trigger.dataset && trigger.dataset.service) || (typeof trigger.getAttribute === "function" && trigger.getAttribute("data-service"));
          if (s) return s;
        }
      }
      if (defaultService) return defaultService;
      return null;
    }

    function onPointerDown(e, service) {
      if (web._isAnimatingOpen()) return;
      if (drag.current()) {
        return;
      }
      web.cancelOpenAnimation();
      gestureGeneration += 1;
      const targetEl = e.target && e.target.closest ? (e.target.closest(".web-trigger-btn") || e.target) : e.target;
      drag.start(e, targetEl);
      dragStartY = getEventClientY(e);
      dragStartActiveServices = new Set(web.getActiveWebServices());
      dragStartHeightPercent = !web.hasActiveWebServices() ? 0 : web.getWebHeightPercent();
      dragCloseLinePercent = web._closeLinePercent(dragStartHeightPercent);
      activeDragService = resolveServiceFromEvent(e, service);
    }

    function onPointerMove(e) {
      if (!drag.matches(e)) return;

      const clientY = getEventClientY(e);
      const deltaY = clientY - dragStartY;

      if (!drag.current().dragging) {
        if (drag.passThreshold(deltaY)) {
          document.body.classList.add("web-pulling");
          web.setNativeFixedHeightPx(window.innerHeight);
          if (!web.hasActiveWebServices()) {
            web.getActiveWebServices().add(activeDragService);
            web.setWebHeightPercent(0);
            web.updateWebWorkspaceLayout();
          }
        }
      }

      if (drag.current().dragging) {
        const containerHeight = (typeof window !== "undefined" && window.innerHeight) ? window.innerHeight : 800;
        const deltaPercent = (deltaY / containerHeight) * 100;
        let targetPercent = dragStartHeightPercent + deltaPercent;
        if (dragStartHeightPercent >= dragCloseLinePercent && targetPercent < dragCloseLinePercent) {
          targetPercent = common.rubberBand(targetPercent, dragCloseLinePercent);
        }
        web.setWebHeightPercent(web.clampHeightPercent(targetPercent));
        const pullOffset = document.body.classList.contains("web-pulling") ? common.titlebarHeightPx() : 0;
        web._setPullHeight(web.getWebHeightPercent() * containerHeight / 100 + pullOffset);

        const currentGen = gestureGeneration;
        if (!rafPending) {
          rafPending = true;
          common.raf(function () {
            rafPending = false;
            if (currentGen !== gestureGeneration) return;
            const gesture = drag.current();
            if (gesture && gesture.dragging) {
              web.updateWebWorkspaceLayout(true);
            }
          });
        }
      }
    }

    function onPointerUp(e) {
      if (!drag.matches(e)) return;

      const wasDragging = drag.end(e).dragging;
      activeDragService = null;

      if (wasDragging) {
        if (web.getWebHeightPercent() <= 0 || web.getWebHeightPercent() < dragCloseLinePercent) {
          web._startBounceClose();
        } else {
          web.setRememberedClickCloseHeightPercent(web.getWebHeightPercent());
          web.setNativeFixedHeightPx(null);
          document.body.classList.remove("web-pulling");
          web.updateWebWorkspaceLayout();
        }
      }
    }

    function onPointerCancel(e) {
      if (!drag.matches(e)) return;

      gestureGeneration += 1;
      drag.cancel();
      activeDragService = null;

      web.setNativeFixedHeightPx(null);
      document.body.classList.remove("web-pulling");
      web.getActiveWebServices().clear();
      dragStartActiveServices.forEach(function (s) { web.getActiveWebServices().add(s); });
      web.setWebHeightPercent(dragStartHeightPercent);
      web.updateWebWorkspaceLayout();
    }

    function serviceFromTrigger(el) {
      if (!el || !el.closest) return null;
      const t = el.closest(".web-trigger-btn");
      if (!t) return null;
      return (t.dataset && t.dataset.service) || (typeof t.getAttribute === "function" && t.getAttribute("data-service")) || null;
    }

    const hasPointerEvents = typeof window !== "undefined" && "PointerEvent" in window;

    if (hasPointerEvents) {
      common.bindDragWindow({ move: onPointerMove, up: onPointerUp, cancel: onPointerCancel });
    } else {
      window.addEventListener("mousemove", onPointerMove);
      window.addEventListener("touchmove", onPointerMove);
      window.addEventListener("mouseup", onPointerUp);
      window.addEventListener("touchend", onPointerUp);
      window.addEventListener("blur", function () { onPointerCancel({}); });
    }

    function bindTriggerEvents(btn, service) {
      if (!btn) return;
      if (hasPointerEvents) {
        btn.addEventListener("pointerdown", function (e) {
          onPointerDown(e, service);
        });
        btn.addEventListener("lostpointercapture", onPointerCancel);
      } else {
        btn.addEventListener("mousedown", function (e) {
          onPointerDown(e, service);
        });
        btn.addEventListener("touchstart", function (e) {
          onPointerDown(e, service);
        });
      }

      btn.addEventListener("click", function (e) {
        if (drag.consumeClick(e)) {
          if (typeof e.preventDefault === "function") e.preventDefault();
          if (typeof e.stopPropagation === "function") e.stopPropagation();
          return;
        }
        const resolved = serviceFromTrigger(e.target) || service;
        web.toggleWebService(resolved);
      });
    }

    bindTriggerEvents(document.getElementById("btn-trigger-chatgpt"), "chatgpt");
    bindTriggerEvents(document.getElementById("btn-trigger-gemini"), "gemini");

  }

  web.setupWebDragHandlers = setupWebDragHandlers;
})();
