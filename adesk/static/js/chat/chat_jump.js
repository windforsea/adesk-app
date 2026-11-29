(function () {
  "use strict";

  const { texts, chat } = window.ADesk;
  const SHOW_DISTANCE = 200, FOLLOW_DISTANCE = 80;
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
  let visible = false, unseen = false, queued = false, pinned = true;
  let lastWidth = feed.clientWidth || 0, lastHeight = feed.clientHeight || 0;

  function setUnseen(value) {
    if (unseen === value) return;
    unseen = value;
    dot.hidden = !value;
    const label = value ? LABEL_NEW : LABEL;
    button.setAttribute("aria-label", label);
  }

  function update() {
    const distance = feed.scrollHeight - feed.scrollTop - (feed.clientHeight || 0);
    if ((feed.clientWidth || 0) === lastWidth && (feed.clientHeight || 0) === lastHeight) {
      pinned = distance < FOLLOW_DISTANCE;
    }
    const show = distance >= SHOW_DISTANCE;
    if (show !== visible) {
      visible = show;
      button.hidden = !show;
    }
    if (distance < FOLLOW_DISTANCE) setUnseen(false);
  }

  function notifyAdded() {
    setUnseen(true);
    if (queued || !window.requestAnimationFrame) return;
    queued = true;
    window.requestAnimationFrame(function () { queued = false; update(); });
  }

  if (typeof window.ResizeObserver === "function") {
    new window.ResizeObserver(function () {
      lastWidth = feed.clientWidth || 0;
      lastHeight = feed.clientHeight || 0;
      if (pinned) feed.scrollTop = feed.scrollHeight;
      update();
    }).observe(feed);
  }

  feed.addEventListener("scroll", update, { passive: true });
  button.addEventListener("click", function () {
    feed.scrollTop = feed.scrollHeight;
    update();
  });

  chat.chatJump = { update: update, notifyAdded: notifyAdded, reset: function () { setUnseen(false); } };
})();
