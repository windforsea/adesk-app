(function () {
  "use strict";

  const { common, rooms } = window.ADesk;

  const PREVIEW_CLASS = "is-keyboard-preview";
  let originCard = null;
  let previewCard = null;
  let bound = false;

  function isHiddenAncestor(card, container) {
    for (let el = card; el && el !== container; el = el.parentElement) {
      if (el.hidden) return true;
      if (el.style && el.style.display === "none") return true;
    }
    return false;
  }

  function visibleRoomCards() {
    const roomList = document.getElementById("room-list");
    if (!roomList) return [];
    return Array.from(roomList.querySelectorAll(".room-item-card")).filter(function (card) {
      return !isHiddenAncestor(card, roomList);
    });
  }

  function clearPreviewClass() {
    if (previewCard) previewCard.classList.remove(PREVIEW_CLASS);
  }

  function cancel() {
    clearPreviewClass();
    originCard = null;
    previewCard = null;
  }

  function move(delta) {
    if (common.isPanelCollapsed("left")) {
      cancel();
      return false;
    }
    const cards = visibleRoomCards();
    if (!cards.length) {
      cancel();
      return false;
    }
    if (previewCard && !cards.includes(previewCard)) {
      cancel();
      return false;
    }
    if (!previewCard) {
      originCard = cards.find(function (card) { return card.classList.contains("active"); }) || null;
      previewCard = originCard;
    }
    const currentIndex = previewCard ? cards.indexOf(previewCard) : -1;
    const nextIndex = currentIndex < 0
      ? (delta > 0 ? 0 : cards.length - 1)
      : Math.max(0, Math.min(cards.length - 1, currentIndex + delta));
    const nextCard = cards[nextIndex];
    if (previewCard && previewCard !== nextCard) previewCard.classList.remove(PREVIEW_CLASS);
    previewCard = nextCard;
    previewCard.classList.add(PREVIEW_CLASS);
    if (typeof previewCard.scrollIntoView === "function") {
      previewCard.scrollIntoView({ block: "nearest" });
    }
    return true;
  }

  function commit() {
    if (!previewCard) return false;
    const target = previewCard;
    const origin = originCard;
    cancel();
    if (common.isPanelCollapsed("left")) return false;
    if (!visibleRoomCards().includes(target)) return false;
    if (target === origin) return false;
    target.click();
    return true;
  }

  function setup() {
    if (bound) return;
    bound = true;
    window.addEventListener("blur", cancel);
  }

  rooms.roomKeyboard = {
    setup,
    move,
    commit,
    cancel
  };
})();
