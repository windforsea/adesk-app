(function () {
  "use strict";

  const { common, texts, plan } = window.ADesk;
  const TEXTS = texts.planFileTools;
  let generation = 0;
  function closesLinkedPlan(file) {
    if (!file || !file.proposal_id) return false;
    const proposals = (common.getCurrentState() || {}).proposals || [];
    const linked = proposals.find(function (item) { return item && item.id === file.proposal_id; });
    return Boolean(linked && !(plan.lifecycleClosed && plan.lifecycleClosed(linked)));
  }
  async function render(source) {
    const token = ++generation, context = common.roomScopeKey();
    const status = document.getElementById("plan-file-status");
    if (!status) return;
    const current = () => token === generation && context === common.roomScopeKey();
    const retain = document.getElementById("plan-file-retain");
    const remove = document.getElementById("btn-plan-file-delete");
    const notice = document.getElementById("plan-file-policy-status");
    if (retain) { retain.disabled = true; retain.checked = false; retain.onchange = null; }
    if (remove) { remove.disabled = true; remove.removeAttribute("data-tooltip"); remove.onclick = null; }
    if (notice) notice.textContent = "";
    status.textContent = source ? TEXTS.loading : "";
    status.removeAttribute("data-tooltip");
    if (!source) {
      status.textContent = "";
      return;
    }
    try {
      const result = await common.invokeBridge("list_plan_files", true, source.path || null);
      if (!current()) return;
      if (!result || !result.ok) throw new Error((result && result.error) || TEXTS.readFailed);
      const policy = source.kind === "proposal"
        ? (result.proposals || []).find(item => item.proposal_id === source.proposal_id)
        : (result.files || []).find(item => item.path === source.path);
      const file = source.kind === "file" ? policy
        : policy && (result.files || []).find(item => item.path === policy.path);
      const gitButton = document.getElementById("btn-git-push");
      const gitLabel = gitButton && !gitButton.hidden ? gitButton.textContent : "Git";
      status.textContent = !file ? TEXTS.noFile : result.git_error ? TEXTS.gitFailed
        : !result.git ? TEXTS.noGit : gitLabel + TEXTS.uncommitted(file.changed);
      status.setAttribute("data-tooltip", [file && file.path, result.git_error, file && file.error].filter(Boolean).join(" · "));
      if (!file || file.error) {
        if (notice && file) notice.textContent = file.error;
        return;
      }
      const hint = file.retain ? TEXTS.retainBlocked
        : file.can_delete ? "" : TEXTS.runningBlocked;
      if (notice) notice.textContent = hint;
      if (remove) { remove.disabled = !file.can_delete || !!file.retain; remove.setAttribute("data-tooltip", hint); }
      if (retain) { retain.checked = !!file.retain; retain.disabled = false; }
      async function changePolicy(deleting) {
        if (!current()) return;
        if (deleting && (!file.can_delete || file.retain)) return;
        const value = retain && retain.checked;
        if (retain) retain.disabled = true;
        if (remove) remove.disabled = true;
        if (deleting && !(await common.confirmDialog(TEXTS.deleteConfirm(file.path, status.textContent, closesLinkedPlan(file))))) {
          if (current()) {
            if (retain) retain.disabled = false;
            if (remove) remove.disabled = !file.can_delete || !!file.retain;
          }
          return;
        }
        if (!current()) return;
        try {
          const response = deleting
            ? await common.invokeBridge("delete_plan_file", file.path)
            : await common.invokeBridge("set_plan_file_policy", value, source);
          if (!response || !response.ok) throw new Error((response && response.error) || TEXTS.changeFailed);
          if (!current()) return;
          if (deleting) {
            await plan.planWorkspace.loadSources(null, []);
          } else await render(source);
        } catch (error) {
          if (!current()) return;
          await render(source);
          if (context !== common.roomScopeKey() || token + 1 !== generation) return;
          if (notice) notice.textContent = TEXTS.changeFailedPrefix + common.errorText(error);
        }
      }
      if (retain) retain.onchange = () => changePolicy(false);
      if (remove) remove.onclick = () => changePolicy(true);
    } catch (error) {
      if (current()) status.textContent = TEXTS.infoFailed + common.errorText(error);
    }
  }
  plan.planFileTools = { render: render };
})();
