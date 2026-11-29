(function () {
  "use strict";

  const { common, texts, web, chat } = window.ADesk;
  const TEXTS = texts.notices;

  function createSystemNotice(msg, state) {
    if (msg.system_notice === true && msg.purpose === "task_no_output") {
      const notice = document.createElement("div");
      notice.className = "system-notice message-progress task-no-output";
      notice.setAttribute("role", "status");
      notice.textContent = msg.text;
      return notice;
    }
    if (msg.system_notice === true && msg.purpose === "background_terminated") {
      const notice = document.createElement("div");
      notice.className = "system-notice background-terminated";
      notice.setAttribute("role", "status");
      notice.textContent = msg.text || "";
      return notice;
    }
    if (msg.system_notice === true && msg.purpose === "delegation_result") {
      const notice = document.createElement("div");
      notice.className = "system-notice delegation-result-notice";
      notice.setAttribute("role", "status");
      const items = Array.isArray(msg.delegation_results) ? msg.delegation_results : [];
      if (!items.length) {
        if (typeof common.renderMarkdownInto === "function") common.renderMarkdownInto(notice, msg.text || "");
        else notice.textContent = msg.text || "";
        return notice;
      }
      const title = document.createElement("div");
      title.className = "delegation-result-summary";
      const firstLine = String(msg.text || "").split("\n")[0].trim();
      title.textContent = firstLine || TEXTS.delegationDone(items.length);
      notice.appendChild(title);
      const rows = [];
      for (const item of items) {
        if (!item || typeof item !== "object") continue;
        const row = document.createElement("div");
        row.className = "delegation-result-item";
        const modelPart = item.model ? " (" + item.model + ")" : "";
        const label = item.class_label || item.class || "";
        const summaryPart = item.summary ? " · " + item.summary : "";
        const textSpan = document.createElement("span");
        textSpan.textContent = (item.id || "") + " · " + (item.cli || "") + modelPart + " · " + label + summaryPart;
        row.appendChild(textSpan);
        if (item.report_path) {
          common.createNode(row, "span", " · ");
          const link = common.createNode(row, "span", item.report_path, "md-link delegation-report-link");
          link.setAttribute("data-overflow-tooltip", item.report_path);
          common.bindLinkAction(link, () => {
            if (web.artifactPreview && typeof web.artifactPreview.open === "function") {
              web.artifactPreview.open(item.report_path);
            }
          });
        }
        rows.push(row);
      }
      const list = common.createCardList(rows);
      list.classList.add("delegation-result-list");
      notice.appendChild(list);
      return notice;
    }
    return null;
  }

  chat._messageSystemNotices = { createSystemNotice };
})();
