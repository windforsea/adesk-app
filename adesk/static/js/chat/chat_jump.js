(function () {
  "use strict";

  const { common, texts, chat } = window.ADesk;
  const SHOW_DISTANCE = 200, FOLLOW_DISTANCE = 80, READ_HOLD_MS = 600;
  const TEXTS = texts.chatJump;
  const LABEL = TEXTS.label, LABEL_NEW = TEXTS.labelNew;
  const feed = document.getElementById("chat-messages");
  const button = document.getElementById("btn-chat-jump");
  if (!feed || !button) return;
  const dot = document.createElement("span");
  dot.className = "chat-jump-dot";
  dot.setAttribute("aria-hidden", "true");
  dot.hidden = true;
  button.appendChild(dot);
  button.hidden = true;
  const watchesSize = typeof window.ResizeObserver === "function";
  let visible = false, unseen = false, queued = false, pinned = true;
  let lastWidth = feed.clientWidth || 0, lastHeight = feed.clientHeight || 0;
  let lastTop = feed.scrollTop || 0, heldUntil = 0;

  function applyLabel(label) {
    button.setAttribute("aria-label", label);
    const keys = (common.isRemotePhone && common.isRemotePhone()) ? null
      : (common.shortcuts && common.shortcuts.keyLabels ? common.shortcuts.keyLabels() : null);
    button.setAttribute("data-tooltip", TEXTS.tooltip(label, keys));
  }

  function setUnseen(value) {
    if (unseen === value) return;
    unseen = value;
    dot.hidden = !value;
    applyLabel(value ? LABEL_NEW : LABEL);
  }

  applyLabel(LABEL);

  function update() {
    const distance = common.distanceToEnd(feed);
    if (!watchesSize || ((feed.clientWidth || 0) === lastWidth && (feed.clientHeight || 0) === lastHeight)) {
      if (distance < FOLLOW_DISTANCE) pinned = true;
      else if (feed.scrollTop < lastTop) pinned = false;
    }
    lastTop = feed.scrollTop;
    const show = distance >= SHOW_DISTANCE;
    if (show !== visible) {
      visible = show;
      button.hidden = !show;
    }
    if (distance < FOLLOW_DISTANCE) setUnseen(false);
    return pinned;
  }

  function follow() {
    if (pinned && !feed.querySelector(".chat-guide")) feed.scrollTop = feed.scrollHeight;
  }

  function followCards() {
    if (Date.now() < heldUntil) {
      if (common.distanceToEnd(feed) >= FOLLOW_DISTANCE) pinned = false;
    } else follow();
    update();
  }

  function notifyAdded() {
    setUnseen(true);
    if (queued || !window.requestAnimationFrame) return;
    queued = true;
    window.requestAnimationFrame(function () { queued = false; update(); });
  }

  if (watchesSize) {
    new window.ResizeObserver(function () {
      const nextWidth = feed.clientWidth || 0;
      const widthChanged = nextWidth !== lastWidth;
      lastWidth = nextWidth;
      lastHeight = feed.clientHeight || 0;
      follow();
      update();
      if (widthChanged && chat.updateComposerPlaceholder) chat.updateComposerPlaceholder();
    }).observe(feed);
    if (typeof window.MutationObserver === "function") {
      const cards = new window.ResizeObserver(followCards);
      Array.from(feed.children).forEach(card => cards.observe(card));
      new window.MutationObserver(function (records) {
        records.forEach(function (record) {
          record.removedNodes.forEach(node => { if (node.nodeType === 1) cards.unobserve(node); });
          record.addedNodes.forEach(node => { if (node.nodeType === 1 && node.parentElement === feed) cards.observe(node); });
        });
      }).observe(feed, { childList: true });
      feed.addEventListener("click", function () { heldUntil = Date.now() + READ_HOLD_MS; }, true);
    }
  }

  function jumpToBottom() {
    feed.scrollTop = feed.scrollHeight;
    return update();
  }

  feed.addEventListener("scroll", update, { passive: true });
  button.addEventListener("click", jumpToBottom);

  chat.chatJump = { update: update, jumpToBottom: jumpToBottom, notifyAdded: notifyAdded, reset: function () { setUnseen(false); } };
})();
