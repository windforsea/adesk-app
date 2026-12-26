(function () {
  "use strict";

  const { common, texts, plan } = window.ADesk;

  const TEXTS = texts.planSources, PANEL_TEXTS = texts.planWorkspace;

  plan._createPlanWorkspaceSources = function (workspace, sessionCache, actions) {
    const { saveCurrentRoomSession, showStatusMessage, updateReferenceButton } = actions;

    function makeSourceKey(item) {
      if (!item) return "";
      return `file:${item.path || (item.source && item.source.path)}`;
    }

    function sourceOptionLabel(item) {
      if (!item) return "";
      if (item.kind === "proposal") {
        let label = item.title || TEXTS.untitled;
        if (item.incomplete) label += TEXTS.incomplete;
        if (item.closed) label += TEXTS.closed;
        return label;
      }
      return item.title || item.path || TEXTS.untitled;
    }

    function ensureSourceContext() {
      const body = typeof document !== "undefined" && document.getElementById("plan-workspace-body");
      if (!body) return null;
      let context = document.getElementById("plan-source-context");
      if (!context) {
        context = document.createElement("div");
        context.id = "plan-source-context";
        context.className = "plan-source-context";
        context.hidden = true;
        const content = document.getElementById("plan-markdown-content");
        if (content && content.parentElement === body) body.insertBefore(context, content);
        else body.appendChild(context);
      }
      return context;
    }

    function contextLine(context, text, className) {
      const line = document.createElement("p");
      line.className = className || "plan-source-note";
      line.textContent = text;
      context.appendChild(line);
      return line;
    }

    function renderSourceContext() {
      const context = ensureSourceContext();
      if (!context) return;
      context.replaceChildren();
      context.hidden = !workspace.selectedItem;
      if (!workspace.selectedItem) return;
      contextLine(context, TEXTS.sourceIdentity + (workspace.selectedItem.path || workspace.selectedItem.source.path), "plan-source-identity");
      if (workspace.selectedItem.closed) contextLine(context, TEXTS.closedNote);
      if (workspace.selectedItem.error) contextLine(context, workspace.selectedItem.error, "plan-source-warning");
    }

    async function loadPlanSources(cursor, history, skipAutoSelect) {
      saveCurrentRoomSession();
      const oldKey = workspace.selectedSourceKey;
      const oldOrder = workspace.sourceOrder || workspace.currentSources;
      const thisGen = ++workspace.requestGeneration;
      workspace.isReadingDocument = true;
      updateReferenceButton();
      const select = document.getElementById("plan-source-select");
      const empty = document.getElementById("plan-empty-state");
      const status = document.getElementById("plan-status-message");
      if (select) select.disabled = true;
      if (status) status.style.display = "none";
      const hide = document.getElementById("plan-hide-closed");
      const includeClosed = hide ? !hide.checked : ((common.getCurrentState() || {}).ui_prefs || {}).plan_hide_closed === false;
      let activeGen = thisGen;
      const current = () => activeGen === workspace.requestGeneration;
      async function page(at, include = includeClosed) {
        const res = await common.invokeBridge("list_plan_sources", at, 50, include);
        if (!current()) return null;
        if (!res || !res.ok) throw new Error(res && res.error || TEXTS.listFailed);
        return { ...res, cursor: at === 0 ? null : at };
      }
      async function catalog(first, include = includeClosed) {
        const pages = [];
        let at = null;
        do {
          const res = first && first.cursor === at ? first : await page(at, include);
          if (!res) return null;
          pages.push(res);
          const next = res.next_cursor;
          if (next != null && (!Number.isInteger(next) || next <= (at || 0))) throw new Error(TEXTS.listCursorStuck);
          at = next == null ? null : next;
        } while (at !== null);
        return pages;
      }
      function display(pages, shown, extra) {
        workspace.currentSources = [...(shown.items || [])];
        if (extra && !workspace.currentSources.some(item => makeSourceKey(item) === makeSourceKey(extra))) workspace.currentSources.push(extra);
        workspace.currentPageCursor = shown.cursor;
        workspace.currentSourceCursor = shown.next_cursor == null ? null : shown.next_cursor;
        workspace.pageHistory = pages.slice(0, pages.indexOf(shown)).map(p => p.cursor);
        if (select) {
          select.querySelectorAll("option").forEach(option => option.remove());
          for (const item of workspace.currentSources) {
            const option = document.createElement("option");
            option.value = makeSourceKey(item);
            option.textContent = sourceOptionLabel(item) + (item.error ? TEXTS.errorSuffix : "");
            option.title = option.textContent;
            option.disabled = !!item.error || !item.source;
            select.appendChild(option);
          }
          select.disabled = !workspace.currentSources.some(item => !item.error && item.source);
          if (typeof window.getComputedStyle === "function") {
            const style = window.getComputedStyle(select);
            const context = document.createElement("canvas").getContext("2d");
            context.font = style.font;
            const labelWidth = Math.max(0, ...Array.from(select.options, option => context.measureText(option.textContent).width));
            const spacing = parseFloat(style.paddingLeft) + parseFloat(style.paddingRight)
              + parseFloat(style.borderLeftWidth) + parseFloat(style.borderRightWidth);
            const preferredMinimum = parseFloat(style.getPropertyValue("--plan-select-min"));
            select.style.width = Math.ceil(Math.max(preferredMinimum, labelWidth + spacing + 18)) + "px";
          }
        }
        const prev = document.getElementById("btn-plan-prev-page"), next = document.getElementById("btn-plan-next-page");
        if (prev) prev.style.display = workspace.pageHistory.length ? "inline-flex" : "none";
        if (next) next.style.display = workspace.currentSourceCursor !== null ? "inline-flex" : "none";
      }
      try {
        let first;
        try { first = await page(cursor === undefined ? null : cursor); }
        catch (error) {
          if (cursor == null || error.code !== "plan_list_cursor_out_of_range") throw error;
          first = await page(null);
        }
        if (!first) return false;
        const pages = await catalog(first);
        if (!pages || !current()) return false;
        const items = pages.flatMap(p => p.items || []);
        workspace.sourceOrder = items;
        const byKey = new Map();
        for (const item of items) {
          const key = makeSourceKey(item);
          if (!byKey.has(key)) byKey.set(key, item);
        }
        const chosen = byKey.get(oldKey);
        if (chosen && (chosen.error || !chosen.source)) {
          workspace.documentText = null;
          display(pages, pages.find(p => (p.items || []).includes(chosen)));
          updateReferenceButton();
          showStatusMessage(chosen.error || TEXTS.noSourceId, "error");
          return false;
        }
        let reason = "";
        let allPages = includeClosed ? pages : null;
        async function loadAllPages(force) {
          if (!force && allPages) return allPages;
          const loaded = await catalog(null, true);
          if (loaded) allPages = loaded;
          return loaded;
        }
        if (!chosen && oldKey && !skipAutoSelect) {
          let hidden = false;
          if (!includeClosed) {
            const all = await loadAllPages();
            if (!all || !current()) return false;
            const found = all.flatMap(p => p.items || []).find(item => makeSourceKey(item) === oldKey);
            if (found && (!found.closed || found.error)) throw new Error(found.error || TEXTS.listChanged);
            hidden = !!found;
          }
          reason = hidden ? TEXTS.hiddenReplaced : TEXTS.deletedReplaced;
        }
        const index = oldOrder.findIndex(item => makeSourceKey(item) === oldKey);
        const preferred = index < 0 ? [] : [...oldOrder.slice(index + 1), ...oldOrder.slice(0, index).reverse()];
        const candidates = skipAutoSelect ? [] : [chosen,
          ...preferred.map(old => byKey.get(makeSourceKey(old))).filter(Boolean), ...items
        ].filter(Boolean);
        const seen = new Set();
        const failures = [];
        for (const item of candidates) {
          const key = makeSourceKey(item);
          if (seen.has(key)) continue;
          seen.add(key);
          if (item.error || !item.source) { failures.push(item.error || TEXTS.noSourceId); continue; }
          const shown = reason ? pages.find(p => (p.items || []).includes(item)) : (first.items || []).length ? pages.find(p => p.cursor === first.cursor) : pages.find(p => (p.items || []).length);
          display(pages, shown, item);
          if (select) select.value = key;
          activeGen = workspace.requestGeneration + 1;
          const ok = await selectSourceByKey(key);
          if (!current()) return false;
          if (ok) { showStatusMessage(reason || TEXTS.refreshed, "info"); return true; }
          const all = await loadAllPages(true);
          if (!all || !current()) return false;
          if (all.flatMap(p => p.items || []).some(entry => makeSourceKey(entry) === key)) return false;
          for (const p of pages) p.items = (p.items || []).filter(entry => makeSourceKey(entry) !== key);
          items.splice(items.indexOf(item), 1);
          reason = TEXTS.deletedReplaced;
        }
        if (!current()) return false;
        display(pages, pages.find(p => p.cursor === first.cursor) || pages[0]);
        if (!skipAutoSelect) {
          activeGen = workspace.requestGeneration + 1;
          await selectSourceByKey("");
          if (!current()) return false;
          if (items.length || failures.length) {
            if (empty) empty.style.display = "none";
            showStatusMessage(failures.join("\n") || TEXTS.sourceUnreadable, "error");
            return false;
          }
          if (empty) {
            let emptyText = TEXTS.noPlansGuide;
            if (!includeClosed) {
              const all = await loadAllPages();
              if (!all || !current()) return false;
              if (all.flatMap(p => p.items || []).length) emptyText = TEXTS.onlyClosedPlans;
            }
            empty.textContent = emptyText;
            empty.style.display = "flex";
          }
        }
        return true;
      } catch (error) {
        if (!current()) return false;
        workspace.documentText = null;
        updateReferenceButton();
        showStatusMessage(common.errorText(error), "error");
        return false;
      } finally {
        if (current()) {
          workspace.isReadingDocument = false;
          saveCurrentRoomSession();
        }
      }
    }

    async function readFullSource(source, generation) {
      let accumulatedText = "";
      let cursor = null;
      let eof = false;

      while (!eof) {
        const res = await common.invokeBridge("read_plan_source", source, cursor, 16000);
        if (generation !== workspace.requestGeneration) return null;
        if (!res || !res.ok) {
          throw new Error((res && res.error) || TEXTS.sourceUnreadable);
        }
        accumulatedText += (res.text || "");
        eof = !!res.eof;
        if (!eof && (!Number.isInteger(res.next_cursor) || res.next_cursor <= (cursor || 0))) {
          throw new Error(TEXTS.sourceCursorStuck);
        }
        cursor = res.next_cursor;
      }

      return accumulatedText;
    }

    async function selectSourceByKey(sourceKey) {
      const sameSelection = sourceKey === workspace.selectedSourceKey;
      if (sameSelection) saveCurrentRoomSession();
      else if (sessionCache[workspace.currentRoomKey]) sessionCache[workspace.currentRoomKey].scrollTop = 0;
      workspace.selectedSourceKey = sourceKey;
      workspace.isReadingDocument = false;
      const thisGen = ++workspace.requestGeneration;

      const selectEl = typeof document !== "undefined" && document.getElementById("plan-source-select");
      if (selectEl && Array.from(selectEl.children || []).some(option => option.value === sourceKey)) {
        selectEl.value = sourceKey;
      }
      const titleEl = typeof document !== "undefined" && document.getElementById("plan-current-title");
      const refNameEl = typeof document !== "undefined" && document.getElementById("plan-ref-name");
      const emptyEl = typeof document !== "undefined" && document.getElementById("plan-empty-state");
      const contentEl = typeof document !== "undefined" && document.getElementById("plan-markdown-content");
      const statusEl = typeof document !== "undefined" && document.getElementById("plan-status-message");

      if (statusEl) statusEl.style.display = "none";
      let keepShown = sameSelection && !!sourceKey && workspace.documentText != null && !!workspace.selectedItem;
      function clearShown() {
        keepShown = false;
        if (contentEl) contentEl.replaceChildren();
        workspace.documentText = null;
        workspace.selectedItem = null;
        if (titleEl) titleEl.textContent = PANEL_TEXTS.noSelectedDocument;
        if (refNameEl) refNameEl.textContent = PANEL_TEXTS.noSelectedPlan;
        updateReferenceButton();
        renderSourceContext();
      }
      if (!keepShown) clearShown();

      if (!sourceKey) {
        if (emptyEl) {
          emptyEl.textContent = PANEL_TEXTS.selectPrompt;
          emptyEl.style.display = "flex";
        }
        return;
      }

      const savedItem = sessionCache[workspace.currentRoomKey] && sessionCache[workspace.currentRoomKey].selectedItem;
      const item = workspace.currentSources.find(function (s) { return makeSourceKey(s) === sourceKey; })
        || (sameSelection && savedItem);
      if (!item) {
        if (keepShown) clearShown();
        showStatusMessage(TEXTS.notFound, "error");
        return;
      }

      if (item.error || !item.source) {
        if (keepShown) clearShown();
        showStatusMessage(TEXTS.fileUnreadable(item.error || TEXTS.noSourceId), "error");
        return;
      }
      workspace.selectedItem = item;
      renderSourceContext();

      const docTitle = item.title || item.path || PANEL_TEXTS.defaultTitle;
      if (titleEl) titleEl.textContent = docTitle;
      if (refNameEl) refNameEl.textContent = docTitle;
      if (emptyEl) emptyEl.style.display = "none";

      workspace.isReadingDocument = true;
      try {
        const fullText = await readFullSource(item.source, thisGen);
        if (thisGen !== workspace.requestGeneration) return;
        const unchanged = keepShown && fullText === workspace.documentText;
        workspace.documentText = fullText;
        const bodyEl = typeof document !== "undefined" && document.getElementById("plan-workspace-body");
        const keptTop = bodyEl ? bodyEl.scrollTop : 0;

        if (contentEl && !unchanged) {
          if (typeof common.renderMarkdownInto === "function") {
            common.renderMarkdownInto(contentEl, fullText);
          } else {
            contentEl.textContent = fullText;
          }
        }

        if (bodyEl && keepShown) {
          if (!unchanged) bodyEl.scrollTop = keptTop;
        } else if (bodyEl) {
          const saved = sessionCache[workspace.currentRoomKey];
          if (saved && saved.selectedKey === sourceKey && saved.scrollTop) {
            bodyEl.scrollTop = saved.scrollTop;
          } else {
            bodyEl.scrollTop = 0;
          }
        }
        return true;
      } catch (err) {
        if (thisGen !== workspace.requestGeneration) return;
        if (keepShown && contentEl) contentEl.replaceChildren();
        workspace.documentText = null;
        showStatusMessage(TEXTS.sourceFailed(common.errorText(err)), "error");
        return false;
      } finally {
        if (thisGen === workspace.requestGeneration) {
          workspace.isReadingDocument = false;
          saveCurrentRoomSession();
          updateReferenceButton();
          renderSourceContext();
        }
      }
    }

    return {
      makeSourceKey,
      renderSourceContext,
      loadPlanSources,
      selectSourceByKey
    };
  };
})();
