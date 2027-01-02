(function () {
  "use strict";

  const { texts } = window.ADesk;

  texts.resultCards = {
    stepUsagePending: "AIの使用量を確認しています。確認が終わると実行者を選択できます。",
    resultAction: "結果確認",
    planChangedReason: "承認後に計画書が変更されました",
    gitWarning: "Git警告: ",
    stoppedStatus: "実行中断 · ",
    checkStates: { passed: "通過報告", failed: "失敗報告", notRun: "未実行" },
    preexistingWarning: "既存の失敗警告: ",
    relayFailed: "中継失敗: ",
    relaySwitch: "中継AIを変更",
    relaySwitchTitle: "中継AIを変更",
    relaySwitchHint: "新しく中継を任せるAIとモデル、思考レベルを選んでください。",
    relaySwitchConfirm: "変更して再中継",
    relaySwitchEmpty: "変更できるインストール済みのAI候補がありません。",
    relayResetAt: function (time) { return " · リセット: " + time; },
    relayResetUnknown: " · リセット時刻未確認",
    stepIncomplete: function (numbers) { return "ステップ " + numbers.join("·") + " 未完了 · "; },
    stepReportHint: "ステップ報告を確認してください。",
    progressReportError: " · 進捗報告エラー: ",
    nextStep: function (number) { return "次のステップ " + number + " · "; },
    nextWave: function (numbers) { return "次のステップ " + numbers + " を同時実行"; },
    chooseSteps: "実行するステップを選んでください",
    proceed: "次のステップを実行",
    chooseExecutor: "実行者を選択",
    redo: "やり直し",
    forceAccept: "強制受け入れ",
    accept: "計画を受け入れ",
    relayCheckingRejection: "中継AIが拒否理由を確認中",
    relayOrganizing: "中継AIが質問を確認中",
    commitFailedDone: "完了 · コミット失敗",
    incompleteResult: "未完了の結果",
    answered: "回答配信済み",
    autoProcessing: "自動処理中",
    relayCheck: " · 中継確認",
    stoppedWaiting: "中断した実行 · 再開待機中",
    questionWaiting: "質問待機中",
    previousQuestion: "以前の質問",
    rejectionReason: "拒否理由",
    changedFiles: "これまでに変更したファイル: "
  };

  texts.retryDialog = {
    label: "やり直しの確認",
    close: "閉じる",
    escalateResume: "思考レベルを上げて続行",
    escalateNew: "思考レベルを上げて新規開始",
    escalateLevel: function (level) { return "1段階上の難易度を推奨 (" + level + ")"; },
    previousSession: "既存セッション",
    instructionHint: "入力欄の指示を一緒に送ります。空欄の場合は以前の失敗内容でやり直します。",
    instructionLabel: "やり直し指示",
    instructionPlaceholder: "指示を入力（空欄なら以前の失敗内容を使用）",
    customRun: "指定実行"
  };

  texts.proposals = {
    benchFailed: "ベンチ表の読み込みに失敗しました",
    confirmDirect: "確認（自律）",
    confirmFirst: "確認（自動 第1候補中継）",
    direct: "自律",
    directTooltip: "AIに自律的に任せます。",
    customApprove: "指定承認",
    noCandidate: " · 候補なし",
    applicantFallback: "申請AI",
    remainingStaging: "すでにステージングされたファイルがあります。これらのファイルが残っている間は作業コミットを保留します。",
    otherAttempts: count => `別の計画の未完了の変更と重なるファイルが${count}件あります。既存の更新は保持します。`,
    planFallback: "計画",
    awaitingBadge: "承認待ち",
    expand: "展開",
    collapse: "折りたたむ",
    record: {
      pending: title => "計画「" + title + "」承認待ち",
      approved: title => "✓ 計画「" + title + "」承認済み",
      rejected: title => "計画「" + title + "」申請キャンセル",
      superseded: title => "計画「" + title + "」改訂済み",
      cancelled: title => "計画「" + title + "」キャンセル"
    },
    targetStep: "現在の対象ステップ: ",
    stepWork: "作業内容",
    stepAcceptance: "完了条件",
    executor: "実装AI: ",
    requestedStep: "作業対象ステップ: ",
    openPlan: "計画書を表示",
    pathCheckTitle: "変更するファイルの確認が必要 · ",
    pathNewTitle: count => "新規作成するファイル " + count + "件",
    pathSources: { git: "Git表記優先", files: "実際のファイル・フォルダー" },
    pathStates: { new: "新規候補", case_mismatch: "大文字・小文字の修正が必要",
      ambiguous: "候補が複数 · 修正が必要", unknown: "確認不可" },
    pathCandidates: " · 実際の候補: ",
    pathBlocked: "正確なパスと作業種別を反映した修正案が必要です。承認範囲は自動で変更しません。"
  };

  texts.taskWait = {
    chatDisabled: function (agent) { return "申請AI（" + agent + "）のチャットが無効のため、回答を配信できません"; },
    unknownAgent: "不明",
    replyGuide: function (name, model) {
      return "宛先AI: " + name + (model ? " · " + model : "") + "。下のチャット欄で" + (model ? "そのカードとモデルを" : "そのカードを")
        + "選んで回答してください。合意したら申請AIの[再開]で続けます";
    }
  };

  texts.blackboard = {
    unpushedCount: count => `未プッシュ ${count}`,
    toggleTitle: "クリックして進捗ボードを開閉し、左右にドラッグして幅を調整します。",
    steps: { verified: "完了", user_accepted: "ユーザー受け入れ", running: "進行中",
      verification_pending: "未確認", question: "回答待ち", interrupted: "続行不可",
      verification_failed: "検証失敗", pending: "待機中", skipped: "スキップ済み" },
    closeTitle: "この計画を閉じます。計画書と変更したファイルはそのまま残ります。",
    closeLockedTitle: "実行中は計画を閉じられません。実行を中断してから閉じてください。",
    lockReason: "承認作業を実行中",
    closeLabel: "計画を閉じる · ",
    emptySection: "まだ空です",
    noAiLayer: "確定したAI層はありません。",
    planFileCleanup: "計画ファイルの整理が必要",
    defaultPlan: "計画",
    retryCleanup: "ファイル整理を再試行"
  };

  texts.planCards = {
    discardNotEnded: "実行を中断し、ロック解除を確認してから計画を閉じてください。",
    uncommittedError: "\n未コミットの変更確認に失敗しました: ",
    uncommittedFiles: function (count) { return "\nこの計画の実行で変更したファイル" + count + "件が未コミットのまま残ります:\n"; },
    moreFiles: function (count) { return "\nほか " + count + "件"; },
    filePrefix: "ファイル: ",
    fileMissing: "未作成",
    closeConfirm: "この計画を閉じます。計画書と変更したファイルは削除・復元せずそのまま残り、閉じた計画は再開できません。",
    planPrefix: "\n計画: ",
    issuesPrefix: "\n未解決の項目: ",
    none: "なし",
    defaultTitle: "計画",
    step: function (number, title) { return "ステップ " + number + " · " + title; },
    waveRunning: function (numbers) { return "ステップ " + numbers + " 同時実行中"; },
    waveChoice: function (numbers) { return "ステップ " + numbers + " を同時実行"; },
    waveSelectAll: "すべて選択",
    waveClearAll: "すべて解除",
    waveSelected: function (count, total) { return count + "/" + total + " 選択"; },
    waveRunSteps: function (numbers) { return "ステップ " + numbers; },
    chooseExecutor: "実行者選択",
    required: "必須",
    optional: "選択",
    customInput: "直接入力",
    customInputLabel: function (question) { return question + " を直接入力"; },
    recommended: "推奨",
    reasonPrefix: "推奨理由: ",
    note: "追加指示",
    notePlaceholder: "実装に反映する修正内容を入力してください",
    blocked: "必須の決定事項に推奨案がないため承認できません。計画書を確認してください。",
    reject: "キャンセル",
    rejectConfirm: function (title) { return "申請キャンセル: " + title + "\n申請を閉じます。ファイルは残り、修正して再申請できます。"; },
    approve: "実装承認",
    starting: "実行準備中…"
  };

  texts.planFileTools = {
    loading: "取得中",
    readFailed: "計画ファイル情報を読み込めませんでした。",
    noFile: "MDなし",
    gitFailed: "Git取得失敗",
    noGit: "Git未使用",
    uncommitted: function (changed) { return " · 未コミット変更 " + (changed ? "あり" : "なし"); },
    retainBlocked: "保持中の計画ファイルは削除できません。",
    runningBlocked: "実行中の計画は削除できません。",
    deleteConfirm: function (path, gitStatus, closesPlan) { return "計画ファイルを削除しますか？\n" + path + (gitStatus ? "\n" + gitStatus : "") + "\n保持: オフ" + (closesPlan ? "\n関連する計画も閉じられ、再開できません。" : "") + "\n計画書と関連するボードファイルのみ削除します。アプリがコミットした計画書は削除もGitに反映されます。その他の変更ファイルは元に戻しません。"; },
    changeFailed: "ファイル変更失敗",
    changeFailedPrefix: "ファイル変更失敗: ",
    infoFailed: "ファイル情報取得失敗: "
  };

  texts.planWorkspace = {
    backToChat: "チャットに戻る",
    selectPrompt: "計画書を選択してください。",
    noSelectedDocument: "選択された計画書なし",
    noSelectedPlan: "選択された計画なし",
    defaultTitle: "計画書",
    hideSaveFailed: "完了非表示の保存失敗: "
  };

  texts.planQueue = {
    queuedCount: count => `待機中の計画書 ${count}`,
    next: "次の計画",
    waiting: "待機中",
    checking: "確認中",
    decision: "判断が必要",
    kept: "順番は変わりません。再承認してください。",
    cancel: "予約を取り消します。計画書は削除しません。",
    after: "前の計画の後に開始",
    now: "今すぐ開始",
    start: "すぐに開始",
    enqueue: "キューに追加",
    remove: "キューから外す"
  };
  texts.planSchedules = {
    title: "予約呼び出し",
    afterPlan: "計画の完了後",
    cancel: "予約を取り消し",
    count: count => `待機中の予約 ${count}`
  };
  texts.planPage = {
    workspace: "計画書ワークスペース",
    badge: "計画書",
    refresh: "計画書一覧と本文を再読み込み",
    select: "計画書選択",
    prevPage: "前の一覧",
    nextPage: "次の一覧",
    hideClosed: "完了した計画を非表示",
    close: "計画書を閉じる",
    body: "計画書本文",
    currentPlan: "現在の計画:",
    retain: "保持",
    delete: "削除",
    chatReference: "この計画でチャット"
  };

  texts.planSources = {
    untitled: "無題",
    incomplete: " · 要補完",
    closed: " · 終了",
    sourceIdentity: "計画原文 · ",
    closedNote: "終了した計画 · 原文保持",
    listFailed: "計画書一覧を読み込めませんでした。",
    listCursorStuck: "計画書一覧のカーソルが進みません。",
    errorSuffix: " (エラー)",
    noSourceId: "原文識別子がありません。",
    listChanged: "計画書一覧が変更されました。再取得してください。",
    hiddenReplaced: "完了した計画が非表示のため、別の計画を開きました。",
    deletedReplaced: "前の計画が削除されたため、別の計画を開きました。",
    refreshed: "計画書を再読み込みしました",
    sourceUnreadable: "計画原文を読み込めません。",
    noPlansGuide: "計画書はまだありません。チャットでAIに計画書の作成を依頼できます。",
    onlyClosedPlans: "進行中の計画書がありません。上部の「完了した計画を非表示」を解除すると完了した計画を表示できます。",
    sourceCursorStuck: "計画原文取得のカーソルが進みません。",
    notFound: "一覧に該当する文書が見つかりません。",
    fileUnreadable: function (reason) { return "計画ファイルを読み込めません: " + reason; },
    sourceFailed: function (message) { return "原文取得失敗: " + message; }
  };

})();
