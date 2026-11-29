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
})();
