(function () {
  "use strict";

  const { texts, chat } = window.ADesk;
  const SHOW_DISTANCE = 200, FOLLOW_DISTANCE = 80, READ_HOLD_MS = 600;
  const LABEL = texts.chatJump.label, LABEL_NEW = texts.chatJump.labelNew;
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

  function setUnseen(value) {
    if (unseen === value) return;
    unseen = value;
    dot.hidden = !value;
    const label = value ? LABEL_NEW : LABEL;
    button.setAttribute("aria-label", label);
  }

  function distanceToEnd() {
    return feed.scrollHeight - feed.scrollTop - (feed.clientHeight || 0);
  }

  function update() {
    const distance = distanceToEnd();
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
      if (distanceToEnd() >= FOLLOW_DISTANCE) pinned = false;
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
      lastWidth = feed.clientWidth || 0;
      lastHeight = feed.clientHeight || 0;
      follow();
      update();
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

  feed.addEventListener("scroll", update, { passive: true });
  button.addEventListener("click", function () {
    feed.scrollTop = feed.scrollHeight;
    update();
  });

  chat.chatJump = { update: update, notifyAdded: notifyAdded, reset: function () { setUnseen(false); } };
})();
