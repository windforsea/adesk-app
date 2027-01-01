(function () {
  "use strict";

  const { common, texts, usage } = window.ADesk;
  const escapeHTML = common.escapeHTML;
  const TEXTS = texts.usageDock;
  const container = document.getElementById("usage-statusbar");
  const cardList = document.getElementById("usage-cards");
  const usageStrip = document.getElementById("usage-strip");
  const usageTooltip = document.getElementById("usage-tooltip");
  const recipientButton = document.getElementById("btn-recipient");
  const recipientLabel = document.getElementById("recipient-label");
  let currentUsageSnapshot = null, usageFetchFailed = false, usageSlideOpen = false;
  let recipient, refreshContextMeter, updateWebLayout;
  let latestUsageTime = -Infinity;
  function setUsageSnapshot(snapshot) {
    const time = Date.parse(snapshot?.updated_at);
    if (time < latestUsageTime) return false;
    if (Number.isFinite(time)) latestUsageTime = time;
    currentUsageSnapshot = snapshot;
    common.setModelChoices(snapshot?.model_choices);
    usageFetchFailed = false;
    return true;
  }

  function applyUsageUpdate(event) {
    if (event.failed) {
      usageFetchFailed = true;
      renderFetchedUsage();
      return;
    }
    const snapshot = event.snapshot || event.data;
    if (!snapshot || !setUsageSnapshot(snapshot)) return;
    renderAiUsageCards(currentUsageSnapshot);
    refreshContextMeter();
  }

  function formatRemainingTime(resetsAtIso, usedPercent) {
    if (!resetsAtIso) return usedPercent === 0 ? TEXTS.notUsed : TEXTS.resetUnknown;
    const diffMs = new Date(resetsAtIso).getTime() - Date.now();
    if (isNaN(diffMs)) return TEXTS.resetUnknown;
    if (diffMs <= 0) return TEXTS.resetPassed;
    const totalMins = Math.floor(diffMs / 60000);
    const days = Math.floor(totalMins / 1440);
    const hours = Math.floor((totalMins % 1440) / 60);
    const mins = totalMins % 60;
    if (days > 0) return TEXTS.afterDays(days, hours);
    if (hours > 0) return TEXTS.afterHours(hours, mins);
    return TEXTS.afterMinutes(mins);
  }

  function formatRemainingPercent(percent) {
    return TEXTS.remainingPercent(percent < 1 ? 0 : Math.ceil(percent));
  }

  function formatResetText(ring) {
    const resetText = formatRemainingTime(ring.resets_at, ring.used_percent);
    return resetText === TEXTS.resetUnknown || resetText === TEXTS.resetPassed ? "" : resetText;
  }

  function formatUsageRemaining(ring) {
    const remaining = formatRemainingPercent(ring.remaining_percent);
    const resetText = formatResetText(ring);
    return resetText ? `${remaining} · ${resetText}` : remaining;
  }

  function remainingColorClass(percent) {
    const settings = (common.getCurrentState() && common.getCurrentState().settings) || {};
    const warn = settings.usage_warn_percent === undefined ? 40 : settings.usage_warn_percent;
    const danger = settings.usage_danger_percent === undefined ? 20 : settings.usage_danger_percent;
    return percent <= danger ? "danger" : percent <= warn ? "warning" : "";
  }

  function resetCreditCount(provider) {
    const count = provider && provider.reset_credits ? provider.reset_credits.available_count : 0;
    return Number.isInteger(count) && count >= 1 ? count : 0;
  }

  function parseDateTimeParts(iso) {
    if (!iso) return null;
    const date = new Date(iso);
    if (isNaN(date.getTime())) return null;
    const pad = n => String(n).padStart(2, "0");
    const month = date.getMonth() + 1;
    const day = date.getDate();
    const time = pad(date.getHours()) + ":" + pad(date.getMinutes());
    return { date, month, day, time, full: TEXTS.expiryDate(month, day, time) };
  }

  function resetCreditExpiry(provider) {
    const parts = parseDateTimeParts(provider && provider.reset_credits ? provider.reset_credits.earliest_expires_at : null);
    return parts ? parts.full : "";
  }

  function displayProviders(snapshot) {
    return common.normalizeProvidersList(snapshot).flatMap(p => {
      const agent = (((common.getCurrentState() || {}).settings || {}).agents || []).find(a => a.name === p.provider);
      const groups = common.usageCardGroups(snapshot, p, agent || { name: p.provider });
      return [p, ...groups.map(([key, group]) => ({...p, provider: group.label || key,
        owner: p.provider, usage_group: key, models: group.models, windows: [], reset_credits: null,
        required_windows: ["weekly"], rings: {inner: group.weekly_window}}))];
    }).filter(p => p.installed === true);
  }

  function isWeeklyOnlyProvider(provider) {
    if (provider.required_windows) return false;
    if (!["fresh", "stale"].includes(provider.collection_status)) return false;
    const rings = provider.rings || {};
    const outer = rings.outer;
    const inner = rings.inner;
    const outerAbsent = !outer || (outer.has_data === false && ["fresh", "stale"].includes(outer.status));
    const innerValid = Boolean(inner && inner.has_data !== false && ["fresh", "stale"].includes(inner.status) &&
      Number.isFinite(inner.remaining_percent));
    return outerAbsent && innerValid;
  }

  function displayWindows(provider) {
    const rings = provider.rings || {};
    const required = provider.required_windows || (isWeeklyOnlyProvider(provider) ? ["weekly"] : null);
    return [[TEXTS.fiveHour, rings.outer, "five_hour"], [TEXTS.weekly, rings.inner, "weekly"]]
      .filter(entry => !required || required.includes(entry[2]))
      .map(([label, ring, type]) => ({ label, ring, type, ...barInfo(ring) }));
  }

  function barState(ring) {
    if (ring && (ring.is_ambiguous || ring.status === "ambiguous")) return "ambiguous";
    if (!ring || ring.is_null || !ring.has_data || !Number.isFinite(ring.remaining_percent) ||
        ["null-state", "unknown", "unsupported", "unavailable", "invalid"].includes(ring.status)) return "null-state";
    return staleClass(ring);
  }

  function staleClass(item) {
    return usageFetchFailed || item.status === "stale" ? "stale" : "";
  }

  function barInfo(ring) {
    const state = barState(ring);
    const hasValue = !state || state === "stale";
    const value = hasValue ? formatRemainingPercent(ring.remaining_percent) :
      state === "ambiguous" ? TEXTS.ambiguous : TEXTS.unmeasured;
    return { state, hasValue, value, text: state === "stale" ? value + " · " + TEXTS.stale : value };
  }

  function barHTML({ ring, label, type, state, hasValue, text }) {
    const percent = hasValue ? Math.max(0, Math.min(100, ring.remaining_percent)) : 0;
    return '<span class="usage-bar ' + (type ? "window-" + type + " " : "") + state + '" aria-label="' + escapeHTML(label + ' ' + text) +
      '"><span class="usage-fill ' + (hasValue ? remainingColorClass(percent) : '') + '" style="width:' + percent + '%"></span></span>';
  }

  let focusedTooltip = null;
  function hideUsageTooltip() {
    if (usageTooltip) usageTooltip.hidden = true;
  }

  let overlayWidth = null;
  function updateUsageOverlayLayout() {
    const width = common.measureCenterPanel().width;
    common.setCenterPanelClass("compact-room-header", width < 600);
    if (width === overlayWidth) return;
    overlayWidth = width;
    hideUsageTooltip();
  }

  function renderAiUsageRingEntries(entries) {
    if (!usageStrip) return;
    focusedTooltip = null;
    const previousIndex = Array.from(usageStrip.children).findIndex(el => el.classList.contains("is-selected-recipient"));
    const selectedIndex = entries.findIndex(selectedEntry);
    if (previousIndex >= 0 && selectedIndex >= 0 && previousIndex !== selectedIndex) {
      usageStrip.setAttribute("data-dir", selectedIndex < previousIndex ? "left" : "right");
    }
    usageStrip.replaceChildren();
    entries.forEach(function (entry, idx) {
      const p = entry.provider;
      const button = document.createElement("button");
      button.type = "button";
      button.className = "usage-provider" + (selectedEntry(entry) ? " is-selected-recipient" : "");
      if (idx === 0) button.id = "btn-ai-usage-badge";
      button.setAttribute("data-provider", p.provider);
      const resetCount = resetCreditCount(p);
      const resetExpiry = resetCount ? resetCreditExpiry(p) : "";
      button.setAttribute("aria-label", TEXTS.providerLabel(p.provider) + (resetCount ? ", " + TEXTS.resetCredits(resetCount) : ""));
      button.setAttribute("aria-pressed", String(selectedEntry(entry)));
      if (entry.agent) button.setAttribute("data-identity", entry.agent.identity);
      if (p.usage_group) button.setAttribute("data-card", p.usage_group);
      const windows = displayWindows(p);
      const statusHtml = '<span class="usage-bars">' + windows.map(barHTML).join("") + '</span>' +
        (resetCount ? '<span class="usage-reset-chip">↻' + resetCount + '</span>' : "");
      button.innerHTML = '<span class="usage-provider-name">' + escapeHTML(p.provider) + '</span>' + statusHtml;
      const show = function (event) {
        if (usageSlideOpen || !usageTooltip) return;
        const tip = usageTooltip;
        tip.textContent = windows.map(({ label, text }) => label + " " + text).join(" / ") +
          (resetCount ? " / " + TEXTS.resetCredits(resetCount) + (resetExpiry ? " (" + TEXTS.resetExpiry(resetExpiry) + ")" : "") : "");
        tip.hidden = false;
        common.positionTooltip(tip, button, event && event.type === "mouseenter" ? event : null);
        button.setAttribute("aria-describedby", "usage-tooltip");
      };
      button.addEventListener("mouseenter", show);
      button.addEventListener("focus", function () { focusedTooltip = show; show(); });
      button.addEventListener("mouseleave", function () { if (document.activeElement !== button) hideUsageTooltip(); });
      button.addEventListener("blur", function () { focusedTooltip = null; hideUsageTooltip(); });
      const select = function () { selectEntry(entry, false); };
      button.addEventListener("click", select);
      button.addEventListener("keydown", function (event) {
        if (event.key === "Enter" || event.key === " ") { event.preventDefault(); select(); }
      });
      usageStrip.appendChild(button);
    });
    if (!entries.length) usageStrip.textContent = TEXTS.noInstalledAi;
  }

  function renderAiUsageRings(snapshot) {
    if (reorderHeld) {
      heldRender = true;
      return;
    }
    renderAiUsageRingEntries(buildCardEntries(snapshot));
  }

  function buildCardEntries(snapshot) {
    const state = common.getCurrentState() || {};
    const agents = (state.settings && state.settings.agents) || [];
    const snapshotProviders = snapshot ? displayProviders(snapshot) : [];
    if (!agents.length) {
      return snapshotProviders.map(function (p) { return { provider: p, agent: null }; });
    }
    const order = state.settings.agent_card_order || [];
    const rank = agent => {
      const index = order.indexOf(agent.identity);
      return index < 0 ? order.length : index;
    };
    const usable = recipient.usableAgents(state).sort((a, b) => rank(a) - rank(b));
    const byName = new Map();
    snapshotProviders.forEach(function (p) {
      if (!byName.has(p.provider)) byName.set(p.provider, p);
    });
    const entries = [];
    usable.forEach(function (agent) {
      const p = byName.get(agent.name) || {
        provider: agent.name,
        installed: true,
        collection_status: "fresh",
        rings: {},
        windows: []
      };
      entries.push({ provider: p, agent: agent });
      snapshotProviders.filter(p => p.owner === agent.name).forEach(p => entries.push({ provider: p, agent }));
    });
    return entries;
  }

  function selectedEntry(entry) {
    const chosen = recipient.selectedRecipient(common.getCurrentState() || {});
    if (!entry.agent || entry.agent.identity !== chosen.target) return false;
    return (entry.provider.usage_group || "") === chosen.card;
  }

  function selectEntry(entry, close) {
    if (!entry.agent || !recipient.recipientSelectionAllowed?.(common.getCurrentState() || {})) return;
    recipient.selectRecipientTarget(entry.agent.identity, entry.provider.usage_group);
    if (close) closeAiUsageSlide();
  }

  function cardProfile(agent, provider) {
    const key = provider.usage_group;
    return key ? (agent.card_profiles || {})[key] || { model: provider.models[0], effort: agent.effort } : agent;
  }

  const pendingEfforts = new Map();
  let effortSeq = 0;

  function effortProfileKey(identity, cardKey) {
    return JSON.stringify([identity, cardKey || ""]);
  }

  function syncSelectionClasses(containerEl, selector, targetEntry) {
    if (!containerEl) return;
    const targetIdentity = targetEntry.agent.identity;
    const targetCard = targetEntry.provider.usage_group || "";
    Array.from(containerEl.querySelectorAll(selector)).forEach(function (el) {
      const match = el.getAttribute("data-identity") === targetIdentity
        && (el.getAttribute("data-card") || "") === targetCard;
      el.classList.toggle("is-selected-recipient", match);
      el.setAttribute("aria-pressed", String(match));
      if (match && typeof el.scrollIntoView === "function") {
        el.scrollIntoView({ block: "nearest", inline: "nearest" });
      }
    });
  }

  function selectAdjacentCard(delta) {
    const state = common.getCurrentState() || {};
    if (!recipient.recipientSelectionAllowed?.(state)) return false;
    const entries = buildCardEntries(currentUsageSnapshot).filter(function (entry) {
      return Boolean(entry.agent);
    });
    if (entries.length <= 1) return false;
    const currentIndex = entries.findIndex(selectedEntry);
    const nextIndex = currentIndex < 0
      ? (delta > 0 ? 0 : entries.length - 1)
      : (currentIndex + delta + entries.length) % entries.length;
    const nextEntry = entries[nextIndex];
    if (usageStrip && currentIndex >= 0 && currentIndex !== nextIndex) {
      usageStrip.setAttribute("data-dir", nextIndex < currentIndex ? "left" : "right");
    }
    selectEntry(nextEntry, false);
    if (usageSlideOpen) {
      syncSelectionClasses(usageStrip, ".usage-provider", nextEntry);
      syncSelectionClasses(cardList, ".usage-card", nextEntry);
    }
    return true;
  }

  function findCardEffortSelect(identity, cardKey) {
    if (!cardList) return null;
    const targetCard = cardKey || "";
    const card = Array.from(cardList.querySelectorAll(".usage-card")).find(function (el) {
      return el.getAttribute("data-identity") === identity
        && (el.getAttribute("data-card") || "") === targetCard;
    });
    return card ? card.querySelector(".usage-effort-select") : null;
  }

  function syncEffortSelectValue(identity, cardKey, effort) {
    const sel = findCardEffortSelect(identity, cardKey);
    if (sel && effort !== undefined && effort !== null) sel.value = effort;
  }

  function currentAgentById(identity, fallback) {
    const agents = common.getCurrentState()?.settings?.agents || [];
    return agents.find(function (a) { return a.identity === identity; }) || fallback;
  }

  function changeSelectedEffort(delta) {
    const state = common.getCurrentState() || {};
    if (!recipient.recipientSelectionAllowed?.(state)) return Promise.resolve(false);
    const entry = buildCardEntries(currentUsageSnapshot).find(function (item) {
      return item.agent && selectedEntry(item);
    });
    if (!entry) return Promise.resolve(false);
    const agent = entry.agent;
    const provider = entry.provider;
    const key = provider.usage_group;
    const profileKey = effortProfileKey(agent.identity, key);
    const profile = cardProfile(agent, provider);
    const models = key ? provider.models : common.baseCardModelIds(currentUsageSnapshot, agent.name);
    const savedModel = profile.model || models[0] || "";
    const pending = pendingEfforts.get(profileKey);
    const baseEffort = pending && pending.model === savedModel ? pending.effort : profile.effort;
    const efforts = common.modelEfforts(agent.name, savedModel);
    if (!Array.isArray(efforts) || !efforts.length) return Promise.resolve(false);
    const currentEffort = efforts.includes(baseEffort) ? baseEffort : efforts[0];
    const currentIndex = efforts.indexOf(currentEffort);
    const nextIndex = Math.max(0, Math.min(efforts.length - 1, currentIndex + delta));
    if (nextIndex === currentIndex) return Promise.resolve(false);
    const nextEffort = efforts[nextIndex];
    const record = { model: savedModel, effort: nextEffort, seq: ++effortSeq };
    pendingEfforts.set(profileKey, record);
    syncEffortSelectValue(agent.identity, key, nextEffort);
    return recipient.saveAgentProfile(agent.identity, savedModel, nextEffort, key).then(function () {
      if (pendingEfforts.get(profileKey) === record) pendingEfforts.delete(profileKey);
      if (!pendingEfforts.has(profileKey)) {
        const latest = cardProfile(currentAgentById(agent.identity, agent), provider);
        syncEffortSelectValue(agent.identity, key, latest.effort || nextEffort);
      }
      return true;
    }, function () {
      pendingEfforts.delete(profileKey);
      const latest = cardProfile(currentAgentById(agent.identity, agent), provider);
      const savedEfforts = common.modelEfforts(agent.name, latest.model || savedModel);
      const savedEffort = savedEfforts.includes(latest.effort) ? latest.effort : savedEfforts[0];
      syncEffortSelectValue(agent.identity, key, savedEffort);
      return false;
    });
  }

  function appendAgentModelControls(card, agent, provider, snapshot) {
    const key = provider.usage_group;
    const profile = cardProfile(agent, provider);
    const profileKey = effortProfileKey(agent.identity, key);
    const controls = common.createNode(card, "div", null, "usage-card-controls");
    ["click", "keydown", "change"].forEach(type => controls.addEventListener(type, event => event.stopPropagation()));
    const modelSel = common.createNode(controls, "select", null, "form-select form-select-sm usage-model-select");
    modelSel.setAttribute("aria-label", TEXTS.modelLabel(agent.name));
    modelSel.setAttribute("data-identity", agent.identity);
    const models = key ? provider.models : common.baseCardModelIds(snapshot, agent.name);
    modelSel.disabled = Boolean(key && models.length === 1);

    const effortSel = common.createNode(controls, "select", null, "form-select form-select-sm usage-effort-select");
    effortSel.setAttribute("aria-label", TEXTS.effortLabel(agent.name));
    effortSel.setAttribute("data-identity", agent.identity);
    const selectedModel = profile.model || models[0] || "";
    const efforts = common.modelEfforts(agent.name, selectedModel);
    const preferredEffort = efforts.includes(profile.effort) ? profile.effort : efforts[0];
    common.fillModelEffortSelects(modelSel, effortSel, agent.name, models, profile.model, preferredEffort);

    modelSel.addEventListener("change", function () {
      pendingEfforts.delete(profileKey);
      const current = cardProfile(currentAgentById(agent.identity, agent), provider);
      const prevModel = current.model || "";
      const prevEffort = current.effort || "";
      const nextEffort = common.fillEffortSelect(effortSel, agent.name, modelSel.value, effortSel.value);
      recipient.saveAgentProfile(agent.identity, modelSel.value, nextEffort, key).catch(function () {
        modelSel.value = prevModel;
        common.fillEffortSelect(effortSel, agent.name, prevModel, prevEffort);
      });
    });

    effortSel.addEventListener("change", function () {
      pendingEfforts.delete(profileKey);
      const prevEffort = cardProfile(currentAgentById(agent.identity, agent), provider).effort || "";
      recipient.saveAgentProfile(agent.identity, modelSel.value, effortSel.value, key).catch(function () {
        effortSel.value = prevEffort;
      });
    });
  }

  let deferredCards = false;
  let reorderHeld = false, heldRender = false;
  let renderedCardsKey = null;
  function cardsRenderKey(snapshot, entries) {
    const state = common.getCurrentState() || {};
    const chosen = recipient.selectedRecipient(state);
    return JSON.stringify([snapshot, usageFetchFailed, entries.map(entry => [entry.provider.provider, entry.provider.usage_group || "", entry.agent]),
      chosen.target, chosen.card, document.documentElement.getAttribute("lang"), Math.floor(Date.now() / 60000)]);
  }

  function renderAiUsageCards(snapshot) {
    if (!cardList) return;
    if (reorderHeld) {
      heldRender = true;
      recipient.renderRecipient();
      return;
    }
    if (usageSlideOpen) {
      deferredCards = true;
      recipient.renderRecipient();
      return;
    }
    drawUsageCards(snapshot);
  }

  function drawUsageCards(snapshot) {
    deferredCards = false;
    const entries = buildCardEntries(snapshot);
    const key = cardsRenderKey(snapshot, entries);
    if (key === renderedCardsKey) {
      recipient.renderRecipient();
      return;
    }
    renderedCardsKey = key;
    renderAiUsageRingEntries(entries);
    cardList.replaceChildren();
    entries.forEach(function (entry) {
      const p = entry.provider;
      const agent = entry.agent;
      const isSelected = selectedEntry(entry);
      const card = common.createNode(null, "article", null, "usage-card" + (isSelected ? " is-selected-recipient" : ""));
      card.setAttribute("tabindex", "0");
      card.setAttribute("data-provider", p.provider);
      card.setAttribute("role", "button");
      card.setAttribute("aria-pressed", String(isSelected));
      if (p.usage_group) card.setAttribute("data-card", p.usage_group);
      if (agent) card.setAttribute("data-identity", agent.identity);
      card.addEventListener("click", function (event) {
        if (!event.target.closest(".usage-card-controls")) selectEntry(entry, true);
      });
      card.addEventListener("keydown", function (event) {
        if (event.target === card && event.key === "Enter") { event.preventDefault(); selectEntry(entry, true); }
      });
      const badgeText = p.collection_status === "ambiguous" ? TEXTS.ambiguous :
        ["fresh", "stale"].includes(p.collection_status) && staleClass({ status: p.collection_status }) ? TEXTS.stale : "";
      const badge = badgeText ? '<span class="usage-provider-badge">' + escapeHTML(badgeText) + '</span>' : "";
      const resetCount = resetCreditCount(p);
      const resetExpiry = resetCount ? resetCreditExpiry(p) : "";
      const resetHtml = resetCount ? '<span class="usage-reset-count"' + (resetExpiry ? ' data-tooltip="' + escapeHTML(TEXTS.earliestExpiry(resetExpiry)) + '"' : "") +
        '>' + TEXTS.resetCredits(resetCount) + '</span>' : "";
      const header = common.createNode(card, "div", null, "usage-provider-header");
      const titleHtml = '<span class="usage-provider-name">' + escapeHTML(p.provider) + '</span>';
      header.innerHTML = titleHtml + badge + resetHtml;
      const windows = displayWindows(p);
      if (p.usage_group || (windows.length === 1 && windows[0].type === "weekly")) {
        const blank = common.createNode(card, "div", null, "usage-stat-row usage-stat-placeholder");
        blank.setAttribute("aria-hidden", "true");
      }
      windows.forEach(function (winEntry) {
        const { ring, label, state, hasValue, value } = winEntry;
        const row = common.createNode(card, "div", null, "usage-stat-row");
        const resetText = hasValue ? formatResetText(ring) : "";
        row.innerHTML = '<span class="usage-row-label">' + TEXTS.limitRow(label) + '</span><span class="usage-stat-val ' + (hasValue ? remainingColorClass(ring.remaining_percent) : '') + ' ' + state + '">' +
          escapeHTML(value) + '</span>' + (resetText ? '<span class="usage-stat-reset">' + escapeHTML(resetText) + '</span>' : '') +
          barHTML(winEntry);
      });
      const extra = (p.windows || []).filter(w => w.duration_mins !== 300 && w.duration_mins !== 10080);
      if (extra.length) {
        const box = common.createNode(card, "div", null, "usage-extra-windows");
        extra.forEach(function (w) {
          const row = common.createNode(box, "div");
          const group = w.group_name || w.group || w.model || "";
          const name = w.window_name || w.bucket_name || w.name || w.bucket_id || w.model || TEXTS.defaultWindow;
          if (typeof w.remaining_percent === "number") row.className = "usage-stat-val " + remainingColorClass(w.remaining_percent) + " " + staleClass(w);
          row.textContent = (group ? group + " / " : "") + name + ": " + (typeof w.remaining_percent === "number" ? formatUsageRemaining(w) : TEXTS.unmeasured);
        });
      }
      if (p.limit_notice) {
        common.createNode(card, "div", TEXTS.limitNotice[p.limit_notice], "field-hint");
      }
      if (p.collection_status !== "fresh" && p.message) {
        common.createNode(card, "div", p.message, "field-hint");
      }
      if (agent) {
        appendAgentModelControls(card, agent, p, snapshot);
      }
      cardList.appendChild(card);
    });
    setUsageExpanded(Boolean(usageSlideOpen));
    recipient.renderRecipient();
  }

  function holdUsageRender() {
    reorderHeld = true;
  }

  function releaseUsageRender() {
    reorderHeld = false;
    if (!heldRender) return;
    heldRender = false;
    renderAiUsageCards(currentUsageSnapshot);
  }

  function applyCardOrder(order) {
    const settings = common.getCurrentState()?.settings;
    if (!settings) return;
    settings.agent_card_order = order;
    const scrolls = [usageStrip, cardList].map(element => [element, element.scrollLeft]);
    drawUsageCards(currentUsageSnapshot);
    scrolls.forEach(([element, left]) => { element.scrollLeft = left; });
  }

  const USAGE_AUTO_REFRESH_MS = 120000;
  const USAGE_FETCH_TIMEOUT_MS = 45000;
  let usageAutoTimer = null;
  let usageFetchInFlight = 0;
  let initialUsageComplete = false;

  function startUsageAutoRefresh() {
    if (common.isRemoteScreen()) return;
    if (usageAutoTimer !== null || typeof window.setInterval !== "function") return;
    usageAutoTimer = window.setInterval(function () {
      if (usageFetchInFlight || !common.isBackendReady()) return;
      fetchAndRenderAiUsage(true, { rediscover: false }).catch(function () {});
    }, USAGE_AUTO_REFRESH_MS);
  }

  function renderFetchedUsage() {
    if (!currentUsageSnapshot) return;
    renderAiUsageCards(currentUsageSnapshot);
    refreshContextMeter();
    updateUsageOverlayLayout();
  }

  async function fetchAndRenderAiUsage(refresh, options) {
    const first = !initialUsageComplete && !usageFetchInFlight;
    usageFetchInFlight += 1;
    let timer;
    const deadline = new Promise((_, reject) => {
      timer = window.setTimeout(() => reject(new Error("usage_fetch_timeout")), USAGE_FETCH_TIMEOUT_MS);
    });
    let snapshot;
    try {
      const payload = { refresh: Boolean(refresh) };
      if (options && options.rediscover === false) payload.rediscover = false;
      const res = await Promise.race([common.invokeBridge("get_ai_usage_snapshot", payload), deadline]);
      snapshot = res?.snapshot || (res?.providers && res);
      if (!snapshot) throw new Error(res?.error || "usage_snapshot_missing");
      if (!setUsageSnapshot(snapshot)) return;
      if (first) await Promise.race([options?.onInitialSnapshot?.(), deadline]);
      renderFetchedUsage();
    } catch (err) {
      console.warn(err);
      usageFetchFailed = !snapshot;
      renderFetchedUsage();
    } finally {
      window.clearTimeout(timer);
      usageFetchInFlight -= 1;
      if (first) {
        initialUsageComplete = true;
        options?.onInitialComplete?.();
      }
    }
  }

  let animationTimer = null;
  let animationEnd = null;
  function setUsageExpanded(expanded) {
    if (!container) return;
    if (!expanded && document.activeElement === document.getElementById("sound-button")) {
      document.getElementById("donate-button").focus();
    }
    container.classList.toggle("open", expanded);
    cardList.hidden = !expanded;
    if (usageStrip) usageStrip.hidden = expanded;
    if (recipientButton) recipientButton.setAttribute("aria-expanded", String(expanded));
    hideUsageTooltip();
  }

  function changeExpanded(expanded) {
    usageSlideOpen = expanded;
    if (!container) return;
    if (animationTimer !== null) window.clearTimeout(animationTimer);
    if (animationEnd) container.removeEventListener("transitionend", animationEnd);
    const reduced = common.prefersReducedMotion();
    const height = container.getBoundingClientRect().height;
    container.style.height = height + "px";
    container.style.flexBasis = "auto";
    container.classList.toggle("is-animating", !reduced);
    setUsageExpanded(expanded);
    const target = expanded ? cardList.scrollHeight : 40;
    void container.offsetHeight;
    container.style.height = target + "px";
    const finish = function () {
      if (animationEnd) container.removeEventListener("transitionend", animationEnd);
      animationEnd = null;
      if (animationTimer !== null) window.clearTimeout(animationTimer);
      animationTimer = null;
      container.style.height = usageSlideOpen ? "auto" : "40px";
      container.classList.remove("is-animating");
      updateWebLayout();
    };
    if (reduced) finish();
    else {
      animationEnd = function (event) {
        if (event.target === container && event.propertyName === "height") finish();
      };
      container.addEventListener("transitionend", animationEnd);
      animationTimer = window.setTimeout(finish, common.slideEasing().duration + 100);
    }
    updateWebLayout(true);
  }
  function closeAiUsageSlide() {
    changeExpanded(false);
    if (!deferredCards) return;
    deferredCards = false;
    renderAiUsageCards(currentUsageSnapshot);
  }
  function closeOpenUsageSlide() {
    if (!usageSlideOpen) return false;
    closeAiUsageSlide();
    return true;
  }
  function toggleUsageSlide() {
    if (!closeOpenUsageSlide()) changeExpanded(true);
  }

  function isAiUsageClickInside(target) {
    if (container && target && container.contains(target)) return true;
    if (target && ((recipientButton && common.isElementOrDescendant(recipientButton, target)) || target === recipientLabel)) {
      return true;
    }
    return false;
  }

  function setupAiUsageHandlers() {
    document.addEventListener("pointerdown", function (event) {
      if (usageSlideOpen && !isAiUsageClickInside(event.target)) closeAiUsageSlide();
    });
    window.addEventListener("blur", closeOpenUsageSlide);
    const toolbar = document.getElementById("usage-toolbar");
    if (toolbar) toolbar.addEventListener("click", function (event) {
      if (usageSlideOpen || event.target.closest(".usage-provider")) return;
      changeExpanded(true);
    });
    [usageStrip, cardList].filter(Boolean).forEach(function (el) {
      el.addEventListener("wheel", function (event) {
        if (el.scrollWidth <= el.clientWidth || Math.abs(event.deltaX || 0) >= Math.abs(event.deltaY || 0)) return;
        event.preventDefault();
        el.scrollLeft += event.deltaY * (event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? el.clientWidth : 1);
        hideUsageTooltip();
      }, {passive:false});
      el.addEventListener("scroll", function () {
        hideUsageTooltip();
        if (focusedTooltip && !usageSlideOpen) focusedTooltip();
      });
    });
    if (typeof ResizeObserver === "function" && container) {
      new ResizeObserver(function () {
        updateWebLayout(container.classList.contains("is-animating"));
      }).observe(container);
    }
    if (container && usageStrip && cardList) usage._bindCardReorder({
      bar: container,
      lists: [{ element: usageStrip, selector: ".usage-provider" }, { element: cardList, selector: ".usage-card" }],
      hold: holdUsageRender,
      release: releaseUsageRender,
      applyOrder: applyCardOrder,
      hideTooltip: hideUsageTooltip
    });
    updateUsageOverlayLayout();
  }

  Object.assign(usage, {updateUsageOverlayLayout, hideUsageTooltip, applyUsageUpdate,
    renderAiUsageRings, renderAiUsageCards, renderAiUsagePopover: renderAiUsageCards,
    fetchAndRenderAiUsage, startUsageAutoRefresh,
    closeAiUsageSlide, closeOpenUsageSlide, toggleUsageSlide, setupAiUsageHandlers, setUsageSnapshot,
    selectAdjacentCard, changeSelectedEffort,
    isInitialUsageComplete: () => initialUsageComplete,
    getUsageSnapshot: () => currentUsageSnapshot,
    configureUsage(recipientActions, refreshContext, layoutWeb) {
      recipient = recipientActions;
      refreshContextMeter = refreshContext;
      updateWebLayout = layoutWeb;
    }
  });
})();
