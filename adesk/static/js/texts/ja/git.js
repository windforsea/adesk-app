(function () {
  "use strict";

  const { texts } = window.ADesk;

  texts.gitPush = {
    diverged: function (ahead, behind, notice) { return "↑" + ahead + " ローカルコミット, ↓" + behind + " リモートコミット: " + notice; },
    behind: function (count) { return "リモートに新しいコミット " + count + "件: プルするコミット " + count + "件"; },
    ahead: function (newBranch, target, count) { return (newBranch ? "新規ブランチ " : "") + target + ": プッシュするコミット " + count + "件"; },
    upToDate: function (target) { return target + ": プッシュするコミットなし"; },
    locked: " · 承認作業を実行中",
    fetchFailed: " (リモート確認失敗)",
    uncommitted: function (count) { return " · 未コミット " + count + "ファイル"; },
    divergence: "ローカルとリモートの両方に新しいコミットがあるため、マージまたはリベースが必要です。",
    nothingToPull: "プルする対象はありません。",
    moreCommits: function (count) { return "  ほか " + count + "件"; },
    newBranchIntro: function (branch, remote) { return "新規ブランチ " + branch + " を " + remote + " に初めてプッシュし、追跡を設定します。\n"; },
    commitCount: function (pulling, count) { return (pulling ? "取得するコミット " : "プッシュするコミット ") + count + "件:\n"; },
    confirmPull: "\n\nプルしますか？",
    confirmPush: "\n\nリモートリポジトリにプッシュしますか？"
  };

  texts.worktrees = {
    menu: "ワークツリーを作成",
    dialogTitle: "ワークツリーを作成",
    reuseTitle: "次の作業で再利用",
    source: "取得元",
    sources: { local: "ローカルブランチ", worktree: "既存ワークツリーを接続", remote: "リモートブランチ", github: "GitHub PR" },
    branch: "開始ブランチ",
    folder: "ワークツリーブランチ",
    advanced: "詳細設定",
    choose: "選択してください",
    noBranches: "ローカルブランチがありません。取得元を変えるか、先にブランチを作成してください。",
    noTarget: "マージ先がありません。別のブランチを使用しているフォルダーで開いてください。",
    unavailable: "接続できないワークツリーと理由",
    manualHint: "詳細設定で直接入力できます。",
    invalidNumber: "PR番号は正の整数で入力してください。",
    unknownBase: "PR番号だけではPRの宛先を確認できません。",
    author: function (name) { return "作成者 · " + name; },
    linkAi: "接続してAI作業を開始",
    remote: "リモート",
    remoteBranch: "リモートブランチ",
    pull: "PR",
    pullNumber: "PR番号を直接入力",
    refInput: "元参照を直接入力（例: refs/merge-requests/3/head）",
    morePulls: "PRをさらに読み込む",
    noRemote: "リモートがないため選択できません。",
    noGithub: "GitHubリモートがないため選択できません。",
    emptyPulls: "開いているPRはありません。",
    pullsFailed: function (reason) { return "PR一覧を読み込めませんでした: " + reason; },
    emptyBranches: "リモートブランチはありません。",
    branchesFailed: function (reason) { return "リモートブランチを読み込めませんでした: " + reason; },
    emptyWorktrees: "接続できるワークツリーがありません。取得元を変更してください。",
    pullLabel: function (number, title, base) { return "#" + number + " " + title + " → " + base; },
    pullTitle: function (number, title) { return "PR #" + number + " " + title; },
    reasons: { current: "現在のフォルダー", hub: "共有ルーム基準フォルダー", missing: "フォルダーなし", locked: "ロック中", detached: "ブランチなし",
      bare: "作業フォルダーなし", linked: "接続済み" },
    target: "マージ先（自分のブランチ）",
    targetLabel: function (branch, path) { return branch + " · " + path; },
    targetDiffers: function (base, mine) { return "PRの宛先は " + base + "、マージ先は " + mine + " です。"; },
    newBranch: "新しいブランチ名",
    path: "作業フォルダー",
    title: "ルーム名",
    dependencies: "依存関係フォルダーを共有",
    dependencyNote: "接続するとパッケージの変更が両方のフォルダーに反映されます。",
    dependencyReasons: { differs: "宣言・ロックファイルが異なり接続できません", not_ignored: "Git無視一覧にないため接続できません",
      unknown: "比較できません", exists: "すでに存在します", folder: "同じ名前のフォルダーがあります", tracked: "Git管理下のパスです",
      outside: "プロジェクト外を指しています", unsupported: "このコンピューターではリンクを作成できません" },
    summary: function (source, commit, subject, target) {
      return "開始 · " + source + " @ " + commit + " " + subject + "\nマージ先 · " + target;
    },
    checking: "確認中…",
    preparing: "開始コミット確認中…",
    creating: "ワークツリー作成中…",
    linking: "ワークツリー接続中…",
    reusing: "ワークツリー再利用中…",
    create: "作成",
    link: "接続",
    reuse: "再利用",
    close: "閉じる",
    changed: "選択した基準のコミットが変更されました。新しいコミットを確認してからもう一度押してください。",
    branchRequired: "新しいブランチ名を入力してください。",
    skipped: function (names) { return "接続できなかった依存関係: " + names; },
    requestTitle: function (kind) { return "AIワークツリーリクエスト · " + kind; },
    requestKinds: { new: "新規作業", linked: "既存接続", remote: "リモートレビュー" },
    requestTask: "引き継ぐ作業",
    requestFolder: "実行フォルダー",
    requestChoose: "選択",
    requestCancel: "リクエスト取り消し",
    fetchOnly: "取得のみ",
    startAi: "作成してAI作業を開始",
    requestPhases: { cancelled: "リクエストを取り消しました。", expired: "リクエストの期限が切れました。", opened: "ワークツリーを開きました。",
      started: "専用ルームで作業を開始しました。", starting: "ワークツリーを作成しています。" },
    requestFailed: function (error) { return "専用ルームは開きましたが、作業を開始できませんでした: " + error; },
    openRoom: "専用ルームを開く",
    panelTitle: function (branch) { return "ワークツリー · " + branch; },
    panelPath: function (path) { return "作業フォルダー: " + path; },
    panelTarget: function (branch, path) { return "自分のブランチ: " + branch + " · " + path; },
    panelUnlinked: "接続が解除されているためAI実行がブロックされています。記録は読めます。",
    pullMine: "自分のブランチからプル",
    mergeMine: "自分のブランチにマージ",
    unlink: "接続解除",
    relink: "再接続",
    cleanup: "整理",
    buttonHelp: {
      pull: "自分のブランチの新しいコミットをワークツリーにマージします。リモートにはプッシュしません。",
      push: "ワークツリーの新しいコミットを自分のブランチにマージします。リモートにはプッシュしません。",
      reuse: "同じフォルダーで次の作業を開始します。開始コミットと新しいブランチを選択します。",
      unlink: "フォルダーとブランチを残します。チャットは読めます。再接続するまでAI作業の開始やマージはできません。",
      relink: "既存のフォルダーとブランチを確認します。接続されると以前のルームでAI作業とマージを再開できます。",
      cleanup: "チャットを本プロジェクトへ移動し、作業フォルダー全体を削除します。未コミットの変更も失われます。ブランチは残ります。",
      forget: "このアプリの接続記録のみ削除します。ブランチとGit登録は残ります。"
    },
    mergeDisabled: {
      loading: "コミット状態を確認しています。",
      error: "コミット状態を確認できませんでした。",
      unavailable: "ブランチ状態を確認できないためマージできません。",
      busy: "実行またはコミットが進行中のためマージできません。",
      dirty: "受け取り側フォルダーに未コミットの変更があるためマージできません。",
      in_progress: "受け取り側フォルダーに進行中のGit作業があるためマージできません。",
      pull_no_commits: "自分のブランチのコミットはすでにワークツリーに反映されています。",
      push_no_commits: "ワークツリーのコミットはすでに自分のブランチに反映されています。"
    },
    localOnly: "ローカルマージです。リモートにはプッシュしません。",
    mergePreview: function (sourceBranch, sourcePath, sourceCommit, subject, targetBranch, targetPath, targetCommit) {
      return "送信元: " + sourceBranch + " (" + sourcePath + ") @ " + sourceCommit + " " + subject +
        "\nマージ先: " + targetBranch + " (" + targetPath + ") @ " + targetCommit; },
    mergeContained: "すでに含まれているためマージする内容はありません。",
    mergeConfirm: "\n\nローカルでマージしますか？テストとプッシュは行いません。",
    mergeProblem: function (path) { return path + " に未コミットの変更または進行中のマージがあるためマージできません。"; },
    mergeSourceFiles: function (count, files) {
      const extra = count > files.length ? " (ほか " + (count - files.length) + "件)" : "";
      return "\n\n送信元に未コミットの変更が " + count + "件あります。これらの変更はマージに含まれません:\n" + files.join("\n") + extra;
    },
    mergeDone: function (branch, commit) { return branch + " にマージしました (" + commit + ")。プッシュはしていません。"; },
    mergeCurrent: function (branch) { return branch + " にすでに含まれています。"; },
    mergeConflict: function (branch) { return branch + " へのマージ中に競合が発生したため元に戻しました。競合ファイル:"; },
    unlinkConfirm: "接続のみ解除します。フォルダーとブランチはそのまま残り、チャット記録は読めます。再接続する前はAI実行がブロックされます。\n\n接続を解除しますか？",
    cleanupPreview: function (path, branch, target) {
      return "削除するフォルダー: " + path + "\n残すブランチ: " + branch + " · " + target + "（整理してもブランチは削除しません）"; },
    cleanupUnmerged: function (branch) { return "\n自分のブランチにまだマージしていないコミットは " + branch + " ブランチに残ります。"; },
    cleanupRecords: function (path) { return "\nチャット記録は " + path + " へ移動します。"; },
    cleanupDependencies: function (names) { return "\n依存関係リンクのみ削除し、元のフォルダーは残します: " + names; },
    cleanupScope: function (modified, untracked, ignored, files, total) {
      const parts = [];
      if (modified) parts.push("未コミット変更 " + modified + "件");
      if (untracked) parts.push("未追跡ファイル " + untracked + "件");
      if (ignored) parts.push("Git無視ファイル " + ignored + "件");
      if (!parts.length) return "";
      const extra = total > files.length ? "\nほか " + (total - files.length) + "件" : "";
      return "\n\n同時に削除される項目（復旧が困難です）: " + parts.join("、") +
        (files.length ? "\n" + files.join("\n") + extra : "");
    },
    cleanupChanged: "整理対象または削除範囲が変更されました。以下の内容を再確認してください。\n\n",
    cleanupPreserved: function (path) { return "チャットを元の位置に戻せなかったため、ここに保持しました: " + path; },
    cleanupConfirm: "\n\n整理しますか？",
    cleanupBlocked: function (reasons) { return "整理できません: " + reasons; },
    cleanupReasons: { mismatch: "接続記録とフォルダー・ブランチが異なる", unmerged: "まだ自分のブランチにマージされていない",
      unavailable: "確認できません", files: "残存ファイルがあります", submodules: "サブモジュールがあります", dirty: "未コミットの変更があります",
      protected: "削除できないパスです", busy: "実行中の作業があります（中断または終了後に整理してください）",
      dependencies: "依存関係リンクを安全に解除できません",
      records: "新しいチャット記録が発生したため整理しませんでした" },
    cleanupLeftover: function (path, branch) {
      return "Git登録がすでにないフォルダー: " + path + "\n残すブランチ: " + branch + "\nフォルダーは削除せず、接続記録のみ整理します。"; },
    cleanupPartial: function (path, records) {
      return "フォルダーの一部が残りました。接続記録は整理しました。残ったフォルダーは直接確認してください: " + path
        + (records ? "\nチャット記録の場所: " + records : ""); },
    missingTitle: "フォルダーが見つからないワークツリー",
    missingEntry: function (branch, path) { return branch + " · " + path; },
    forget: "接続記録を削除",
    forgetLabel: function (branch, path) { return "接続記録を削除: " + branch + " · " + path; },
    forgetConfirm: function (path, branch) {
      return "ワークツリーフォルダーが見つかりませんでした: " + path +
        "\n接続記録を削除すると、そのフォルダーのチャットをこのアプリで見られなくなります。" +
        "\nドライブが外れている場合は接続してから再確認してください。" +
        "\nブランチ " + branch + " は残ります。\n\n接続記録を削除しますか？"; },
    forgetDone: function (path) { return path + " の接続記録を削除しました。"; },
    madeBefore: function (branch, path) { return "以前作成したワークツリーがあり、現在の選択と異なります: " + branch + " · " + path; },
    openMade: "以前作成したフォルダーを開く",
    makeNew: "新しい名前で作成",
    cleanupDone: function (path) { return path + " の整理を完了しました。"; },
    reuseDone: function (previous, branch) { return previous + " の代わりに " + branch + " で再利用しました。"; },
    folderMissing: function (path) { return "ワークツリーフォルダーがありません: " + path; },
    unlinkedTip: function (path) { return "接続解除されたワークツリー: " + path; },
    roomTip: function (branch, path) { return branch + " ワークツリー · " + path; }
  };
})();
