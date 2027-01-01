(function () {
  "use strict";

  const { texts } = window.ADesk;

  texts.statusBar = {
    phases: { cleanup: "整理中", command_wait: "バックグラウンド待機", answering: "回答中" },
    interrupting: "中断中",
    stopWaiting: "一時停止 · 指示待機中",
    thinking: "思考中",
    noteTools: ["読み込み中", "検索", "探索中", "Web検索", "Web読み込み"],
    api: "API",
    stop: "中断",
    stepCancel: "ステップ取り消し",
    roles: { chat: "チャット", relay: "中継", task: "実装", delegate: "委任" },
    delegationQueued: "待機中",
    delegationEnded: "終了 · 結果待機中",
    wait: function (name, more) { return "待機 " + name + (more ? " ほか" + more : ""); },
    stopCurrent: " · 現在の作業のみ停止",
    stopIcon: "×",
    stopTarget: function (role, name, action) { return [role, name, action].filter(Boolean).join(" "); },
    foldMore: function (count) { return "+" + count; },
    foldToggle: function (count, expanded) { return expanded ? "状態行を折りたたむ" : "折りたたんだ状態行" + count + "件を展開"; },
    elapsed: function (seconds) { return Math.floor(seconds / 60) + "分 " + seconds % 60 + "秒"; }
  };

  texts.resumeBar = {
    status: { failed: "失敗", interrupted: "アプリ再起動", cancelled: "キャンセル" },
    stopped: "停止",
    runStopped: "実行停止",
    turns: function (turn, max) { return "(" + turn + "/" + max + "ターン)"; },
    resume: "再開"
  };

  texts.cleanupBar = {
    label: "プロセス回収の確認",
    button: "回収確認",
    firstCause: "最初の原因: ",
    recentCause: " · 最新: ",
    cause: "原因: "
  };

  texts.delivery = {
    listLabel: "宛先別の配信状態",
    calls: { queued: "待機中", running: "実行中", completed: "完了", failed: "失敗",
      cancelled: "キャンセル", interrupted: "中断" },
    scheduled: "予約 · ",
    sameTurn: "配信済み",
    nextTurn: "続けて処理",
    queued: "送信待ち",
    queuedFailed: "配信失敗 · 送信待ち",
    reasons: { unsupported: "実行中の入力に対応していません", turn_boundary: "ターン切り替え中",
      no_active_turn: "進行中のターンがありません", interrupt_pending: "中断処理中", stopped_by_user: "ユーザーによる停止",
      task_ended: "作業が終了しました", stdin_closed: "実行中の入力が閉じられました", process_ended: "実行が終了しました" }
  };

  texts.control = {
    status: { ignored: "指示無視", stopped: "実装を停止", format_error: "指示形式エラー",
      processing: "指示処理中", held: "開始時に配信", cancelled: "保存済みの指示を取り消し", expired: "未配信" },
    cancel: "配信取り消し"
  };

  texts.session = {
    reasons: { none: "既存のチャットセッションなし", prompt_policy: "チャット案内ポリシーの変更", pc: "別PCのセッション",
      boundary: "チャットコンテキストの初期化", model: "モデル変更", cwd: "作業パス変更",
      cursor: "前のチャット位置なし", discussion: "議論の取りまとめ開始", discussion_draft: "議論の起案開始", resume_failed: "セッション再開失敗",
      implementation_session_busy: "実装セッション使用中" },
    newSession: "新しいセッション",
    newPrefix: "新しいセッション · ",
    estimated: "約 "
  };

  texts.badges = {
    applicant: "申請: "
  };

  texts.aiMessage = {
    sent: "送信",
    received: "受信",
    status: {
      saved: "保存済み",
      queued: "待機中",
      delivered: "配信済み",
      failed: "失敗",
      unknown: "確認不可"
    }
  };

  texts.messageActions = {
    selectHint: "選択したメッセージを次の送信の参照内容に含めます。",
    liveProgressNoQuote: "実行中の途中報告は保存されないため、引用できません。",
    delete: "メッセージを削除",
    copy: "メッセージをコピー",
    copyCode: "コードをコピー"
  };

  texts.planReference = {
    titlePrefix: "計画書: ",
    viewSource: "計画書を表示"
  };

  texts.messageBoxes = {
    delegationClasses: { done: "終了", boundary_violation: "範囲違反", run_error: "実行エラー",
      skipped: "スキップ済み", cancelled: "キャンセル", not_run: "未実行" },
    attempt: " · 試行 ",
    processingErrors: "処理エラー:",
    executionError: "実行エラー:",
    markerValues: { "재개": "再開指示", "구현지시": "実装指示", "구현중지": "実装停止", "위임중지": "委任停止", "허브전송": "共有ルームへ送信" },
    hubForwardPending: "接続時に送信",
    unverified: "未検証項目:",
    userChecks: "ユーザー確認",
    gitCheck: "Git確認が必要"
  };

  texts.feed = {
    noRoomTitle: "ルームが選択されていません",
    selectRoom: "ルームを選択してください。",
    roomFallback: "ルーム",
    emptyGuide: {
      title: "使い方",
      project: "ADeskでできること",
      computer: "このコンピューターについて質問してください。",
      hint: "直接入力したり、ファイルを添付したりできます。宛先AIとモデルは下のAIバーで変更できます。",
      shortcuts: function (keys) {
        return "ショートカット: " + keys.roomMove + " ルーム移動 · " + keys.cardSelect + " AI選択 · "
          + keys.effort + " 思考レベル · " + keys.jumpBottom + " 最新チャット · " + keys.find + " チャット内検索";
      },
      mentions: "チャット中はメンションでAIを呼び出せます:",
      mentionMany: "1つのメッセージで複数のAIをメンションすると同時に呼び出せます。",
      mentionExamples: { Claude: ["claude", "clo"], Codex: ["codex", "cdx", "gpt"], Antigravity: ["agy", "antigravity"], Grok: ["grok"] }
    },
    start: {
      services: { Codex: "ChatGPT", Antigravity: "Gemini" },
      title: "2つの手順で始められます",
      aiTitle: "① 使用中のAIを接続する",
      aiHint: "1つだけでも始められます。",
      connect: "AIを接続",
      connected: "接続済み",
      login: "ログインが必要",
      install: "インストールが必要",
      checking: "確認中",
      instructions: "インストールはADeskが行います。ログイン時にコマンドウィンドウが開いたら案内に従ってログインしてください。ログインが終わってもウィンドウが残っている場合は閉じてください。コマンドを覚える必要はありません。",
      folderTitle: "② 作業フォルダーを接続する",
      folderHint: "AIに任せる資料やコードがあるフォルダーを選びます。空のフォルダーでも構いません。チャットと計画もこのフォルダーに保存されます。",
      open: "フォルダーを選択",
      tryComputer: "フォルダーなしで先に試す",
      computerHint: "このコンピューターについてすぐに質問できます。"
    },
    taskCards: {
      compare: { label: "複数のAIにまとめて質問", hint: "同じ質問をコピーせずに回答を比較できます。", prompt: "質問:" },
      more: { label: "AIを追加で接続", hint: "2つ以上のAIを接続すると、同じ質問の回答を比較できます。" },
      plan: { label: "計画を立てて任せる", hint: "計画を承認するとAIがステップごとに作業し、ステップごとに結果を確認します。", prompt: "作りたいもの:\n先に必要なことを確認し、計画書を作成してください。" },
      create: { label: "成果物を作成して確認", hint: "文書、表、Web画面をフォルダーに作成し、アプリ内で開けます。", prompt: "作るもの:\n参照するファイル:\n完成したらここで開けるリンクを教えてください。" },
      review: { label: "別のAIの回答をレビュー", hint: "1つのAIの回答を別のAIが確認します。", prompt: "以下の内容から誤りや抜け漏れを探してください。\nレビューする内容:" },
      resume: { label: "前回の作業を続ける", hint: "AIを切り替えても、前のチャットと作業記録を見て続けられます。", prompt: "最近のチャットと作業記録を見て、未完了の作業と次にやることを整理してください。" },
      large: { label: "大きいフォルダーを探す", hint: "容量を多く使っている場所を整理します。", prompt: "このコンピューターで容量を多く使っているフォルダーとファイルを大きい順に10件まとめてください。削除や移動はしないでください。" },
      find: { label: "ファイルを探す", hint: "名前や内容があいまいでも探せます。", prompt: "探しているファイル:\n覚えている内容や日付:\nこのコンピューターから探して場所を教えてください。" },
      diagnose: { label: "コンピューターの問題を確認", hint: "症状を書くと原因から探します。", prompt: "症状:\n発生時期:\n原因から教えてください。設定の変更やファイルの削除はしないでください。" }
    },
    loadOlder: "以前のメッセージを表示",
    loadingOlder: "以前のメッセージを読み込み中...",
    archiveDivider: function (fileName) { return "前のファイル: " + fileName; },
    apiCredit: "APIクレジット"
  };

  texts.notices = {
    delegationDone: function (count) { return "リクエストした委任" + count + "件が終了しました。"; }
  };

  texts.progress = {
    deskLookups: function (count) { return "Desk参照 " + count + "回"; },
    denied: function (count) { return "拒否 " + count; },
    deskPrefix: "Desk ",
    memoryWrites: function (count) { return "メモリ記録 " + count + "回"; }
  };

  texts.taskReport = {
    relayIncomplete: "✕ 未完了の結果 · 中継回答",
    relayDone: "✓ 完了報告 · 中継回答",
    stopped: "実行中断",
    verified: "完了 · 検証通過",
    reported: "完了報告",
    relayChecking: "中継AIが結果を確認中",
    boardFailed: "✕ 作業ボードの準備失敗",
    boardDone: "✓ 作業ボード準備完了",
    implemented: "実装完了",
    commitFailed: " · コミット失敗",
    commitDone: " · コミット完了",
    commitNone: " · コミットなし",
    relayFailed: " · 中継失敗",
    relayCompleted: " · 中継完了",
    relayStopped: " · ユーザーが中継を中断",
    openIssuesCount: function (count) { return " · 残りの問題 " + count + "件"; },
    count: function (label, count) { return label + " " + count + "件"; },
    mapAudit: { new_files: "マップ行のない新規ファイル", stale_rows: "削除されたファイルの残存行",
      unchanged_rows: "行未更新の候補", misplaced_rows: "節の位置が誤っている行" },
    committedFiles: "コミットファイル",
    preexistingChanges: "開始前の変更あり",
    planDone: "計画完了",
    checks: "検証項目",
    noStartBlob: " — 開始blobなし · 差分取得不可",
    diffSinceStart: " — 開始以降の差分: git diff ",
    startContent: " — 開始時の内容: git show ",
    noCommit: " · コミットなし",
    details: { files: "変更したファイルと理由", deviations: "計画との相違点", open_issues: "残りの問題" },
    rawText: "報告原文の全文",
    rawTextLoading: "原文を読み込んでいます。",
    rawTextFailed: "原文を読み込めませんでした: ",
    commitErrorTitle: "作業完了 · コミット失敗",
    gitIdentityHint: 'プロジェクトフォルダーで git config --local user.name "名前" と git config --local user.email "メール" を設定してください。',
    assertionChanges: function (count) { return "既存テストの修正 " + count + "行"; },
    assertionCheckNeeded: "テスト修正の確認が必要",
    assertionPreExisting: " · 作業前の変更を含む",
    assertionOmitted: function (count) { return "ほか " + count + "行省略 (git diffで確認)"; },
    assertionCheckFailed: "テスト修正の取得失敗: "
  };

  texts.taskCost = {
    roles: { implement: "実装", relay: "中継", delegate: "下位委任" },
    title: "費用",
    total: "合計 約 $",
    unpriced: function (count) { return " + 単価なし " + count + "件"; },
    partlyUnknown: "一部未確認",
    unknown: "未確認",
    longContext: " · 長文単価適用",
    cache: "キャッシュ ",
    input: "入力 ",
    output: "出力 ",
    noPrice: "単価なし"
  };

  texts.sessionRecommendation = {
    discussionPrefix: "議論が終了しました。議論によりコンテキストが多くなっています。",
    taskPrefix: "作業が終了しました。",
    ownerSuffix: "の",
    autoReset: "新しいセッションで開始しました（自動）",
    started: "新しいセッションで開始しました",
    button: "新しいセッション",
    suffix: "を推奨します"
  };

  texts.chatJump = {
    label: "最新のメッセージへ移動",
    labelNew: "新しいメッセージがあります。最新のメッセージへ移動",
    tooltip: function (label, keys) { return keys ? label + " (" + keys.jumpBottom + ")" : label; }
  };

  texts.chatFind = {
    region: "チャット内検索",
    inputLabel: "検索語",
    placeholder: "チャット内検索",
    prev: "前の結果（古いメッセージ）",
    next: "次の結果（新しいメッセージ）",
    close: "検索を閉じる",
    searching: "検索中...",
    noResults: "結果なし",
    failed: "検索失敗",
    notFoundInView: "画面内に見つかりませんでした",
    atOldest: " · 最初",
    atNewest: " · 最新",
    position: function (current, total) { return current + " / " + total; },
    unreadable: function (count) { return " · 読み込めないファイル " + count + "件"; }
  };

  texts.copyMenu = {
    failed: "コピーできませんでした。文字をドラッグして選択し、Ctrl+Cを使用してください。",
    selection: "選択範囲をコピー",
    message: "このメッセージをコピー",
    quoteAdd: "引用に追加",
    quoteRemove: "引用から外す"
  };

  texts.composer = {
    autoTips: { on: "実行AIを自動で選択し、ステップ完了後に使用量条件を満たしていれば次のステップを実行します。",
      off: "実行AIと次のステップの進行を手動で決めます。現在のステップが終わると待機します。" },
    mentionPrefix: "このメッセージ: ",
    recipientTooltip: function (keys) {
      const base = "クリックするとAI別の使用量・モデルパネルを開閉します。";
      return keys ? base + " (" + keys.cardSelect + " AI選択 · " + keys.effort + " 思考レベル)" : base;
    },
    shortcutPlaceholder: function (keys) {
      return keys.cardSelect + " AI選択 · " + keys.effort + " 思考レベル · "
        + keys.roomMove + " ルーム移動 · " + keys.jumpBottom + " 最新チャット";
    },
    noAgent: "AIなし",
    noAgentTooltip: "利用可能なAIがありません。",
    planFallback: "計画書",
    quoteChip: function (total, other) { return "チェック引用 " + total + "件" + (other ? " · 別ルーム " + other + "件" : ""); },
    currentRoom: "現在のルーム",
    roomCount: function (title, count) { return title + " " + count + "件"; },
    sendModes: { perTarget: "宛先別送信", sameTurn: "すぐ配信", nextTurn: "続けて処理", afterRun: "作業後送信", send: "送信" }
  };

  texts.quote = {
    deletedRoom: "削除済みルーム",
    projectPrefix: " · プロジェクト: ",
    roomPrefix: " · ルーム: ",
    header: "選択した以前のメッセージ:"
  };

  texts.attachments = {
    preview: function (name) { return name + " を拡大表示"; },
    openFile: function (name) { return "添付ファイルを開く " + name; },
    resized: " · 縮小済み",
    deleted: " (削除済み)",
    receiving: " · 受信中",
    failed: " · 受信失敗",
    remove: function (name) { return name + " の添付を削除"; },
    readFailed: "添付ファイルの読み込みに失敗しました。",
    imageUnreadable: "画像を読み込めません。",
    imageTooLarge: "縮小後の画像が5MBを超えています。",
    imageReadLimit: "画像は50MB以下にしてください。",
    thumbTooLarge: "サムネイルのサイズ上限を超えています。",
    fileTooLarge: "ファイルは20MB以下にしてください。",
    tooMany: "1メッセージにつき添付は最大10件までです。",
    projectChanged: "プロジェクトが変更されました。添付ファイルを選び直してください。",
    uploading: "添付ファイルをアップロード中",
    uploadFailed: "添付ファイルの送信に失敗しました。"
  };

  texts.discussion = {
    noTopic: "議論のテーマを入力してください。",
    notEnoughAgents: "議論を始めるには、インストールおよび有効化済みのAIが2人以上必要です。",
    contextChanged: "ルームまたはプロジェクトが変更されました。議論ウィンドウを開き直してください。",
    summary: function (count, calls) { return count + "人 · 合計 " + calls + "回呼び出し"; },
    quoted: function (count) { return " · チェックメッセージ " + count + "件を含む"; },
    needTwo: " · 2人以上選択してください",
    startFailed: "議論の開始に失敗しました: "
  };

  texts.contextBudget = {
    chipLabel: function (agent, tokens) { return agent + " コンテキスト " + tokens + " トークン"; },
    resetFailed: "コンテキストの初期化に失敗しました: ",
    total: function (agent, tokens) { return agent + " コンテキスト合計: " + tokens + " トークン"; },
    fields: { input_tokens: "入力", cache_read_tokens: "キャッシュ読み込み", output_tokens: "出力" },
    tokens: " トークン",
    notProvided: "未提供",
    cacheWrite: "キャッシュ作成: ",
    clickToReset: "クリックして初期化",
    confirmReset: function (agent) { return agent + " のコンテキストを初期化しますか？"; }
  };

  texts.imageViewer = {
    label: function (name) { return name + " の画像を表示"; },
    close: "閉じる",
    expired: "元の画像の期限が切れました · サムネイルを表示しています。"
  };

  texts.gallery = {
    open: function (name) { return name + " の成果物を表示"; },
    readFailed: "読み込み失敗",
    more: function (count) { return "ほか " + count + "件"; },
    view: function (count) { return "成果物 " + count + "件 · ビューアー表示"; }
  };
})();
