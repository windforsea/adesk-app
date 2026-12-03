(function () {
  "use strict";

  const { common, texts, usage } = window.ADesk;
  const escapeHTML = common.escapeHTML;
  const TEXTS = texts.usageDock;
  const container = document.getElementById("usage-statusbar");
  const errorList = document.getElementById("ai-usage-errors");
  const cardList = document.getElementById("usage-cards");
  const usageStrip = document.getElementById("usage-strip");
  const usageTooltip = document.getElementById("usage-tooltip");
  const recipientButton = document.getElementById("btn-recipient");
  const recipientLabel = document.getElementById("recipient-label");
  let currentUsageSnapshot = null, currentUsageErrors = [], usageSlideOpen = false;
  let recipient, refreshContextMeter, updateWebLayout;
  function setUsageSnapshot(snapshot, errors) {
    currentUsageSnapshot = snapshot;
    currentUsageErrors = errors || [];
  }

  function applyUsageUpdate(event) {
    const snapshot = event.snapshot || event.data;
    if (!snapshot) return;
    setUsageSnapshot(snapshot, event.partial_errors);
    renderAiUsageCards(currentUsageSnapshot, currentUsageErrors);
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
    return TEXTS.remainingPercent(Math.ceil(percent));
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

  function formatObservedTime(iso) {
    const parts = parseDateTimeParts(iso);
    if (!parts) return null;
    const today = parts.date.toDateString() === new Date().toDateString();
    return { short: today ? parts.time : TEXTS.monthDay(parts.month, parts.day), full: parts.full };
  }

  function isManualOnlyProvider(provider) {
    return Boolean(provider && provider.provider === "Antigravity" && !provider.usage_group);
  }

  function autoCheckAntigravity() {
    return common.getCurrentState()?.settings?.antigravity_allowed === true;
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

  function displayWindows(provider) {
    const rings = provider.rings || {};
    return [[TEXTS.fiveHour, rings.outer, "five_hour"], [TEXTS.weekly, rings.inner, "weekly"]]
      .filter(entry => !provider.required_windows || provider.required_windows.includes(entry[2]));
  }

  function barState(ring, provider) {
    if (ring && (ring.is_ambiguous || ring.status === "ambiguous")) return "ambiguous";
    if (ring && (ring.is_stale || ring.status === "stale")) {
      const antigravity = provider?.provider === "Antigravity" || provider?.owner === "Antigravity";
      return antigravity && Number.isFinite(ring.remaining_percent) ? "stale-value" : "stale";
    }
    if (!ring || ring.is_null || !ring.has_data || !Number.isFinite(ring.remaining_percent) ||
        ["null-state", "unknown", "unsupported", "unavailable", "invalid"].includes(ring.status)) return "null-state";
    return "";
  }

  function stateText(ring, state = barState(ring)) {
    return state === "ambiguous" ? TEXTS.ambiguous : state === "stale" ? TEXTS.stale :
      state && state !== "stale-value" ? TEXTS.unmeasured : formatRemainingPercent(ring.remaining_percent);
  }

  function barHTML(ring, name, windowType, state) {
    const hasValue = !state || state === "stale-value";
    const percent = hasValue ? Math.max(0, Math.min(100, ring.remaining_percent)) : 0;
    return '<span class="usage-bar ' + (windowType ? "window-" + windowType + " " : "") + state + '" aria-label="' + escapeHTML(name + ' ' + stateText(ring, state)) +
      '"><span class="usage-fill ' + (hasValue ? remainingColorClass(percent) : '') + '" style="width:' + percent + '%"></span></span>';
  }

  let focusedTooltip = null;
  function hideUsageTooltip() {
    if (usageTooltip) usageTooltip.hidden = true;
  }

  function updateUsageOverlayLayout() {
    common.setCenterPanelClass("compact-room-header", common.measureCenterPanel().width < 600);
    hideUsageTooltip();
  }

  function renderAiUsageRingEntries(entries) {
    if (!usageStrip) return;
    focusedTooltip = null;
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
      const statusHtml = '<span class="usage-bars">' + windows.map(([label, ring, type]) => barHTML(ring, label, type, barState(ring, p))).join("") + '</span>' +
        (resetCount ? '<span class="usage-reset-chip">↻' + resetCount + '</span>' : "");
      button.innerHTML = '<span class="usage-provider-name">' + escapeHTML(p.provider) + '</span>' + statusHtml;
      const show = function (event) {
        if (usageSlideOpen || !usageTooltip) return;
        const tip = usageTooltip;
        tip.textContent = windows.map(([label, ring]) => label + " " + stateText(ring, barState(ring, p))).join(" / ") +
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
    renderAiUsageRingEntries(buildCardEntries(snapshot));
  }

  function buildCardEntries(snapshot) {
    const state = common.getCurrentState() || {};
    const agents = (state.settings && state.settings.agents) || [];
    const snapshotProviders = snapshot ? displayProviders(snapshot) : [];
    if (!agents.length) {
      return snapshotProviders.map(function (p) { return { provider: p, agent: null }; });
    }
    const usable = recipient.usableAgents(state);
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
    const state = common.getCurrentState() || {};
    if (!entry.agent || entry.agent.identity !== recipient.effectiveRecipientTarget?.(state)) return false;
    return (entry.provider.usage_group || "") === (recipient.effectiveRecipientCard?.(state) || "");
  }

  function selectEntry(entry, close) {
    if (!entry.agent || !recipient.recipientSelectionAllowed?.(common.getCurrentState() || {})) return;
    recipient.selectRecipientTarget(entry.agent.identity, entry.provider.usage_group);
    if (close) closeAiUsageSlide();
  }

  function appendAgentModelControls(card, agent, provider, snapshot) {
    const key = provider.usage_group;
    const profile = key ? (agent.card_profiles || {})[key] || {model: provider.models[0], effort: agent.effort} : agent;
    const controls = document.createElement("div");
    controls.className = "usage-card-controls";
    ["click", "keydown", "change"].forEach(type => controls.addEventListener(type, event => event.stopPropagation()));
    const modelSel = document.createElement("select");
    modelSel.className = "form-select form-select-sm usage-model-select";
    modelSel.setAttribute("aria-label", TEXTS.modelLabel(agent.name));
    modelSel.setAttribute("data-identity", agent.identity);
    const catalog = (common.MODEL_CATALOG && common.MODEL_CATALOG[agent.name]) || [];
    const models = key ? provider.models : (
      common.baseCardModelIds
        ? common.baseCardModelIds(snapshot, agent.name)
        : (common.catalogModelIds ? common.catalogModelIds(agent.name, false) : catalog.map(function (m) { return m.id; }))
            .filter(id => !common.modelAvailable || common.modelAvailable(snapshot, agent.name, id))
    );
    modelSel.disabled = Boolean(key && models.length === 1);

    const effortSel = document.createElement("select");
    effortSel.className = "form-select form-select-sm usage-effort-select";
    effortSel.setAttribute("aria-label", TEXTS.effortLabel(agent.name));
    effortSel.setAttribute("data-identity", agent.identity);
    const selectedModel = profile.model || models[0] || "";
    const efforts = common.modelEfforts ? common.modelEfforts(agent.name, selectedModel) : [];
    const preferredEffort = efforts.includes(profile.effort) ? profile.effort : efforts[0];
    common.fillModelEffortSelects(modelSel, effortSel, agent.name, models, profile.model, preferredEffort);

    modelSel.addEventListener("change", function () {
      const prevModel = profile.model || "";
      const prevEffort = profile.effort || "";
      const nextEffort = common.fillEffortSelect
        ? common.fillEffortSelect(effortSel, agent.name, modelSel.value, effortSel.value)
        : effortSel.value;
      recipient.saveAgentProfile(agent.identity, modelSel.value, nextEffort, key).catch(function () {
        modelSel.value = prevModel;
        if (common.fillEffortSelect) {
          common.fillEffortSelect(effortSel, agent.name, prevModel, prevEffort);
        } else {
          effortSel.value = prevEffort;
        }
      });
    });

    effortSel.addEventListener("change", function () {
      const prevEffort = profile.effort || "";
      recipient.saveAgentProfile(agent.identity, modelSel.value, effortSel.value, key).catch(function () {
        effortSel.value = prevEffort;
      });
    });

    controls.appendChild(modelSel);
    controls.appendChild(effortSel);
    card.appendChild(controls);
  }

  let deferredCards = false;
  let manualRefreshingProvider = null;
  function renderAiUsageCards(snapshot, partialErrors, forceRender) {
    if (!cardList) return;
    if (usageSlideOpen && !forceRender) {
      deferredCards = true;
      recipient.renderRecipient();
      return;
    }
    deferredCards = false;
    const entries = buildCardEntries(snapshot);
    renderAiUsageRingEntries(entries);
    cardList.replaceChildren();
    const errors = Array.isArray(partialErrors) ? partialErrors.filter(Boolean) : [];
    if (errorList) {
      errorList.style.display = errors.length ? "block" : "none";
      errorList.textContent = errors.length ? TEXTS.partialErrors + errors.join("; ") : "";
    }
    entries.forEach(function (entry) {
      const p = entry.provider;
      const agent = entry.agent;
      const isSelected = selectedEntry(entry);
      const card = document.createElement("article");
      card.className = "usage-card" + (isSelected ? " is-selected-recipient" : "");
      card.setAttribute("tabindex", "0");
      card.setAttribute("data-provider", p.provider);
      card.setAttribute("role", "button");
      card.setAttribute("aria-pressed", String(isSelected));
      if (p.usage_group) card.setAttribute("data-card", p.usage_group);
      if (agent) card.setAttribute("data-identity", agent.identity);
      card.addEventListener("click", function (event) {
        if (!event.target.closest(".usage-card-controls, .usage-manual-refresh-btn")) selectEntry(entry, true);
      });
      card.addEventListener("keydown", function (event) {
        if (event.target === card && event.key === "Enter") { event.preventDefault(); selectEntry(entry, true); }
      });
      const badgeText = ["stale", "ambiguous"].includes(p.collection_status) ? stateText({ status: p.collection_status }) : "";
      const badge = badgeText ? '<span class="usage-provider-badge">' + escapeHTML(badgeText) + '</span>' : "";
      const resetCount = resetCreditCount(p);
      const resetExpiry = resetCount ? resetCreditExpiry(p) : "";
      const resetHtml = resetCount ? '<span class="usage-reset-count"' + (resetExpiry ? ' data-tooltip="' + escapeHTML(TEXTS.earliestExpiry(resetExpiry)) + '"' : "") +
        '>' + TEXTS.resetCredits(resetCount) + '</span>' : "";
      const header = document.createElement("div");
      header.className = "usage-provider-header";
      const titleHtml = '<span class="usage-provider-name">' + escapeHTML(p.provider) + '</span>';
      header.innerHTML = titleHtml + badge + resetHtml;
      const manualGroup = document.createElement("span");
      manualGroup.className = "usage-manual-group";
      if (isManualOnlyProvider(p)) {
        const checked = document.createElement("span");
        checked.className = "usage-manual-note";
        const observed = formatObservedTime(p.observed_at);
        checked.textContent = observed ? observed.short : TEXTS.neverChecked;
        if (observed) checked.setAttribute("data-tooltip", TEXTS.lastCheckedAt(observed.full));
        manualGroup.appendChild(checked);
      }
      if (isManualOnlyProvider(p) && !autoCheckAntigravity()) {
        const checkBtn = document.createElement("button");
        checkBtn.type = "button";
        checkBtn.className = "usage-manual-refresh-btn";
        checkBtn.setAttribute("data-provider", p.provider);
        checkBtn.setAttribute("aria-label", TEXTS.manualCheckAria(p.provider));
        const checking = manualRefreshingProvider === p.provider;
        checkBtn.disabled = checking;
        checkBtn.textContent = checking ? TEXTS.manualCheckLoading : TEXTS.manualCheckButton;
        checkBtn.addEventListener("click", function (event) {
          event.stopPropagation();
          if (manualRefreshingProvider) return;
          manualRefreshingProvider = p.provider;
          checkBtn.disabled = true;
          checkBtn.textContent = TEXTS.manualCheckLoading;
          fetchAndRenderAiUsage(true, { rediscover: false, provider: p.provider }).finally(function () {
            manualRefreshingProvider = null;
            if (currentUsageSnapshot) renderAiUsageCards(currentUsageSnapshot, currentUsageErrors, true);
            else {
              for (const currentButton of cardList.querySelectorAll(".usage-manual-refresh-btn")) {
                currentButton.disabled = false;
                currentButton.textContent = TEXTS.manualCheckButton;
              }
            }
          });
        });
        checkBtn.addEventListener("keydown", function (event) {
          event.stopPropagation();
        });
        manualGroup.appendChild(checkBtn);
      }
      if (isManualOnlyProvider(p)) header.appendChild(manualGroup);
      card.appendChild(header);
      if (p.usage_group) {
        const blank = document.createElement("div");
        blank.className = "usage-stat-row usage-stat-placeholder";
        blank.setAttribute("aria-hidden", "true");
        card.appendChild(blank);
      }
      displayWindows(p).forEach(function (winEntry) {
        const ring = winEntry[1];
        const rowState = barState(ring, p);
        const hasValue = !rowState || rowState === "stale-value";
        const row = document.createElement("div");
        row.className = "usage-stat-row";
        const resetText = hasValue ? formatResetText(ring) : "";
        row.innerHTML = '<span class="usage-row-label">' + TEXTS.limitRow(winEntry[0]) + '</span><span class="usage-stat-val ' + (hasValue ? remainingColorClass(ring.remaining_percent) : '') + '">' +
          escapeHTML(stateText(ring, rowState)) + '</span>' + (resetText ? '<span class="usage-stat-reset">' + escapeHTML(resetText) + '</span>' : '') +
          barHTML(ring, winEntry[0], winEntry[2], rowState);
        card.appendChild(row);
      });
      const extra = (p.windows || []).filter(w => w.duration_mins !== 300 && w.duration_mins !== 10080);
      if (extra.length) {
        const box = document.createElement("div");
        box.className = "usage-extra-windows";
        extra.forEach(function (w) {
          const row = document.createElement("div");
          const group = w.group_name || w.group || w.model || "";
          const name = w.window_name || w.bucket_name || w.name || w.bucket_id || w.model || TEXTS.defaultWindow;
          if (typeof w.remaining_percent === "number") row.className = "usage-stat-val " + remainingColorClass(w.remaining_percent);
          row.textContent = (group ? group + " / " : "") + name + ": " + (typeof w.remaining_percent === "number" ? formatUsageRemaining(w) : TEXTS.unmeasured);
          box.appendChild(row);
        });
        card.appendChild(box);
      }
      if (p.collection_status !== "fresh" && (p.error_code || p.message)) {
        const note = document.createElement("div");
        note.className = "field-hint";
        note.textContent = p.error_code || p.message;
        card.appendChild(note);
      }
      if (agent) {
        appendAgentModelControls(card, agent, p, snapshot);
      }
      cardList.appendChild(card);
    });
    setUsageExpanded(Boolean(usageSlideOpen));
    recipient.renderRecipient();
  }

  const USAGE_AUTO_REFRESH_MS = 120000;
  const ANTIGRAVITY_CHECK_MIN_MS = 480000;
  const ANTIGRAVITY_CHECK_SPREAD_MS = 120000;
  let usageAutoTimer = null;
  let antigravityCheckTimer = null;
  let usageFetchInFlight = 0;

  function startUsageAutoRefresh() {
    if (usageAutoTimer !== null || typeof window.setInterval !== "function") return;
    usageAutoTimer = window.setInterval(function () {
      if (usageFetchInFlight || !common.isBackendReady()) return;
      fetchAndRenderAiUsage(true, { rediscover: false }).catch(function () {});
    }, USAGE_AUTO_REFRESH_MS);
  }

  function checkAntigravityUsage() {
    window.clearTimeout(antigravityCheckTimer);
    antigravityCheckTimer = window.setTimeout(checkAntigravityUsage,
      ANTIGRAVITY_CHECK_MIN_MS + Math.random() * ANTIGRAVITY_CHECK_SPREAD_MS);
    if (!autoCheckAntigravity() || !common.isBackendReady()) return;
    const provider = buildCardEntries(currentUsageSnapshot).map(entry => entry.provider).find(isManualOnlyProvider);
    if (provider) fetchAndRenderAiUsage(true, { rediscover: false, provider: provider.provider });
  }

  async function fetchAndRenderAiUsage(refresh, options) {
    usageFetchInFlight += 1;
    try {
      const payload = { refresh: Boolean(refresh) };
      if (options && options.rediscover === false) payload.rediscover = false;
      if (options && options.provider) payload.provider = options.provider;
      const res = await common.invokeBridge("get_ai_usage_snapshot", payload);
      if (res && res.snapshot) {
        setUsageSnapshot(res.snapshot, res.partial_errors);
      } else if (res && res.providers) {
        setUsageSnapshot(res, res.partial_errors);
      } else if (res && res.ok === false) {
        throw new Error(res.error || TEXTS.fetchError);
      }
      if (currentUsageSnapshot) {
        renderAiUsageCards(currentUsageSnapshot, currentUsageErrors, Boolean(options && options.provider));
        refreshContextMeter();
        updateUsageOverlayLayout();
      }
    } catch (err) {
      currentUsageErrors.push(String(err.message || err));
      if (errorList) {
        errorList.style.display = "block";
        errorList.textContent = TEXTS.fetchFailed + (err.message || err);
      }
    } finally {
      usageFetchInFlight -= 1;
    }
  }

  let animationTimer = null;
  let animationEnd = null;
  function setUsageExpanded(expanded) {
    if (!container) return;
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
      animationTimer = window.setTimeout(finish, 350);
    }
    updateWebLayout(true);
  }
  function closeAiUsageSlide() {
    changeExpanded(false);
    if (!deferredCards) return;
    deferredCards = false;
    renderAiUsageCards(currentUsageSnapshot, currentUsageErrors);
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
    updateUsageOverlayLayout();
  }

  Object.assign(usage, {updateUsageOverlayLayout, hideUsageTooltip, applyUsageUpdate,
    renderAiUsageRings, renderAiUsageCards, renderAiUsagePopover: renderAiUsageCards,
    fetchAndRenderAiUsage, startUsageAutoRefresh, checkAntigravityUsage,
    closeAiUsageSlide, closeOpenUsageSlide, toggleUsageSlide, setupAiUsageHandlers, setUsageSnapshot,
    getUsageSnapshot: () => currentUsageSnapshot,
    getUsageErrors: () => currentUsageErrors,
    isUsageSlideOpen: () => usageSlideOpen,
    configureUsage(recipientActions, refreshContext, layoutWeb) {
      recipient = recipientActions;
      refreshContextMeter = refreshContext;
      updateWebLayout = layoutWeb;
    }
  });
})();
