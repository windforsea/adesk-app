(function () {
  "use strict";

  const { texts } = window.ADesk;

  texts.gitPush = {
    diverged: function (ahead, behind, notice) { return "↑" + ahead + " 로컬 커밋, ↓" + behind + " 원격 커밋: " + notice; },
    behind: function (count) { return "원격에 새 커밋 " + count + "개: 풀할 커밋 " + count + "개"; },
    ahead: function (newBranch, target, count) { return (newBranch ? "새 브랜치 " : "") + target + ": 푸시할 커밋 " + count + "개"; },
    upToDate: function (target) { return target + ": 푸시할 커밋 없음"; },
    locked: " · 승인 작업 실행 중",
    fetchFailed: " (원격 확인 실패)",
    uncommitted: function (count) { return " · 미 커밋 " + count + "파일"; },
    divergence: "로컬과 원격에 각각 새 커밋이 있어 병합 또는 리베이스가 필요합니다.",
    nothingToPull: "풀할 대상이 없습니다.",
    moreCommits: function (count) { return "  외 " + count + "개"; },
    newBranchIntro: function (branch, remote) { return "새 브랜치 " + branch + "를 " + remote + "에 처음 올리고 추적을 설정합니다.\n"; },
    commitCount: function (pulling, count) { return (pulling ? "가져올 커밋 " : "푸시할 커밋 ") + count + "개:\n"; },
    confirmPull: "\n\n풀할까요?",
    confirmPush: "\n\n원격 저장소로 푸시할까요?"
  };
})();
