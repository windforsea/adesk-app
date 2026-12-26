(function () {
  "use strict";

  const { texts } = window.ADesk;

  texts.gitPush = {
    diverged: function (ahead, behind, notice) { return "↑" + ahead + " local commits, ↓" + behind + " remote commits: " + notice; },
    behind: function (count) { return count + " new remote commit(s): " + count + " commit(s) to pull"; },
    ahead: function (newBranch, target, count) { return (newBranch ? "New branch " : "") + target + ": " + count + " commit(s) to push"; },
    upToDate: function (target) { return target + ": nothing to push"; },
    locked: " · approved task running",
    fetchFailed: " (remote check failed)",
    uncommitted: function (count) { return " · " + count + " uncommitted file(s)"; },
    divergence: "Both local and remote have new commits. A merge or rebase is necessary.",
    nothingToPull: "Nothing to pull.",
    moreCommits: function (count) { return "  +" + count + " more"; },
    newBranchIntro: function (branch, remote) { return "Pushes the new branch " + branch + " to " + remote + " for the first time and sets tracking.\n"; },
    commitCount: function (pulling, count) { return (pulling ? "Commits to pull: " : "Commits to push: ") + count + "\n"; },
    confirmPull: "\n\nPull now?",
    confirmPush: "\n\nPush to the remote repository?"
  };

  texts.worktrees = {
    menu: "Create worktree",
    dialogTitle: "Create worktree",
    reuseTitle: "Reuse for the next work",
    source: "Get from",
    sources: { local: "Local branch", worktree: "Link existing worktree", remote: "Remote branch", github: "GitHub PR" },
    branch: "Start branch",
    folder: "Worktree branch",
    advanced: "Advanced settings",
    choose: "Select…",
    noBranches: "No local branches. Choose another source or create a branch first.",
    noTarget: "No merge target. Open a folder with another branch checked out.",
    unavailable: "Why some worktrees are unavailable",
    manualHint: "Use advanced settings to enter the source manually.",
    invalidNumber: "Enter a positive PR number.",
    unknownBase: "Cannot verify the PR target from its number alone.",
    author: function (name) { return "Author · " + name; },
    linkAi: "Link and start AI task",
    remote: "Remote",
    remoteBranch: "Remote branch",
    pull: "PR",
    pullNumber: "Enter PR number",
    refInput: "Enter source ref (for example refs/merge-requests/3/head)",
    morePulls: "Load more PRs",
    noRemote: "No remote, so this can't be chosen.",
    noGithub: "No GitHub remote, so this can't be chosen.",
    emptyPulls: "No open PRs.",
    pullsFailed: function (reason) { return "Couldn't load PRs: " + reason; },
    emptyBranches: "No remote branches.",
    branchesFailed: function (reason) { return "Couldn't load remote branches: " + reason; },
    emptyWorktrees: "No worktrees can be linked. Choose another source.",
    pullLabel: function (number, title, base) { return "#" + number + " " + title + " → " + base; },
    pullTitle: function (number, title) { return "PR #" + number + " " + title; },
    reasons: { current: "current folder", hub: "shared room base folder", missing: "folder missing", locked: "locked",
      detached: "no branch", bare: "no working folder", linked: "already linked" },
    target: "Merge into (my branch)",
    targetLabel: function (branch, path) { return branch + " · " + path; },
    targetDiffers: function (base, mine) { return "The PR targets " + base + ", and you merge into " + mine + "."; },
    newBranch: "New branch name",
    path: "Working folder",
    title: "Room name",
    dependencies: "Share dependency folders",
    dependencyNote: "When linked, package changes apply to both folders.",
    dependencyReasons: { differs: "declaration or lock files differ", not_ignored: "not in Git's ignore list",
      unknown: "can't compare", exists: "already there", folder: "a folder with that name exists",
      tracked: "path tracked by Git", outside: "points outside the project", unsupported: "links aren't supported here" },
    summary: function (source, commit, subject, target) {
      return "Start · " + source + " @ " + commit + " " + subject + "\nMerge into · " + target;
    },
    checking: "Checking…",
    preparing: "Checking the start commit…",
    creating: "Creating worktree…",
    linking: "Linking worktree…",
    reusing: "Reusing worktree…",
    create: "Create",
    link: "Link",
    reuse: "Reuse",
    close: "Close",
    changed: "The chosen source has a new commit. Check it and press again.",
    branchRequired: "Enter a new branch name.",
    skipped: function (names) { return "Dependencies not linked: " + names; },
    requestTitle: function (kind) { return "AI worktree request · " + kind; },
    requestKinds: { new: "new work", linked: "existing link", remote: "remote review" },
    requestTask: "Task to hand over",
    requestFolder: "Run folder",
    requestChoose: "Choose",
    requestCancel: "Cancel request",
    fetchOnly: "Get only",
    startAi: "Create and start AI work",
    requestPhases: { cancelled: "Request cancelled.", expired: "Request expired.", opened: "Worktree opened.",
      started: "Work started in its own room.", starting: "Creating the worktree." },
    requestFailed: function (error) { return "The room opened, but the work didn't start: " + error; },
    openRoom: "Open its room",
    panelTitle: function (branch) { return "Worktree · " + branch; },
    panelPath: function (path) { return "Working folder: " + path; },
    panelTarget: function (branch, path) { return "My branch: " + branch + " · " + path; },
    panelUnlinked: "Unlinked, so AI runs are blocked. The history can still be read.",
    pullMine: "Pull from my branch",
    mergeMine: "Merge into my branch",
    unlink: "Unlink",
    relink: "Link again",
    cleanup: "Clean up",
    buttonHelp: {
      pull: "Merges new commits from my branch into the worktree. Nothing is pushed.",
      push: "Merges new commits from the worktree into my branch. Nothing is pushed.",
      reuse: "Starts the next task in the same folder. Choose a start commit and a new branch.",
      unlink: "Keeps the folder and branch. Chat history stays readable. AI tasks and merges are blocked until linked again.",
      relink: "Checks the existing folder and branch. Once linked, AI tasks and merges work again in this room.",
      cleanup: "Moves chat history to the main project and deletes the entire working folder. Uncommitted changes are lost. Branches stay.",
      forget: "Removes only this app's link record. The branch and the Git registration are kept."
    },
    mergeDisabled: {
      loading: "Checking commit status.",
      error: "Could not check commit status.",
      unavailable: "Branch status could not be checked, so it cannot merge.",
      busy: "A task or commit is running, so it cannot merge.",
      dirty: "Target folder has uncommitted changes and cannot merge.",
      in_progress: "Target folder has a Git operation in progress and cannot merge.",
      pull_no_commits: "Commits from my branch are already in the worktree.",
      push_no_commits: "Commits from the worktree are already in my branch."
    },
    localOnly: "This is a local merge. Nothing is pushed.",
    mergePreview: function (sourceBranch, sourcePath, sourceCommit, subject, targetBranch, targetPath, targetCommit) {
      return "From: " + sourceBranch + " (" + sourcePath + ") @ " + sourceCommit + " " + subject +
        "\nInto: " + targetBranch + " (" + targetPath + ") @ " + targetCommit; },
    mergeContained: "Already included, so there's nothing to merge.",
    mergeConfirm: "\n\nMerge locally? No tests or push run.",
    mergeProblem: function (path) { return path + " has uncommitted changes or a merge in progress, so it can't merge."; },
    mergeSourceFiles: function (count, files) {
      const extra = count > files.length ? " (+" + (count - files.length) + " more)" : "";
      return "\n\nThe source has " + count + " uncommitted file(s). These changes will not be included in the merge:\n" + files.join("\n") + extra;
    },
    mergeDone: function (branch, commit) { return "Merged into " + branch + " (" + commit + "). Nothing was pushed."; },
    mergeCurrent: function (branch) { return branch + " already has it."; },
    mergeConflict: function (branch) { return "Merging into " + branch + " conflicted and was undone. Conflicting files:"; },
    unlinkConfirm: "This only unlinks. The folder and branch stay, and the history can still be read. AI runs are blocked until you link again.\n\nUnlink now?",
    cleanupPreview: function (path, branch, target) {
      return "Folder to remove: " + path + "\nBranches to keep: " + branch + " · " + target + " (cleanup does not remove branches)"; },
    cleanupUnmerged: function (branch) { return "\nCommits not merged into my branch stay in the " + branch + " branch."; },
    cleanupRecords: function (path) { return "\nChat history moves to " + path + "."; },
    cleanupDependencies: function (names) { return "\nOnly the dependency links go, and the original folders stay: " + names; },
    cleanupScope: function (modified, untracked, ignored, files, total) {
      const parts = [];
      if (modified) parts.push(modified + " uncommitted change(s)");
      if (untracked) parts.push(untracked + " untracked file(s)");
      if (ignored) parts.push(ignored + " Git-ignored file(s)");
      if (!parts.length) return "";
      const extra = total > files.length ? "\n+" + (total - files.length) + " more" : "";
      return "\n\nAlso deleted (hard to recover): " + parts.join(", ") +
        (files.length ? "\n" + files.join("\n") + extra : "");
    },
    cleanupChanged: "The cleanup target or deletion scope changed. Review the updated details below.\n\n",
    cleanupPreserved: function (path) { return "Could not restore chat history to the worktree, so it was kept at: " + path; },
    cleanupConfirm: "\n\nClean up now?",
    cleanupBlocked: function (reasons) { return "Can't clean up: " + reasons; },
    cleanupReasons: { mismatch: "link and folder or branch differ", unmerged: "not merged into my branch yet",
      unavailable: "can't check", files: "files remain", submodules: "has submodules", dirty: "uncommitted changes",
      protected: "path can't be removed", busy: "a task is running (stop it or wait until it finishes)",
      dependencies: "dependency links cannot be safely unlinked",
      records: "new chat history appeared, so cleanup stopped" },
    cleanupLeftover: function (path, branch) {
      return "Folder no longer registered in Git: " + path + "\nBranch to keep: " + branch + "\nThe folder is not deleted. Only the link record is removed."; },
    cleanupPartial: function (path, records) {
      return "Part of the folder remains. The link record was removed. Check the remaining folder yourself: " + path
        + (records ? "\nChat history is at: " + records : ""); },
    missingTitle: "Worktrees with a missing folder",
    missingEntry: function (branch, path) { return branch + " · " + path; },
    forget: "Remove link record",
    forgetLabel: function (branch, path) { return "Remove link record: " + branch + " · " + path; },
    forgetConfirm: function (path, branch) {
      return "The worktree folder was not found: " + path +
        "\nIf you remove the link record, you can no longer view that folder's chats in this app." +
        "\nIf a drive is disconnected, reconnect it and check again." +
        "\nBranch " + branch + " is kept.\n\nRemove the link record?"; },
    forgetDone: function (path) { return "Removed the link record for " + path + "."; },
    madeBefore: function (branch, path) { return "An earlier worktree differs from your current choice: " + branch + " · " + path; },
    openMade: "Open the earlier folder",
    makeNew: "Create with a new name",
    cleanupDone: function (path) { return "Cleaned up " + path + "."; },
    reuseDone: function (previous, branch) { return "Reused with " + branch + " in place of " + previous + "."; },
    folderMissing: function (path) { return "Worktree folder missing: " + path; },
    unlinkedTip: function (path) { return "Unlinked worktree: " + path; },
    roomTip: function (branch, path) { return branch + " worktree · " + path; }
  };
})();
