(function () {
  "use strict";

  const { common, texts } = window.ADesk;

  const MD_MAX_CHARS = 300000;
  const MD_PLAIN_CLASS = "md-plain-text";
  const MD_MAX_DEPTH = 4;
  const MD_INLINE = /(?<!`)(`+)|\*\*([\s\S]+?)\*\*|(?<![\w])__((?:(?!__)[\s\S])+?)__(?![\w])|~~([\s\S]+?)~~|\*([^\s*](?:[^*]*?[^\s*])?)\*|(?<![\w])_([^\s_][^_]*?)_(?![\w])|!\[([^\[\]\n]*)\]\((<[^>\n]+>|file:\/\/\/[^)\n]+|(?:[^\s()]|\([^\s()]*\))+)\)|\[([^\[\]\n]+)\]\((<[^>\n]+>|file:\/\/\/[^)\n]+|(?:[^\s()]|\([^\s()]*\))+)\)|(https?:\/\/[^\s<>()]+)/g;
  const MD_URL_END = /(?<![.,;:!?'"])[.,;:!?'"]+$/;
  const MD_URL_HOST_HANGUL = /^(https?:\/\/[^\/?#]*?[^\/?#.\-가-힣])[가-힣].*$/i;
  const MD_URL_PARTICLE = new RegExp("(?<=[!-~])(?<![/=#&_+~-])(?:"
    + "(?:에서|에게|에|께서|께|으로서|으로써|로서|로써|으로|로|까지|부터|처럼|보다|만|하고|이랑|랑|와|과|마다|대로|마저|조차|밖에)(?:부터|까지)?[는은도만의를을이가]?"
    + "|[은는이가을를의도나]|이나|이란|란|이라고|라고|이라는|라는|이며|이고|이다|입니다|이에요|예요|인데)$"
    + "|(?<=\\/)(?:에서[는도]?|에[는도]?|으로|로|까지|부터|를|는)$"
    + "|(?<=:\\/\\/[^/]+\\/)[은이가을와과도의만]$");
  const MD_TABLE_SEP = /^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$/;
  const MD_LIST_ITEM = /^(\s*)([-*+]|\d{1,9}[.)])\s+(.*)$/;

  function mdPathTarget(raw) {
    if (typeof raw !== "string") return null;
    let p;
    try { p = decodeURIComponent(raw.trim().split("#")[0]).replace(/:\d+(-\d+|:\d+)?$/, ""); } catch (_) { return null; }
    if (/^file:/i.test(p)) {
      const local = p.match(/^file:\/\/(\/.*)$/i);
      if (!local) return null;
      p = local[1];
    }
    if (/^\/[A-Za-z]:[\\/]/.test(p)) p = p.slice(1);
    if (!p || p.length > 260 || /[<>"|?*\u0000-\u001f]/.test(p)) return null;
    if (/^[a-z][a-z0-9+.-]*:\/\//i.test(p) || p.startsWith("//") || p.startsWith("\\\\")) return null;
    const hasDrive = /^[A-Za-z]:[\\/]/.test(p);
    if ((hasDrive ? p.slice(2) : p).indexOf(":") !== -1) return null;
    const segments = p.split(/[\\/]+/).filter(Boolean);
    if (segments.length === 0) return null;
    const last = segments[segments.length - 1];
    const separators = (p.match(/[\\/]/g) || []).length;
    const looksLikePath = hasDrive || /^\.{1,2}[\\/]/.test(p) || /[\\/]$/.test(p) || last.indexOf(".") > 0 || separators >= 2;
    return looksLikePath ? p : null;
  }

  function mdCodePathTarget(raw) {
    const p = mdPathTarget(raw);
    return p && /[\\/]/.test(p) ? p : null;
  }

  let openLink;
  common.configureMarkdownLinks = function (open) { openLink = open; };

  let mdCollected = null;
  let mdBaseDir = "";

  function mdAttachPathAction(el, path) {
    if (mdCollected) mdCollected.push(path);
    const paths = mdCollected;
    common.bindLinkAction(el, function () {
      openLink(path, false, paths);
    }, texts.markdown.openProjectFile + path);
  }

  function mdAttachWebAction(el, url) {
    if (!common.isRemoteScreen()) {
      common.bindLinkAction(el, function () { openLink(url); }, url);
    } else if (/^https?:\/\/(?!(localhost|127\.0\.0\.1|\[::1\])(?![\w.-]))/i.test(url)) {
      common.bindLinkAction(el, function () { window.open(url, "_blank", "noopener,noreferrer"); }, url);
    } else {
      el.classList.remove("md-link");
    }
  }

  function mdRelativeToBase(path) {
    if (!mdBaseDir || /^([A-Za-z]:)?[\\/]/.test(path)) return path;
    const root = (mdBaseDir.match(/^(?:[A-Za-z]:)?[\\/]/) || [""])[0];
    const parts = [];
    for (const part of (mdBaseDir.slice(root.length) + "/" + path).split(/[\\/]+/)) {
      if (!part || part === ".") continue;
      if (part === ".." && parts.length && parts[parts.length - 1] !== "..") parts.pop();
      else if (part !== ".." || !root) parts.push(part);
    }
    return root.replace("\\", "/") + parts.join("/") + (/[\\/]$/.test(path) ? "/" : "");
  }

  function mdUnwrapLink(raw) {
    const s = String(raw || "").trim();
    return s.startsWith("<") && s.endsWith(">") ? s.slice(1, -1).trim() : s;
  }

  function mdLinkAction(parent, el, linkUrl) {
    const url = mdUnwrapLink(linkUrl);
    if (/^https?:\/\//i.test(url) || /^localhost(?::\d+)?(?:[/?#]|$)/i.test(url)) {
      mdAttachWebAction(el, url);
      common.createNode(parent, "span", " (" + url + ")", "md-url");
    } else {
      const linkPath = mdPathTarget(url);
      if (linkPath) mdAttachPathAction(el, mdRelativeToBase(linkPath));
    }
  }

  function mdBareUrl(raw) {
    return raw.replace(MD_URL_HOST_HANGUL, "$1").replace(MD_URL_END, "")
      .replace(MD_URL_PARTICLE, "").replace(MD_URL_END, "");
  }

  function mdText(parent, str) {
    if (!str) return;
    if (typeof document.createTextNode === "function") {
      parent.appendChild(document.createTextNode(str));
    } else {
      const span = document.createElement("span");
      span.textContent = str;
      parent.appendChild(span);
    }
  }

  function mdBacktickRuns(text) {
    const runs = new Map();
    for (const m of text.matchAll(/`+/g)) {
      const starts = runs.get(m[0].length);
      if (starts) starts.push(m.index); else runs.set(m[0].length, [m.index]);
    }
    return runs;
  }

  function mdCodeSpan(text, start, open, runs) {
    const after = start + open;
    for (let size = open; size > 0; size--) {
      const starts = runs.get(size);
      if (!starts) continue;
      let lo = 0, hi = starts.length;
      while (lo < hi) {
        const mid = (lo + hi) >> 1;
        if (starts[mid] > after) hi = mid; else lo = mid + 1;
      }
      if (lo < starts.length) return { code: text.slice(start + size, starts[lo]), end: starts[lo] + size };
    }
    return null;
  }

  function mdInline(parent, text, depth, inLink) {
    text = String(text);
    const pattern = new RegExp(MD_INLINE);
    let last = 0, runs = null, m;
    while ((m = pattern.exec(text)) !== null) {
      const nested = depth < MD_MAX_DEPTH;
      if (m[1] !== undefined) {
        runs = runs || mdBacktickRuns(text);
        const span = mdCodeSpan(text, m.index, m[1].length, runs);
        if (!span) continue;
        mdText(parent, text.slice(last, m.index));
        last = pattern.lastIndex = span.end;
        const codeEl = common.createNode(parent, "code", span.code, "md-code");
        if (!inLink) {
          const codePath = mdCodePathTarget(span.code);
          if (codePath) mdAttachPathAction(codeEl, codePath);
        }
        continue;
      }
      mdText(parent, text.slice(last, m.index));
      last = pattern.lastIndex;
      if (m[3] !== undefined && /^[A-Za-z0-9_]+$/.test(m[3])) {
        mdText(parent, m[0]);
      } else if (m[2] !== undefined || m[3] !== undefined) {
        const el = common.createNode(parent, "strong");
        if (nested) mdInline(el, m[2] !== undefined ? m[2] : m[3], depth + 1, inLink); else mdText(el, m[0]);
      } else if (m[4] !== undefined) {
        const el = common.createNode(parent, "del");
        if (nested) mdInline(el, m[4], depth + 1, inLink); else mdText(el, m[4]);
      } else if (m[5] !== undefined || m[6] !== undefined) {
        const el = common.createNode(parent, "em");
        if (nested) mdInline(el, m[5] !== undefined ? m[5] : m[6], depth + 1, inLink); else mdText(el, m[0]);
      } else if (m[8] !== undefined) {
        const el = common.createNode(parent, "span", null, "md-link");
        mdText(el, m[7] || m[8]);
        mdLinkAction(parent, el, m[8]);
      } else if (m[9] !== undefined) {
        const el = common.createNode(parent, "span", null, "md-link");
        if (nested) mdInline(el, m[9], depth + 1, true); else mdText(el, m[9]);
        mdLinkAction(parent, el, m[10]);
      } else if (m[11] !== undefined) {
        if (inLink) {
          mdText(parent, m[11]);
        } else {
          const bareUrl = mdBareUrl(m[11]);
          const urlEl = common.createNode(parent, "span", bareUrl, "md-url");
          mdAttachWebAction(urlEl, bareUrl);
          last = pattern.lastIndex = m.index + bareUrl.length;
        }
      }
    }
    mdText(parent, text.slice(last));
  }

  function mdInlineLines(parent, lines) {
    lines.forEach(function (line, k) {
      if (k > 0) common.createNode(parent, "br");
      mdInline(parent, line.trim(), 0);
    });
  }

  function mdSplitRow(line) {
    let t = line.trim();
    if (t.startsWith("|")) t = t.slice(1);
    if (t.endsWith("|") && !t.endsWith("\\|")) t = t.slice(0, -1);
    const cells = [];
    let cur = "", tick = 0;
    for (let i = 0; i < t.length; i++) {
      const ch = t[i];
      if (!tick && ch === "\\" && t[i + 1] === "|") { cur += "|"; i++; continue; }
      if (ch === "`") {
        let j = i;
        while (j < t.length && t[j] === "`") j++;
        const len = j - i;
        cur += t.slice(i, j);
        tick = tick === 0 ? len : (tick === len ? 0 : tick);
        i = j - 1;
        continue;
      }
      if (!tick && ch === "|") { cells.push(cur.trim()); cur = ""; continue; }
      cur += ch;
    }
    cells.push(cur.trim());
    return cells;
  }

  function mdTableAligns(line) {
    return mdSplitRow(line).map(function (cell) {
      const left = cell.startsWith(":"), right = cell.endsWith(":");
      return left && right ? "center" : right ? "right" : left ? "left" : null;
    });
  }

  function mdIsTableStart(lines, i) {
    return lines[i].indexOf("|") !== -1 && i + 1 < lines.length
      && lines[i + 1].indexOf("|") !== -1 && MD_TABLE_SEP.test(lines[i + 1]);
  }

  const MD_FENCE = /^\s*(`{3,}|~{3,})/;
  const MD_FENCE_LANGUAGE = /^\s*(`{3,}|~{3,})\s*([\w+#.-]*)/;
  const MD_HR = /^\s{0,3}([-*_])(\s*\1){2,}\s*$/;
  const MD_QUOTE = /^\s{0,3}>/;
  function mdFenceCloser(marker) {
    return new RegExp("^\\s*" + marker[0] + "{" + marker.length + ",}\\s*$");
  }

  function mdIsBlockStart(lines, i) {
    const line = lines[i];
    return MD_FENCE.test(line) || /^\s{0,3}#{1,6}\s+\S/.test(line)
      || MD_HR.test(line) || MD_QUOTE.test(line)
      || MD_LIST_ITEM.test(line) || mdIsTableStart(lines, i);
  }

  function mdBuildList(parent, items, depth) {
    const stack = [];
    items.forEach(function (it) {
      while (stack.length && it.indent < stack[stack.length - 1].indent) stack.pop();
      let top = stack[stack.length - 1];
      let host = null;
      if (top && it.indent === top.indent && it.ordered !== top.ordered) {
        host = top.host;
        stack.pop();
        top = null;
      } else if (!top || it.indent > top.indent) {
        host = top && top.lastLi ? top.lastLi : parent;
        top = null;
      }
      if (!top) {
        const list = common.createNode(host, it.ordered ? "ol" : "ul", null, "md-list");
        if (it.ordered && it.start > 1) list.setAttribute("start", String(it.start));
        top = { indent: it.indent, ordered: it.ordered, host: host, list: list, lastLi: null };
        stack.push(top);
      }
      const li = common.createNode(top.list, "li");
      const k = it.lines.findIndex(function (line, index) {
        return index > 0 && (MD_FENCE.test(line) || MD_QUOTE.test(line));
      });
      if (k > 0 && depth < MD_MAX_DEPTH) {
        mdInlineLines(li, it.lines.slice(0, k));
        const rest = it.lines.slice(k);
        const indents = rest.filter(function (l) { return l.trim(); }).map(function (l) { return l.match(/^(\s*)/)[1].length; });
        const cut = indents.length ? Math.min.apply(null, indents) : 0;
        mdBlocks(li, rest.map(function (l) { return l.slice(cut); }), depth + 1);
      } else {
        mdInlineLines(li, it.lines);
      }
      top.lastLi = li;
    });
  }

  function mdList(parent, lines, i, depth) {
    const items = [];
    let fence = null;
    while (i < lines.length) {
      const line = lines[i];
      if (fence) {
        items[items.length - 1].lines.push(line);
        if (fence.test(line)) fence = null;
        i++;
        continue;
      }
      const m = line.match(MD_LIST_ITEM);
      if (m) {
        const ordered = /\d/.test(m[2]);
        items.push({ indent: m[1].replace(/\t/g, "    ").length, ordered: ordered,
                     start: ordered ? parseInt(m[2], 10) : 0, lines: [m[3]] });
        i++;
      } else if (line.trim() && /^\s{2,}\S/.test(line) && items.length) {
        items[items.length - 1].lines.push(line);
        const fm = line.match(MD_FENCE);
        if (fm) fence = mdFenceCloser(fm[1]);
        i++;
      } else if (!line.trim()) {
        let j = i;
        while (j < lines.length && !lines[j].trim()) j++;
        if (j < lines.length && MD_LIST_ITEM.test(lines[j])) i = j; else break;
      } else {
        break;
      }
    }
    mdBuildList(parent, items, depth);
    return i;
  }

  function mdBlocks(parent, lines, depth) {
    let i = 0;
    while (i < lines.length) {
      const line = lines[i];
      if (!line.trim()) { i++; continue; }

      let m = line.match(MD_FENCE_LANGUAGE);
      if (m) {
        const closer = mdFenceCloser(m[1]);
        const body = [];
        i++;
        while (i < lines.length && !closer.test(lines[i])) body.push(lines[i++]);
        i++;
        const pre = common.createNode(parent, "pre", null, "md-pre");
        if (m[2]) pre.setAttribute("data-lang", m[2]);
        common.createNode(pre, "code", body.join("\n"));
        continue;
      }

      m = line.match(/^\s{0,3}(#{1,6})\s+(.+?)(?:\s+#+)?\s*$/);
      if (m) {
        mdInline(common.createNode(parent, "h" + m[1].length, null, "md-h"), m[2], 0);
        i++;
        continue;
      }

      if (MD_HR.test(line)) {
        common.createNode(parent, "hr", null, "md-hr");
        i++;
        continue;
      }

      if (MD_QUOTE.test(line)) {
        const inner = [];
        while (i < lines.length && MD_QUOTE.test(lines[i])) inner.push(lines[i++].replace(/^\s{0,3}>\s?/, ""));
        const quote = common.createNode(parent, "blockquote", null, "md-quote");
        if (depth < MD_MAX_DEPTH) mdBlocks(quote, inner, depth + 1); else mdInlineLines(quote, inner);
        continue;
      }

      if (mdIsTableStart(lines, i)) {
        const head = mdSplitRow(lines[i]);
        const aligns = mdTableAligns(lines[i + 1]);
        i += 2;
        const wrap = common.createNode(parent, "div", null, "md-table-wrap");
        const table = common.createNode(wrap, "table", null, "md-table");
        const headRow = common.createNode(common.createNode(table, "thead"), "tr");
        head.forEach(function (cell, c) {
          const th = common.createNode(headRow, "th");
          if (aligns[c]) th.style.textAlign = aligns[c];
          mdInline(th, cell, 0);
        });
        const tbody = common.createNode(table, "tbody");
        while (i < lines.length && lines[i].trim() && lines[i].indexOf("|") !== -1) {
          const tr = common.createNode(tbody, "tr");
          const cells = mdSplitRow(lines[i++]);
          for (let c = 0; c < head.length; c++) {
            const td = common.createNode(tr, "td");
            if (aligns[c]) td.style.textAlign = aligns[c];
            mdInline(td, cells[c] || "", 0);
          }
        }
        continue;
      }

      if (MD_LIST_ITEM.test(line)) {
        i = mdList(parent, lines, i, depth);
        continue;
      }

      const para = [line];
      i++;
      while (i < lines.length && lines[i].trim() && !mdIsBlockStart(lines, i)) para.push(lines[i++]);
      mdInlineLines(common.createNode(parent, "p", null, "md-p"), para);
    }
  }

  function renderMarkdownInto(container, source, options) {
    const text = String(source == null ? "" : source).replace(/\r\n?/g, "\n");
    const limit = options && options.maxChars || MD_MAX_CHARS;
    container.textContent = "";
    container.classList.remove(MD_PLAIN_CLASS);
    if (text.length > limit) {
      container.textContent = text;
      container.classList.add(MD_PLAIN_CLASS);
      return [];
    }
    mdCollected = []; mdBaseDir = options && options.baseDir || "";
    try {
      mdBlocks(container, text.split("\n"), 0);
      return mdCollected;
    } finally {
      mdCollected = null; mdBaseDir = "";
    }
  }

  function renderMarkdownInlineInto(container, source) {
    mdCollected = [];
    mdInline(container, String(source == null ? "" : source), 0);
    mdCollected = null;
  }

  common.renderMarkdownInlineInto = renderMarkdownInlineInto;
  common.renderMarkdownInto = renderMarkdownInto;
})();
