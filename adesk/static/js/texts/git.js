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

  texts.worktrees = {
    menu: "워크트리 만들기",
    dialogTitle: "워크트리 만들기",
    reuseTitle: "다음 작업에 다시 쓰기",
    source: "가져올 곳",
    sources: { local: "로컬 브랜치", worktree: "기존 워크트리 연결", remote: "원격 브랜치", github: "GitHub PR" },
    branch: "시작 브랜치",
    folder: "워크트리 브랜치",
    advanced: "고급 설정",
    choose: "선택하세요",
    noBranches: "로컬 브랜치가 없습니다. 가져올 곳을 바꾸거나 브랜치를 먼저 만드세요.",
    noTarget: "병합 대상이 없습니다. 다른 브랜치를 사용하는 폴더에서 여세요.",
    unavailable: "연결할 수 없는 워크트리와 이유",
    manualHint: "고급 설정에서 직접 입력할 수 있습니다.",
    invalidNumber: "PR 번호는 양의 정수로 입력하세요.",
    unknownBase: "PR 번호만으로는 PR 대상을 확인할 수 없습니다.",
    author: function (name) { return "작성자 · " + name; },
    linkAi: "연결하고 AI 작업 시작",
    remote: "원격",
    remoteBranch: "원격 브랜치",
    pull: "PR",
    pullNumber: "PR 번호 직접 입력",
    refInput: "원본 참조 직접 입력 (예: refs/merge-requests/3/head)",
    morePulls: "PR 더 불러오기",
    noRemote: "원격이 없어 고를 수 없습니다.",
    noGithub: "GitHub 원격이 없어 고를 수 없습니다.",
    emptyPulls: "열린 PR이 없습니다.",
    pullsFailed: function (reason) { return "PR 목록을 불러오지 못했습니다: " + reason; },
    emptyBranches: "원격 브랜치가 없습니다.",
    branchesFailed: function (reason) { return "원격 브랜치를 불러오지 못했습니다: " + reason; },
    emptyWorktrees: "연결할 수 있는 워크트리가 없습니다. 가져올 곳을 바꾸세요.",
    pullLabel: function (number, title, base) { return "#" + number + " " + title + " → " + base; },
    pullTitle: function (number, title) { return "PR #" + number + " " + title; },
    reasons: { current: "현재 폴더", hub: "공용 방 기준 폴더", missing: "폴더 없음", locked: "잠김", detached: "브랜치 없음",
      bare: "작업 폴더 없음", linked: "이미 연결됨" },
    target: "병합 대상 (내 브랜치)",
    targetLabel: function (branch, path) { return branch + " · " + path; },
    targetDiffers: function (base, mine) { return "PR 대상은 " + base + ", 병합 대상은 " + mine + "입니다."; },
    newBranch: "새 브랜치 이름",
    path: "작업 폴더",
    title: "방 이름",
    dependencies: "의존성 폴더 함께 쓰기",
    dependencyNote: "연결하면 패키지를 바꿀 때 두 폴더에 함께 반영됩니다.",
    dependencyReasons: { differs: "선언·잠금 파일이 달라 연결할 수 없음", not_ignored: "Git 무시 목록에 없어 연결할 수 없음",
      unknown: "비교할 수 없음", exists: "이미 있음", folder: "같은 이름의 폴더가 있음", tracked: "Git이 관리하는 경로",
      outside: "프로젝트 밖을 가리킴", unsupported: "이 컴퓨터에서 링크를 만들 수 없음" },
    summary: function (source, commit, subject, target) {
      return "시작 · " + source + " @ " + commit + " " + subject + "\n병합 대상 · " + target;
    },
    checking: "확인 중…",
    preparing: "시작 커밋 확인 중…",
    creating: "워크트리 만드는 중…",
    linking: "워크트리 연결하는 중…",
    reusing: "워크트리 다시 쓰는 중…",
    create: "만들기",
    link: "연결하기",
    reuse: "다시 쓰기",
    close: "닫기",
    changed: "고른 기준의 커밋이 바뀌었습니다. 새 커밋을 확인하고 다시 눌러 주세요.",
    branchRequired: "새 브랜치 이름을 입력하세요.",
    skipped: function (names) { return "연결하지 못한 의존성: " + names; },
    requestTitle: function (kind) { return "AI 워크트리 요청 · " + kind; },
    requestKinds: { new: "새 작업", linked: "기존 연결", remote: "원격 검토" },
    requestTask: "넘길 작업",
    requestFolder: "실행 폴더",
    requestChoose: "선택하기",
    requestCancel: "요청 취소",
    fetchOnly: "가져오기만",
    startAi: "만들고 AI 작업 시작",
    requestPhases: { cancelled: "요청을 취소했습니다.", expired: "요청이 만료되었습니다.", opened: "워크트리를 열었습니다.",
      started: "전용 방에서 작업을 시작했습니다.", starting: "워크트리를 만드는 중입니다." },
    requestFailed: function (error) { return "전용 방은 열었지만 작업을 시작하지 못했습니다: " + error; },
    openRoom: "전용 방 열기",
    panelTitle: function (branch) { return "워크트리 · " + branch; },
    panelPath: function (path) { return "작업 폴더: " + path; },
    panelTarget: function (branch, path) { return "내 브랜치: " + branch + " · " + path; },
    panelUnlinked: "연결이 해제되어 AI 실행이 막혀 있습니다. 기록은 읽을 수 있습니다.",
    pullMine: "내 브랜치에서 당겨오기",
    mergeMine: "내 브랜치에 병합",
    unlink: "연결 해제",
    relink: "다시 연결",
    cleanup: "정리",
    buttonHelp: {
      pull: "내 브랜치의 새 커밋을 워크트리에 병합합니다. 원격에 올리지 않습니다.",
      push: "워크트리의 새 커밋을 내 브랜치에 병합합니다. 원격에 올리지 않습니다.",
      reuse: "같은 폴더에서 다음 작업을 시작합니다. 시작할 커밋과 새 브랜치를 선택합니다.",
      unlink: "폴더와 브랜치를 남깁니다. 대화는 읽을 수 있습니다. 다시 연결할 때까지 AI 작업을 시작하거나 병합할 수 없습니다.",
      relink: "기존 폴더와 브랜치를 확인합니다. 연결되면 이전 방에서 AI 작업과 병합을 다시 할 수 있습니다.",
      cleanup: "대화를 본 프로젝트로 옮기고 작업 폴더 전체를 삭제합니다. 커밋하지 않은 변경도 사라집니다. 브랜치는 남습니다.",
      forget: "이 앱의 연결 기록만 지웁니다. 브랜치와 Git 등록은 남습니다."
    },
    mergeDisabled: {
      loading: "커밋 상태를 확인하는 중입니다.",
      error: "커밋 상태를 확인하지 못했습니다.",
      unavailable: "브랜치 상태를 확인할 수 없어 병합할 수 없습니다.",
      busy: "실행이나 커밋이 진행 중이라 병합할 수 없습니다.",
      dirty: "받는 폴더에 커밋하지 않은 변경이 있어 병합할 수 없습니다.",
      in_progress: "받는 폴더에 진행 중인 Git 작업이 있어 병합할 수 없습니다.",
      pull_no_commits: "내 브랜치의 커밋이 이미 워크트리에 반영되어 있습니다.",
      push_no_commits: "워크트리의 커밋이 이미 내 브랜치에 반영되어 있습니다."
    },
    localOnly: "로컬 병합입니다. 원격에는 올리지 않습니다.",
    mergePreview: function (sourceBranch, sourcePath, sourceCommit, subject, targetBranch, targetPath, targetCommit) {
      return "보낼 곳: " + sourceBranch + " (" + sourcePath + ") @ " + sourceCommit + " " + subject +
        "\n받을 곳: " + targetBranch + " (" + targetPath + ") @ " + targetCommit; },
    mergeContained: "이미 들어 있어 병합할 내용이 없습니다.",
    mergeConfirm: "\n\n로컬에서 병합할까요? 테스트와 푸시는 하지 않습니다.",
    mergeProblem: function (path) { return path + "에 커밋하지 않은 변경이나 진행 중인 병합이 있어 병합할 수 없습니다."; },
    mergeSourceFiles: function (count, files) {
      const extra = count > files.length ? " (외 " + (count - files.length) + "개)" : "";
      return "\n\n보낼 곳에 커밋하지 않은 변경 " + count + "개가 있습니다. 이 변경은 병합에 포함되지 않습니다:\n" + files.join("\n") + extra;
    },
    mergeDone: function (branch, commit) { return branch + "에 병합했습니다 (" + commit + "). 푸시는 하지 않았습니다."; },
    mergeCurrent: function (branch) { return branch + "에 이미 들어 있습니다."; },
    mergeConflict: function (branch) { return branch + "에 병합하다 충돌이 나서 되돌렸습니다. 충돌 파일:"; },
    unlinkConfirm: "연결만 해제합니다. 폴더와 브랜치는 그대로 남고 대화 기록은 읽을 수 있습니다. 다시 연결하기 전에는 AI 실행이 막힙니다.\n\n연결을 해제할까요?",
    cleanupPreview: function (path, branch, target) {
      return "지울 폴더: " + path + "\n남길 브랜치: " + branch + " · " + target + " (정리해도 브랜치는 지우지 않음)"; },
    cleanupUnmerged: function (branch) { return "\n아직 내 브랜치에 병합하지 않은 커밋은 " + branch + " 브랜치에 남습니다."; },
    cleanupRecords: function (path) { return "\n대화 기록은 " + path + "로 옮깁니다."; },
    cleanupDependencies: function (names) { return "\n의존성 링크만 지우고 원래 폴더는 남깁니다: " + names; },
    cleanupScope: function (modified, untracked, ignored, files, total) {
      const parts = [];
      if (modified) parts.push("미커밋 변경 " + modified + "개");
      if (untracked) parts.push("미추적 파일 " + untracked + "개");
      if (ignored) parts.push("Git 무시 파일 " + ignored + "개");
      if (!parts.length) return "";
      const extra = total > files.length ? "\n외 " + (total - files.length) + "개" : "";
      return "\n\n함께 삭제되는 항목(복구하기 어려움): " + parts.join(", ") +
        (files.length ? "\n" + files.join("\n") + extra : "");
    },
    cleanupChanged: "정리 대상이나 삭제 범위가 바뀌었습니다. 아래 내용을 다시 확인해 주세요.\n\n",
    cleanupPreserved: function (path) { return "대화를 원래 위치로 되돌리지 못해 여기에 보존했습니다: " + path; },
    cleanupConfirm: "\n\n정리할까요?",
    cleanupBlocked: function (reasons) { return "정리할 수 없습니다: " + reasons; },
    cleanupReasons: { mismatch: "연결 기록과 폴더·브랜치가 다름", unmerged: "아직 내 브랜치에 병합되지 않음",
      unavailable: "확인할 수 없음", files: "남은 파일이 있음", submodules: "하위 모듈이 있음", dirty: "커밋하지 않은 변경이 있음",
      protected: "지울 수 없는 경로", busy: "실행 중인 작업이 있음(중단하거나 끝난 뒤 다시 정리하세요)",
      dependencies: "의존성 링크를 안전하게 해제할 수 없음",
      records: "새 대화 기록이 생겨 정리하지 않았습니다" },
    cleanupLeftover: function (path, branch) {
      return "Git 등록이 이미 없는 폴더: " + path + "\n남길 브랜치: " + branch + "\n폴더는 지우지 않고 연결 기록만 정리합니다."; },
    cleanupPartial: function (path, records) {
      return "폴더 일부가 남았습니다. 연결 기록은 정리했습니다. 남은 폴더는 직접 확인하세요: " + path
        + (records ? "\n대화 기록 위치: " + records : ""); },
    missingTitle: "폴더를 찾지 못한 워크트리",
    missingEntry: function (branch, path) { return branch + " · " + path; },
    forget: "연결 기록 지우기",
    forgetLabel: function (branch, path) { return "연결 기록 지우기: " + branch + " · " + path; },
    forgetConfirm: function (path, branch) {
      return "워크트리 폴더를 찾지 못했습니다: " + path +
        "\n연결 기록을 지우면 그 폴더의 대화를 이 앱에서 볼 수 없게 됩니다." +
        "\n드라이브가 빠졌다면 연결한 뒤 다시 확인하세요." +
        "\n브랜치 " + branch + "는 남습니다.\n\n연결 기록을 지울까요?"; },
    forgetDone: function (path) { return path + " 연결 기록을 지웠습니다."; },
    madeBefore: function (branch, path) { return "앞서 만든 워크트리가 있고 지금 선택과 다릅니다: " + branch + " · " + path; },
    openMade: "앞서 만든 폴더 열기",
    makeNew: "새 이름으로 만들기",
    cleanupDone: function (path) { return path + " 정리를 마쳤습니다."; },
    reuseDone: function (previous, branch) { return previous + " 대신 " + branch + "로 다시 썼습니다."; },
    folderMissing: function (path) { return "워크트리 폴더가 없습니다: " + path; },
    unlinkedTip: function (path) { return "연결 해제된 워크트리: " + path; },
    roomTip: function (branch, path) { return branch + " 워크트리 · " + path; }
  };
})();
