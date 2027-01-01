(function () {
  "use strict";

  const { common, texts, chat } = window.ADesk;
  const TEXTS = texts.chatFind;
  const DEBOUNCE_MS = 250;
  const HIGHLIGHT_MS = 1800;

  let bar = null;
  let input = null;
  let statusEl = null;
  let prevBtn = null;
  let nextBtn = null;
  let closeBtn = null;
  let feedEl = null;

  let isOpen = false;
  let activeRoomId = null;
  let activeProjectRoot = null;
  let searchSeq = 0;
  let navSeq = 0;
  let debounceTimer = null;
  let highlightTimer = null;
  let highlightedNode = null;
  let composing = false;
  let searching = false;
  let failed = false;
  let missingOnJump = false;
  let settledQuery = "";
  let ids = [];
  let terms = [];
  let unreadableArchives = 0;
  let currentIndex = -1;
  let pendingNav = 0;
  let boundary = null;
  let bound = false;

  function ensureElements() {
    if (!bar) bar = document.getElementById("chat-find-bar");
    if (!input) input = document.getElementById("chat-find-input");
    if (!statusEl) statusEl = document.getElementById("chat-find-status");
    if (!prevBtn) prevBtn = document.getElementById("btn-chat-find-prev");
    if (!nextBtn) nextBtn = document.getElementById("btn-chat-find-next");
    if (!closeBtn) closeBtn = document.getElementById("btn-chat-find-close");
    if (!feedEl) feedEl = document.getElementById("chat-messages");
    if (bar && !bound) bindHandlers();
    return Boolean(bar && input);
  }

  function clearDebounce() {
    if (debounceTimer !== null) {
      clearTimeout(debounceTimer);
      debounceTimer = null;
    }
  }

  function clearHighlight() {
    if (highlightTimer !== null) {
      clearTimeout(highlightTimer);
      highlightTimer = null;
    }
    if (highlightedNode) {
      highlightedNode.classList.remove("is-find-target");
      highlightedNode.classList.remove("is-find-reduced");
      highlightedNode = null;
    }
  }

  function focusComposer() {
    const textarea = document.getElementById("chat-textarea");
    if (textarea && typeof textarea.focus === "function") textarea.focus();
  }

  function focusAndSelectInput() {
    if (!input) return;
    if (typeof input.focus === "function") input.focus();
    if (typeof input.select === "function") input.select();
  }

  function formatStatus() {
    const query = input ? input.value.trim() : "";
    if (!query) return { text: "", tone: "" };
    if (searching) return { text: TEXTS.searching, tone: "" };
    if (failed) return { text: TEXTS.failed, tone: "is-error" };
    if (settledQuery !== query) return { text: "", tone: "" };
    const extra = unreadableArchives > 0 ? TEXTS.unreadable(unreadableArchives) : "";
    if (ids.length === 0) {
      return { text: TEXTS.noResults + extra, tone: unreadableArchives > 0 ? "is-warning" : "" };
    }
    if (missingOnJump) {
      return { text: TEXTS.notFoundInView + extra, tone: "is-warning" };
    }
    const base = TEXTS.position(currentIndex >= 0 ? currentIndex + 1 : 0, ids.length);
    const edge = boundary === "end" ? TEXTS.atOldest : (boundary === "start" ? TEXTS.atNewest : "");
    return { text: base + edge + extra, tone: unreadableArchives > 0 ? "is-warning" : "" };
  }

  function updateUI() {
    if (statusEl) {
      const next = formatStatus();
      statusEl.textContent = next.text;
      statusEl.classList.toggle("is-error", next.tone === "is-error");
      statusEl.classList.toggle("is-warning", next.tone === "is-warning");
    }
    const hasResults = ids.length > 0 && !searching;
    if (prevBtn) prevBtn.disabled = !hasResults || currentIndex >= ids.length - 1;
    if (nextBtn) nextBtn.disabled = !hasResults || currentIndex <= 0;
  }

  function isHiddenInCard(textNode, root) {
    let el = textNode.parentElement || textNode.parentNode;
    let prev = textNode;
    while (el && el !== root) {
      if (el.hidden) return true;
      if (el.style && el.style.display === "none") return true;
      const tag = el.tagName ? el.tagName.toUpperCase() : "";
      if (tag === "DETAILS" && !el.open) {
        const prevTag = prev && prev.tagName ? prev.tagName.toUpperCase() : "";
        if (prevTag !== "SUMMARY") return true;
      }
      prev = el;
      el = el.parentElement || el.parentNode;
    }
    return false;
  }

  function findFirstTextMatch(node, needleList) {
    const needles = (needleList || []).filter(Boolean).map(t => String(t).toLowerCase());
    if (!needles.length || !node) return null;
    function scan(current) {
      if (!current) return null;
      if (current.nodeType === 3) {
        if (isHiddenInCard(current, node)) return null;
        const text = String(current.nodeValue || "").toLowerCase();
        if (!text) return null;
        let best = null;
        for (let i = 0; i < needles.length; i++) {
          const idx = text.indexOf(needles[i]);
          if (idx >= 0 && (!best || idx < best.offset)) {
            best = { textNode: current, offset: idx, length: needles[i].length };
          }
        }
        return best;
      }
      if (current.nodeType !== 1 && current !== node) return null;
      if (current !== node && (current.hidden || (current.style && current.style.display === "none"))) {
        return null;
      }
      const list = current.childNodes || current.children || [];
      for (let i = 0; i < list.length; i++) {
        const hit = scan(list[i]);
        if (hit) return hit;
      }
      return null;
    }
    return scan(node);
  }

  function scrollToMatch(node, needleList) {
    const feed = feedEl || document.getElementById("chat-messages");
    if (!feed || !node) return;
    const feedRect = typeof feed.getBoundingClientRect === "function" ? feed.getBoundingClientRect() : null;
    const match = findFirstTextMatch(node, needleList);
    if (match && typeof document.createRange === "function" && feedRect && feedRect.height > 0) {
      try {
        const range = document.createRange();
        range.setStart(match.textNode, match.offset);
        range.setEnd(match.textNode, match.offset + match.length);
        const rect = range.getBoundingClientRect();
        if (rect && (rect.height > 0 || rect.width > 0 || rect.top !== 0 || rect.bottom !== 0)) {
          const targetTop = feed.scrollTop + (rect.top - feedRect.top) - (feedRect.height - rect.height) / 2;
          feed.scrollTop = Math.max(0, targetTop);
          return;
        }
      } catch (_err) {
      }
    }
    const cardRect = typeof node.getBoundingClientRect === "function" ? node.getBoundingClientRect() : null;
    if (cardRect && feedRect && feedRect.height > 0) {
      feed.scrollTop = Math.max(0, feed.scrollTop + (cardRect.top - feedRect.top) - 12);
    } else if (typeof node.scrollIntoView === "function") {
      node.scrollIntoView({ block: "start", behavior: "auto" });
    }
  }

  function applyHighlight(node) {
    clearHighlight();
    if (!node) return;
    const reduced = Boolean(common.prefersReducedMotion && common.prefersReducedMotion());
    highlightedNode = node;
    node.classList.add("is-find-target");
    if (reduced) node.classList.add("is-find-reduced");
    highlightTimer = setTimeout(clearHighlight, HIGHLIGHT_MS);
  }

  function revealNode(node, needleList) {
    scrollToMatch(node, needleList);
    applyHighlight(node);
    if (chat.chatJump) chat.chatJump.update();
  }

  function isStaleRoomError(err, targetRoom) {
    const result = err && err.result;
    if (!result || result.ok !== false) return false;
    if (result.room_id && result.room_id !== targetRoom) return true;
    return !result.error;
  }

  function runSearch(query) {
    if (!isOpen) return Promise.resolve();
    const state = common.getCurrentState();
    const activeRoom = common.activeRoom(state);
    if (!activeRoom) {
      close({ focusComposer: false });
      return Promise.resolve();
    }
    const trimmed = String(query || "").trim();
    if (!trimmed) {
      searchSeq++;
      searching = false;
      failed = false;
      missingOnJump = false;
      settledQuery = "";
      ids = [];
      terms = [];
      unreadableArchives = 0;
      currentIndex = -1;
      boundary = null;
      pendingNav = 0;
      updateUI();
      return Promise.resolve();
    }
    const seq = ++searchSeq;
    const targetRoom = activeRoom.id;
    const targetRoot = common.projectRoot(state);
    activeRoomId = targetRoom;
    activeProjectRoot = targetRoot;
    searching = true;
    failed = false;
    missingOnJump = false;
    boundary = null;
    updateUI();
    return common.invokeBridge("find_messages", { project_root: targetRoot, room_id: targetRoom }, trimmed)
      .then(function (res) {
        if (seq !== searchSeq || !isOpen) return;
        if (activeRoomId !== targetRoom || activeProjectRoot !== targetRoot) {
          searching = false;
          pendingNav = 0;
          settledQuery = "";
          updateUI();
          return;
        }
        if (!res || res.ok === false || (res.room_id && res.room_id !== targetRoom)) {
          searching = false;
          pendingNav = 0;
          settledQuery = "";
          updateUI();
          return;
        }
        searching = false;
        failed = false;
        settledQuery = trimmed;
        ids = Array.isArray(res.ids) ? res.ids.slice() : [];
        terms = Array.isArray(res.terms) ? res.terms.slice() : [];
        unreadableArchives = Number(res.unreadable_archives) || 0;
        currentIndex = -1;
        boundary = null;
        missingOnJump = false;
        const nav = pendingNav;
        pendingNav = 0;
        updateUI();
        if (nav !== 0 && ids.length > 0) return step(nav);
      }, function (err) {
        if (seq !== searchSeq || !isOpen) return;
        if (isStaleRoomError(err, targetRoom)) {
          searching = false;
          pendingNav = 0;
          settledQuery = "";
          updateUI();
          return;
        }
        searching = false;
        failed = true;
        ids = [];
        terms = [];
        unreadableArchives = 0;
        pendingNav = 0;
        updateUI();
      });
  }

  function handleQueryInput(waitComposition) {
    clearDebounce();
    searchSeq++;
    navSeq++;
    pendingNav = 0;
    currentIndex = -1;
    boundary = null;
    failed = false;
    missingOnJump = false;
    settledQuery = "";
    ids = [];
    terms = [];
    unreadableArchives = 0;
    clearHighlight();
    const query = input ? input.value : "";
    if (!query.trim()) {
      searching = false;
      updateUI();
      return;
    }
    if (waitComposition) {
      updateUI();
      return;
    }
    searching = false;
    debounceTimer = setTimeout(function () {
      debounceTimer = null;
      runSearch(query);
    }, DEBOUNCE_MS);
    updateUI();
  }

  function step(delta) {
    if (!ensureElements() || !isOpen) return Promise.resolve();
    const trimmed = input.value.trim();
    if (!trimmed) return Promise.resolve();
    if (composing) return Promise.resolve();
    if (searching || debounceTimer !== null || settledQuery !== trimmed) {
      pendingNav = delta;
      if (!searching && debounceTimer !== null) {
        clearDebounce();
        return runSearch(trimmed);
      }
      if (!searching && settledQuery !== trimmed) {
        return runSearch(trimmed);
      }
      return Promise.resolve();
    }
    if (ids.length === 0) {
      updateUI();
      return Promise.resolve();
    }
    let startIdx;
    if (currentIndex < 0) {
      startIdx = 0;
    } else {
      startIdx = currentIndex + delta;
      if (startIdx >= ids.length) {
        boundary = "end";
        missingOnJump = false;
        updateUI();
        return Promise.resolve();
      }
      if (startIdx < 0) {
        boundary = "start";
        missingOnJump = false;
        updateUI();
        return Promise.resolve();
      }
    }
    const token = ++navSeq;
    failed = false;
    boundary = null;
    missingOnJump = false;
    const targetTerms = terms.slice();
    return (async function () {
      let idx = startIdx;
      while (idx >= 0 && idx < ids.length) {
        if (token !== navSeq || !isOpen) return;
        const result = await chat._ensureMessageCard(ids[idx], {
          isCancelled: function () { return token !== navSeq || !isOpen; }
        });
        if (token !== navSeq || !isOpen || !result || result.status === "cancelled") return;
        if (result.status === "error") {
          failed = true;
          missingOnJump = false;
          updateUI();
          return;
        }
        if (result.status === "found" && result.node) {
          currentIndex = idx;
          failed = false;
          missingOnJump = false;
          boundary = null;
          revealNode(result.node, targetTerms);
          updateUI();
          return;
        }
        idx += delta;
      }
      if (token !== navSeq || !isOpen) return;
      missingOnJump = true;
      updateUI();
    })();
  }

  function handleKeydown(e) {
    if (e.key === "Escape") {
      e.preventDefault();
      e.stopPropagation();
      close({ focusComposer: true });
      return;
    }
    if (e.isComposing || composing || e.keyCode === 229) return;
    if (e.key === "Enter") {
      if (e.altKey || e.ctrlKey || e.metaKey) return;
      e.preventDefault();
      step(e.shiftKey ? -1 : 1);
    } else if (e.key === "ArrowUp") {
      if (e.altKey || e.ctrlKey || e.metaKey || e.shiftKey) return;
      e.preventDefault();
      step(1);
    } else if (e.key === "ArrowDown") {
      if (e.altKey || e.ctrlKey || e.metaKey || e.shiftKey) return;
      e.preventDefault();
      step(-1);
    }
  }

  function handleButtonKeydown(e) {
    if (e.key === "Escape") {
      e.preventDefault();
      e.stopPropagation();
      close({ focusComposer: true });
    }
  }

  function bindHandlers() {
    bound = true;
    input.addEventListener("compositionstart", function () { composing = true; });
    input.addEventListener("compositionend", function () {
      composing = false;
      handleQueryInput(false);
    });
    input.addEventListener("input", function () {
      handleQueryInput(composing);
    });
    input.addEventListener("keydown", handleKeydown);
    if (prevBtn) {
      prevBtn.addEventListener("click", function () {
        step(1);
        if (input && typeof input.focus === "function") input.focus();
      });
      prevBtn.addEventListener("keydown", handleButtonKeydown);
    }
    if (nextBtn) {
      nextBtn.addEventListener("click", function () {
        step(-1);
        if (input && typeof input.focus === "function") input.focus();
      });
      nextBtn.addEventListener("keydown", handleButtonKeydown);
    }
    if (closeBtn) {
      closeBtn.addEventListener("click", function () {
        close({ focusComposer: true });
      });
      closeBtn.addEventListener("keydown", handleButtonKeydown);
    }
  }

  function open() {
    const state = common.getCurrentState();
    const activeRoom = common.activeRoom(state);
    if (!activeRoom) return false;
    if (!ensureElements()) return false;
    if (isOpen) {
      focusAndSelectInput();
      return true;
    }
    isOpen = true;
    activeRoomId = activeRoom.id;
    activeProjectRoot = common.projectRoot(state);
    bar.hidden = false;
    updateUI();
    focusAndSelectInput();
    return true;
  }

  function close(options) {
    if (!isOpen) return false;
    isOpen = false;
    if (bar) bar.hidden = true;
    clearDebounce();
    searchSeq++;
    navSeq++;
    pendingNav = 0;
    searching = false;
    clearHighlight();
    if (options && options.focusComposer) focusComposer();
    return true;
  }

  function syncContext(state) {
    if (!isOpen) return;
    const activeRoom = common.activeRoom(state);
    const root = state ? common.projectRoot(state) : null;
    if (!activeRoom || activeRoom.id !== activeRoomId || root !== activeProjectRoot) {
      close({ focusComposer: false });
    }
  }

  chat.chatFind = {
    open,
    close,
    syncContext,
    isOpen: function () { return isOpen; },
    step
  };
})();
