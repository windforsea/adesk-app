(function () {
  "use strict";

  const { common, texts } = window.ADesk;

  const MD_MAX_CHARS = 300000;
  const MD_PLAIN_CLASS = "md-plain-text";
  const MD_MAX_DEPTH = 4;
  const MD_INLINE = /(`+)([\s\S]*?[^`])\1(?!`)|\*\*([\s\S]+?)\*\*|(?<![\w])__((?:(?!__)[\s\S])+?)__(?![\w])|~~([\s\S]+?)~~|\*([^\s*](?:[^*]*?[^\s*])?)\*|(?<![\w])_([^\s_][^_]*?)_(?![\w])|!\[([^\[\]\n]*)\]\((<[^>\n]+>|file:\/\/\/[^)\n]+|(?:[^\s()]+|\([^\s()]*\))+)\)|\[([^\[\]\n]+)\]\((<[^>\n]+>|file:\/\/\/[^)\n]+|(?:[^\s()]+|\([^\s()]*\))+)\)|(https?:\/\/[^\s<>()]+)/g;
  const MD_TABLE_SEP = /^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$/;
  const MD_LIST_ITEM = /^(\s*)([-*+]|\d{1,9}[.)])\s+(.*)$/;
  const MD_CODE_FILE_EXT = new Set(("md markdown txt json jsonl yaml yml toml ini conf xml html htm css scss "
    + "js mjs cjs jsx ts tsx vue svelte py pyi ipynb java kt c h cc cpp hpp cs go rs rb php swift dart lua sql sh ps1 bat "
    + "pdf doc docx ppt pptx xls xlsx csv tsv hwp hwpx rtf "
    + "png jpg jpeg webp gif svg bmp ico tif tiff psd mp4 webm mov avi mkv mp3 wav ogg m4a flac "
    + "zip 7z rar tar gz whl exe dll msi apk pt pth onnx h5 pkl npy npz safetensors ckpt parquet sqlite").split(" "));

  function mdPathTarget(raw) {
    if (typeof raw !== "string") return null;
    let p;
    try { p = decodeURIComponent(raw.trim().split("#")[0]).replace(/:\d+(-\d+|:\d+)?$/, ""); } catch (_) { return null; }
    if (/^file:/i.test(p)) {
      const local = p.match(/^file:\/\/(\/.*)$/i);
      if (!local) return null;
      p = /^\/[A-Za-z]:[\\/]/.test(local[1]) ? local[1].slice(1) : local[1];
    }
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
    if (!p || /[\\/]/.test(p)) return p;
    return MD_CODE_FILE_EXT.has(p.slice(p.lastIndexOf(".") + 1).toLowerCase()) ? p : null;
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

  function mdRelativeToBase(path) {
    if (!mdBaseDir || /^([A-Za-z]:)?[\\/]/.test(path)) return path;
    const parts = [];
    for (const part of (mdBaseDir + "/" + path).split(/[\\/]+/)) {
      if (!part || part === ".") continue;
      if (part === ".." && parts.length && parts[parts.length - 1] !== "..") parts.pop();
      else parts.push(part);
    }
    return parts.join("/") + (/[\\/]$/.test(path) ? "/" : "");
  }

  function mdUnwrapLink(raw) {
    const s = String(raw || "").trim();
    return s.startsWith("<") && s.endsWith(">") ? s.slice(1, -1).trim() : s;
  }

  function mdLinkAction(parent, el, linkUrl) {
    const url = mdUnwrapLink(linkUrl);
    if (/^https?:\/\//i.test(url) || /^localhost(?::\d+)?(?:[/?#]|$)/i.test(url)) {
      common.bindLinkAction(el, function () { openLink(url); }, url);
      common.createNode(parent, "span", " (" + url + ")", "md-url");
    } else {
      const linkPath = mdPathTarget(url);
      if (linkPath) mdAttachPathAction(el, mdRelativeToBase(linkPath));
    }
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

  function mdInline(parent, text, depth, inLink) {
    let last = 0;
    for (const m of String(text).matchAll(MD_INLINE)) {
      mdText(parent, text.slice(last, m.index));
      last = m.index + m[0].length;
      const nested = depth < MD_MAX_DEPTH;
      if (m[2] !== undefined) {
        const codeEl = common.createNode(parent, "code", m[2], "md-code");
        if (!inLink) {
          const codePath = mdCodePathTarget(m[2]);
          if (codePath) mdAttachPathAction(codeEl, codePath);
        }
      } else if (m[4] !== undefined && /^[A-Za-z0-9_]+$/.test(m[4])) {
        mdText(parent, m[0]);
      } else if (m[3] !== undefined || m[4] !== undefined) {
        const el = common.createNode(parent, "strong");
        if (nested) mdInline(el, m[3] !== undefined ? m[3] : m[4], depth + 1, inLink); else mdText(el, m[0]);
      } else if (m[5] !== undefined) {
        const el = common.createNode(parent, "del");
        if (nested) mdInline(el, m[5], depth + 1, inLink); else mdText(el, m[5]);
      } else if (m[6] !== undefined || m[7] !== undefined) {
        const el = common.createNode(parent, "em");
        if (nested) mdInline(el, m[6] !== undefined ? m[6] : m[7], depth + 1, inLink); else mdText(el, m[0]);
      } else if (m[9] !== undefined) {
        const el = common.createNode(parent, "span", null, "md-link");
        mdText(el, m[8] || m[9]);
        mdLinkAction(parent, el, m[9]);
      } else if (m[10] !== undefined) {
        const el = common.createNode(parent, "span", null, "md-link");
        if (nested) mdInline(el, m[10], depth + 1, true); else mdText(el, m[10]);
        mdLinkAction(parent, el, m[11]);
      } else if (m[12] !== undefined) {
        const bareUrl = m[12].replace(/[.,;:!?'"]+$/, "");
        if (inLink) {
          mdText(parent, m[12]);
        } else {
          const urlEl = common.createNode(parent, "span", bareUrl, "md-url");
          common.bindLinkAction(urlEl, function () { openLink(bareUrl); }, bareUrl);
          mdText(parent, m[12].slice(bareUrl.length));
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

  function mdIsBlockStart(lines, i) {
    const line = lines[i];
    return /^\s*(`{3,}|~{3,})/.test(line) || /^\s{0,3}#{1,6}\s+\S/.test(line)
      || /^\s{0,3}([-*_])(\s*\1){2,}\s*$/.test(line) || /^\s{0,3}>/.test(line)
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
      const hasSubBlock = it.lines.slice(1).some(function (l) {
        return /^\s*(`{3,}|~{3,})/.test(l) || /^\s{0,3}>/.test(l);
      });
      if (hasSubBlock && depth < MD_MAX_DEPTH) {
        const head = [it.lines[0]];
        let k = 1;
        while (k < it.lines.length && !/^\s*(`{3,}|~{3,})/.test(it.lines[k]) && !/^\s{0,3}>/.test(it.lines[k])) {
          head.push(it.lines[k++]);
        }
        mdInlineLines(li, head);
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
        const fm = line.match(/^\s*(`{3,}|~{3,})/);
        if (fm) fence = new RegExp("^\\s*" + (fm[1][0] === "`" ? "`" : "~") + "{" + fm[1].length + ",}\\s*$");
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

      let m = line.match(/^\s*(`{3,}|~{3,})\s*([\w+#.-]*)/);
      if (m) {
        const closer = new RegExp("^\\s*" + (m[1][0] === "`" ? "`" : "~") + "{" + m[1].length + ",}\\s*$");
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

      if (/^\s{0,3}([-*_])(\s*\1){2,}\s*$/.test(line)) {
        common.createNode(parent, "hr", null, "md-hr");
        i++;
        continue;
      }

      if (/^\s{0,3}>/.test(line)) {
        const inner = [];
        while (i < lines.length && /^\s{0,3}>/.test(lines[i])) inner.push(lines[i++].replace(/^\s{0,3}>\s?/, ""));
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
