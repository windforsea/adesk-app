(function () {
  "use strict";

  const { texts } = window.ADesk;

  texts.gitPush = {
    diverged: function (ahead, behind, notice) { return "↑" + ahead + " 个本地提交，↓" + behind + " 个远程提交：" + notice; },
    behind: function (count) { return "远程有 " + count + " 个新提交：待拉取 " + count + " 个提交"; },
    ahead: function (newBranch, target, count) { return (newBranch ? "新分支 " : "") + target + "：待推送 " + count + " 个提交"; },
    upToDate: function (target) { return target + "：无待推送提交"; },
    locked: " · 正在运行已批准任务",
    fetchFailed: "（远程检查失败）",
    uncommitted: function (count) { return " · 未提交 " + count + " 个文件"; },
    divergence: "本地和远程各有新提交，需要合并或变基。",
    nothingToPull: "没有可拉取的内容。",
    moreCommits: function (count) { return "  另有 " + count + " 个"; },
    newBranchIntro: function (branch, remote) { return "首次将新分支 " + branch + " 推送到 " + remote + " 并设置跟踪。\n"; },
    commitCount: function (pulling, count) { return (pulling ? "待拉取提交 " : "待推送提交 ") + count + " 个：\n"; },
    confirmPull: "\n\n确定拉取吗？",
    confirmPush: "\n\n确定推送到远程仓库吗？"
  };

  texts.worktrees = {
    menu: "创建工作树",
    dialogTitle: "创建工作树",
    reuseTitle: "用于下一项任务",
    source: "来源",
    sources: { local: "本地分支", worktree: "连接现有工作树", remote: "远程分支", github: "GitHub PR" },
    branch: "起始分支",
    folder: "工作树分支",
    advanced: "高级设置",
    choose: "请选择",
    noBranches: "没有本地分支。请更换来源或先创建分支。",
    noTarget: "没有合并目标。请在检出了其他分支的文件夹中打开。",
    unavailable: "无法连接的工作树及原因",
    manualHint: "可在高级设置中手动输入。",
    invalidNumber: "PR 编号请输入正整数。",
    unknownBase: "仅凭 PR 编号无法确认 PR 目标分支。",
    author: function (name) { return "作者 · " + name; },
    linkAi: "连接并开始 AI 任务",
    remote: "远程",
    remoteBranch: "远程分支",
    pull: "PR",
    pullNumber: "手动输入 PR 编号",
    refInput: "手动输入源引用（例如：refs/merge-requests/3/head）",
    morePulls: "加载更多 PR",
    noRemote: "没有远程仓库，无法选择。",
    noGithub: "没有 GitHub 远程仓库，无法选择。",
    emptyPulls: "没有打开的 PR。",
    pullsFailed: function (reason) { return "加载 PR 列表失败：" + reason; },
    emptyBranches: "没有远程分支。",
    branchesFailed: function (reason) { return "加载远程分支失败：" + reason; },
    emptyWorktrees: "没有可连接的工作树。请更换来源。",
    pullLabel: function (number, title, base) { return "#" + number + " " + title + " → " + base; },
    pullTitle: function (number, title) { return "PR #" + number + " " + title; },
    reasons: { current: "当前文件夹", hub: "共享房间基准文件夹", missing: "文件夹缺失", locked: "已锁定", detached: "无分支",
      bare: "无工作文件夹", linked: "已连接" },
    target: "合并目标（我的分支）",
    targetLabel: function (branch, path) { return branch + " · " + path; },
    targetDiffers: function (base, mine) { return "PR 目标分支为 " + base + "，合并目标为 " + mine + "。"; },
    newBranch: "新分支名称",
    path: "工作文件夹",
    title: "房间名称",
    dependencies: "共享依赖文件夹",
    dependencyNote: "连接后，更改依赖包会同时影响两个文件夹。",
    dependencyReasons: { differs: "声明或锁文件不同，无法连接", not_ignored: "不在 Git 忽略列表中，无法连接",
      unknown: "无法比较", exists: "已存在", folder: "存在同名文件夹", tracked: "Git 跟踪的路径",
      outside: "指向项目外部", unsupported: "此电脑不支持创建链接" },
    summary: function (source, commit, subject, target) {
      return "起始 · " + source + " @ " + commit + " " + subject + "\n合并目标 · " + target;
    },
    checking: "检查中…",
    preparing: "正在确认起始提交…",
    creating: "正在创建工作树…",
    linking: "正在连接工作树…",
    reusing: "正在重用工作树…",
    create: "创建",
    link: "连接",
    reuse: "重用",
    close: "关闭",
    changed: "所选基准的提交已变更。请确认新提交后重试。",
    branchRequired: "请输入新分支名称。",
    skipped: function (names) { return "未能连接的依赖：" + names; },
    requestTitle: function (kind) { return "AI 工作树请求 · " + kind; },
    requestKinds: { new: "新任务", linked: "现有连接", remote: "远程审查" },
    requestTask: "要移交的任务",
    requestFolder: "运行文件夹",
    requestChoose: "选择",
    requestCancel: "取消请求",
    fetchOnly: "仅获取",
    startAi: "创建并开始 AI 任务",
    requestPhases: { cancelled: "已取消请求。", expired: "请求已过期。", opened: "已打开工作树。",
      started: "已在专用房间开始任务。", starting: "正在创建工作树。" },
    requestFailed: function (error) { return "已打开专用房间，但启动任务失败：" + error; },
    openRoom: "打开专用房间",
    panelTitle: function (branch) { return "工作树 · " + branch; },
    panelPath: function (path) { return "工作文件夹：" + path; },
    panelTarget: function (branch, path) { return "我的分支：" + branch + " · " + path; },
    panelUnlinked: "已断开连接，AI 运行已阻止。仍可查阅记录。",
    pullMine: "从我的分支拉取",
    mergeMine: "合并到我的分支",
    unlink: "断开连接",
    relink: "重新连接",
    cleanup: "清理",
    buttonHelp: {
      pull: "将我的分支的新提交合并到工作树。不会推送到远程。",
      push: "将工作树的新提交合并到我的分支。不会推送到远程。",
      reuse: "在同一文件夹开始下一项任务。可选择起始提交和新分支。",
      unlink: "保留文件夹和分支，对话仍可阅读。重新连接前无法启动 AI 任务或合并。",
      relink: "检查现有文件夹和分支。连接后即可在原房间继续 AI 任务和合并。",
      cleanup: "将对话移至主项目并删除整个工作文件夹。未提交的更改也会丢失，分支会保留。",
      forget: "仅删除本应用的连接记录。分支和 Git 注册会保留。"
    },
    mergeDisabled: {
      loading: "正在检查提交状态。",
      error: "未能检查提交状态。",
      unavailable: "无法确认分支状态，无法合并。",
      busy: "正在运行任务或提交，无法合并。",
      dirty: "目标文件夹有未提交的更改，无法合并。",
      in_progress: "目标文件夹有正在进行的 Git 操作，无法合并。",
      pull_no_commits: "我的分支的提交已包含在工作树中。",
      push_no_commits: "工作树的提交已包含在我的分支中。"
    },
    localOnly: "这是本地合并，不会推送到远程。",
    mergePreview: function (sourceBranch, sourcePath, sourceCommit, subject, targetBranch, targetPath, targetCommit) {
      return "来源：" + sourceBranch + "（" + sourcePath + "）@ " + sourceCommit + " " + subject +
        "\n目标：" + targetBranch + "（" + targetPath + "）@ " + targetCommit; },
    mergeContained: "已包含，没有可合并的内容。",
    mergeConfirm: "\n\n确定在本地合并吗？不会执行测试或推送。",
    mergeProblem: function (path) { return path + " 存在未提交的更改或正在进行的合并，无法合并。"; },
    mergeSourceFiles: function (count, files) {
      const extra = count > files.length ? "（另有 " + (count - files.length) + " 个）" : "";
      return "\n\n来源存在 " + count + " 个未提交的文件。这些更改不会包含在合并中：\n" + files.join("\n") + extra;
    },
    mergeDone: function (branch, commit) { return "已合并到 " + branch + "（" + commit + "）。未执行推送。"; },
    mergeCurrent: function (branch) { return branch + " 已包含这些更改。"; },
    mergeConflict: function (branch) { return "合并到 " + branch + " 时发生冲突并已回滚。冲突文件："; },
    unlinkConfirm: "仅断开连接。文件夹和分支会保留，对话记录仍可阅读。重新连接前会阻止 AI 运行。\n\n确定断开连接吗？",
    cleanupPreview: function (path, branch, target) {
      return "待删除文件夹：" + path + "\n保留分支：" + branch + " · " + target + "（清理不会删除分支）"; },
    cleanupUnmerged: function (branch) { return "\n尚未合并到我的分支的提交会保留在 " + branch + " 分支中。"; },
    cleanupRecords: function (path) { return "\n对话记录将移至 " + path + "。"; },
    cleanupDependencies: function (names) { return "\n仅删除依赖链接并保留原文件夹：" + names; },
    cleanupScope: function (modified, untracked, ignored, files, total) {
      const parts = [];
      if (modified) parts.push("未提交更改 " + modified + " 个");
      if (untracked) parts.push("未跟踪文件 " + untracked + " 个");
      if (ignored) parts.push("Git 忽略文件 " + ignored + " 个");
      if (!parts.length) return "";
      const extra = total > files.length ? "\n另有 " + (total - files.length) + " 个" : "";
      return "\n\n一并删除的项目（难以恢复）：" + parts.join("、") +
        (files.length ? "\n" + files.join("\n") + extra : "");
    },
    cleanupChanged: "清理目标或删除范围已变更。请重新确认以下内容。\n\n",
    cleanupPreserved: function (path) { return "未能将对话移回原位置，已保留在此处：" + path; },
    cleanupConfirm: "\n\n确定清理吗？",
    cleanupBlocked: function (reasons) { return "无法清理：" + reasons; },
    cleanupReasons: { mismatch: "连接记录与文件夹或分支不一致", unmerged: "尚未合并到我的分支",
      unavailable: "无法确认", files: "仍有剩余文件", submodules: "存在子模块", dirty: "存在未提交的更改",
      protected: "无法删除的路径", busy: "有正在运行的任务（请停止或等待结束后再清理）",
      dependencies: "无法安全解除依赖链接",
      records: "检测到新的对话记录，未执行清理" },
    cleanupLeftover: function (path, branch) {
      return "Git 中已无注册的文件夹：" + path + "\n保留分支：" + branch + "\n不会删除文件夹，仅清理连接记录。"; },
    cleanupPartial: function (path, records) {
      return "仍有部分文件夹残留。连接记录已清理，请手动检查剩余文件夹：" + path
        + (records ? "\n对话记录位置：" + records : ""); },
    missingTitle: "找不到文件夹的工作树",
    missingEntry: function (branch, path) { return branch + " · " + path; },
    forget: "删除连接记录",
    forgetLabel: function (branch, path) { return "删除连接记录：" + branch + " · " + path; },
    forgetConfirm: function (path, branch) {
      return "找不到工作树文件夹：" + path +
        "\n删除连接记录后，将无法在本应用中查看该文件夹的对话。" +
        "\n如果驱动器已断开，请重新连接后再检查。" +
        "\n分支 " + branch + " 会保留。\n\n确定删除连接记录吗？"; },
    forgetDone: function (path) { return "已删除 " + path + " 的连接记录。"; },
    madeBefore: function (branch, path) { return "存在先前创建的工作树，且与当前选择不同：" + branch + " · " + path; },
    openMade: "打开先前创建的文件夹",
    makeNew: "使用新名称创建",
    cleanupDone: function (path) { return "已完成 " + path + " 的清理。"; },
    reuseDone: function (previous, branch) { return "已用 " + branch + " 替代 " + previous + " 并重用。"; },
    folderMissing: function (path) { return "工作树文件夹不存在：" + path; },
    unlinkedTip: function (path) { return "已断开连接的工作树：" + path; },
    roomTip: function (branch, path) { return branch + " 工作树 · " + path; }
  };
})();
