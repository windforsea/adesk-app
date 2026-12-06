(function () {
  "use strict";

  const { common, hub, texts } = window.ADesk;
  const t = texts.hub;
  const dialog = document.getElementById("hub-branch-dialog");
  const title = document.getElementById("hub-branch-title");
  const body = document.getElementById("hub-branch-body");
  const status = document.getElementById("hub-branch-status");
  let lastKey = null;
  let detailToken = 0;

  function message(text, error = false) {
    status.textContent = text;
    status.classList.toggle("is-error", error);
    status.hidden = !text;
  }

  function timeText(value) {
    const date = new Date(value);
    return Number.isNaN(date.getTime()) ? "" : date.toLocaleTimeString();
  }

  function detailList(heading, items, line) {
    const section = common.createNode(body, "section", null, "hub-detail-section");
    common.createNode(section, "h3", heading, "hub-detail-title");
    const list = common.createNode(section, "ul", null, "hub-detail-list");
    items.forEach(item => common.createNode(list, "li", line(item)));
    return section;
  }

  function renderDetail(result) {
    body.replaceChildren();
    if (result.status === "unpushed") {
      message(result.message || t.branchUnpushed);
      return;
    }
    message("");
    const commits = result.commits || [];
    const files = result.files || [];
    if (commits.length) detailList(t.commitCount(commits.length), commits, item => item.hash + " " + item.subject);
    else common.createNode(body, "p", t.noCommits, "text-empty");
    if (files.length) detailList(t.fileCount(files.length), files, item => item.status + " " + item.path);
  }

  async function openDetail(name, person) {
    const token = ++detailToken;
    title.textContent = t.detailTitle(name, person.branch.branch);
    body.replaceChildren();
    message(t.detailLoading);
    if (!dialog.open) dialog.showModal();
    try {
      const result = await common.invokeBridge("branch_detail", { pc_id: person.pc_id });
      if (token === detailToken && dialog.open) renderDetail(result);
    } catch (error) {
      if (token === detailToken && dialog.open) message(error.message || String(error), true);
    }
  }

  function closeDetail() {
    detailToken++;
    dialog.close();
  }

  function branchLine(row, branch, base) {
    const line = common.createNode(row, "div", null, "hub-person-branch");
    const name = common.createNode(line, "span", branch.branch, "hub-branch-name");
    name.setAttribute("data-tooltip", branch.branch);
    const counts = common.createNode(line, "span", "↑" + branch.ahead + " ↓" + branch.behind, "hub-branch-counts");
    counts.setAttribute("data-tooltip", t.aheadBehind(base, branch.ahead, branch.behind));
    if (branch.dirty > 0) common.createNode(line, "span", t.dirtyCount(branch.dirty), "hub-branch-flag is-dirty");
    if (branch.unpushed > 0) common.createNode(line, "span", t.unpushedCount(branch.unpushed), "hub-branch-flag is-unpushed");
    const last = common.createNode(row, "div", null, "hub-person-commit");
    const subject = common.createNode(last, "span", branch.subject, "hub-commit-subject");
    subject.setAttribute("data-tooltip", branch.head + " " + branch.subject);
    common.createNode(last, "span", t.computedAt(timeText(branch.at)), "hub-branch-time");
  }

  function personRow(list, state, room, person) {
    const name = common.hubDisplayName(state, room.id, person);
    const own = person.pc_id === (state.settings || {}).pc_id;
    const item = common.createNode(list, "li", null, "hub-person");
    const row = common.createNode(item, "button", null, "hub-person-row");
    row.type = "button";
    row.setAttribute("data-pc-id", person.pc_id);
    row.disabled = !person.branch;
    const head = common.createNode(row, "div", null, "hub-person-head");
    const dot = common.createNode(head, "span", null, "hub-person-dot " + (person.online ? "is-online" : "is-offline"));
    dot.setAttribute("data-tooltip", person.online ? t.online : t.offline);
    dot.setAttribute("aria-label", person.online ? t.online : t.offline);
    head.appendChild(common.createPersonAvatar(name));
    common.createNode(head, "span", own ? name + " (" + t.me + ")" : name, "hub-person-name");
    if ((person.running || []).length) {
      common.createNode(head, "span", t.runningAi(person.running.join(", ")), "hub-person-running");
    }
    if (person.branch) {
      branchLine(row, person.branch, room.hub.base);
      row.addEventListener("click", () => openDetail(name, person));
    } else {
      common.createNode(row, "div", t.branchPending, "hub-person-commit text-empty");
    }
  }

  function renderPanel(state) {
    const panel = document.getElementById("hub-panel");
    const st = state || {};
    const room = common.activeRoom(st);
    const shared = Boolean(room && room.hub);
    const live = shared ? common.hubLive(st, room.id) : {};
    const key = shared ? JSON.stringify([room.id, room.hub.base, live.connected === true, live.participants || [],
      (st.settings || {}).pc_id, common.workerName(st), t.panelTitle]) : "";
    if (key === lastKey) return;
    lastKey = key;
    panel.hidden = !shared;
    panel.replaceChildren();
    if (!shared) return;
    common.createNode(panel, "h3", t.panelTitle, "bb-layer-title");
    if (live.connected !== true) common.createNode(panel, "p", t.panelDisconnected, "hub-panel-note text-empty");
    const people = live.participants || [];
    if (!people.length) {
      if (live.connected === true) common.createNode(panel, "p", t.noParticipants, "hub-panel-note text-empty");
      return;
    }
    const list = common.createNode(panel, "ul", null, "hub-people");
    people.forEach(person => personRow(list, st, room, person));
  }

  document.getElementById("hub-branch-close").addEventListener("click", closeDetail);
  dialog.addEventListener("cancel", event => {
    event.preventDefault();
    closeDetail();
  });

  hub.renderPanel = renderPanel;
})();
