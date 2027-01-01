(function () {
  "use strict";

  const { texts } = window.ADesk;

  texts.statusBar = {
    phases: { cleanup: "清理中", command_wait: "后台等待", answering: "回答中" },
    interrupting: "中断中",
    stopWaiting: "已暂停 · 等待指示",
    thinking: "思考中",
    noteTools: ["读取中", "搜索", "查找中", "网页搜索", "网页读取"],
    api: "API",
    stop: "停止",
    stepCancel: "取消步骤",
    roles: { chat: "对话", relay: "中继", task: "实现", delegate: "委派" },
    delegationQueued: "等待中",
    delegationEnded: "已结束 · 等待结果",
    wait: function (name, more) { return "等待 " + name + (more ? " 等 " + more + " 个" : ""); },
    stopCurrent: " · 仅停止当前任务",
    stopIcon: "×",
    stopTarget: function (role, name, action) { return [role, name, action].filter(Boolean).join(" "); },
    foldMore: function (count) { return "+" + count; },
    foldToggle: function (count, expanded) { return expanded ? "折叠状态行" : "展开 " + count + " 条已折叠状态行"; },
    elapsed: function (seconds) { return Math.floor(seconds / 60) + " 分 " + seconds % 60 + " 秒"; }
  };

  texts.resumeBar = {
    status: { failed: "失败", interrupted: "应用重启", cancelled: "已取消" },
    stopped: "已停止",
    runStopped: "运行已停止",
    turns: function (turn, max) { return "（" + turn + "/" + max + " 轮次）"; },
    resume: "恢复"
  };

  texts.cleanupBar = {
    label: "进程回收确认",
    button: "确认回收",
    firstCause: "初始原因：",
    recentCause: " · 最近：",
    cause: "原因："
  };

  texts.delivery = {
    listLabel: "各目标传递状态",
    calls: { queued: "等待中", running: "运行中", completed: "已完成", failed: "失败",
      cancelled: "已取消", interrupted: "已中断" },
    scheduled: "已预约 · ",
    sameTurn: "已传递",
    nextTurn: "随后处理",
    queued: "等待发送",
    queuedFailed: "传递失败 · 等待发送",
    reasons: { unsupported: "不支持运行中输入", turn_boundary: "轮次切换中",
      no_active_turn: "无进行中轮次", interrupt_pending: "正在中断处理", stopped_by_user: "用户已停止",
      task_ended: "任务已结束", stdin_closed: "运行中输入已关闭", process_ended: "运行已结束" }
  };

  texts.control = {
    status: { ignored: "已忽略指示", stopped: "已停止实现", format_error: "指示格式错误",
      processing: "正在处理指示", held: "启动时传递", cancelled: "已取消暂存指示", expired: "不予传递" },
    cancel: "取消传递"
  };

  texts.session = {
    reasons: { none: "无现有对话会话", prompt_policy: "对话引导策略变更", pc: "其他电脑的会话",
      boundary: "对话上下文已重置", model: "模型变更", cwd: "工作路径变更",
      cursor: "无先前对话位置", discussion: "讨论汇总开始", discussion_draft: "讨论拟稿开始", resume_failed: "会话恢复失败",
      implementation_session_busy: "实现会话使用中" },
    newSession: "新建会话",
    newPrefix: "新建会话 · ",
    estimated: "约 "
  };

  texts.badges = {
    applicant: "申请："
  };

  texts.aiMessage = {
    sent: "已发送",
    received: "已接收",
    status: {
      saved: "已保存",
      queued: "等待中",
      delivered: "已传递",
      failed: "失败",
      unknown: "无法确认"
    }
  };

  texts.messageActions = {
    selectHint: "将选中的消息作为下次发送的参考内容。",
    liveProgressNoQuote: "运行中的阶段报告不会保存，无法引用。",
    delete: "删除消息",
    copy: "复制消息",
    copyCode: "复制代码"
  };

  texts.planReference = {
    titlePrefix: "计划书：",
    viewSource: "查看计划书"
  };

  texts.messageBoxes = {
    delegationClasses: { done: "已结束", boundary_violation: "超出范围", run_error: "运行错误",
      skipped: "已跳过", cancelled: "已取消", not_run: "未运行" },
    attempt: " · 尝试 ",
    processingErrors: "处理错误：",
    executionError: "运行错误：",
    markerValues: { "재개": "恢复指示", "구현지시": "实现指示", "구현중지": "停止实现", "위임중지": "停止委派", "허브전송": "发送至共享房间" },
    hubForwardPending: "连接后发送",
    unverified: "未验证项：",
    userChecks: "用户确认",
    gitCheck: "需要检查 Git"
  };

  texts.feed = {
    noRoomTitle: "未选择对话房间",
    selectRoom: "请选择对话房间。",
    roomFallback: "对话房间",
    emptyGuide: {
      title: "使用说明",
      project: "使用 ADesk 可以完成这些工作",
      computer: "向 AI 询问有关此电脑的问题。",
      hint: "可直接输入或添加附件。接收 AI 和模型可在下方 AI 栏切换。",
      shortcuts: function (keys) {
        return "快捷键：" + keys.roomMove + " 切换房间 · " + keys.cardSelect + " 选择 AI · "
          + keys.effort + " 思考等级 · " + keys.jumpBottom + " 最新消息 · " + keys.find + " 查找对话";
      },
      mentions: "对话中可使用提及功能调用 AI：",
      mentionMany: "在一条消息中提及多个 AI，可同时调用。",
      mentionExamples: { Claude: ["claude", "clo"], Codex: ["codex", "cdx", "gpt"], Antigravity: ["agy", "antigravity"], Grok: ["grok"] }
    },
    start: {
      services: { Codex: "ChatGPT", Antigravity: "Gemini" },
      title: "只需两步即可开始",
      aiTitle: "① 连接正在使用的 AI",
      aiHint: "只需连接一个即可。",
      connect: "连接 AI",
      connected: "已连接",
      login: "需要登录",
      install: "需要安装",
      checking: "检查中",
      instructions: "安装由 ADesk 完成。登录时如果打开了命令窗口，请按提示完成登录。登录完成后若窗口仍留着，请关闭。无需记忆命令。",
      folderTitle: "② 连接工作文件夹",
      folderHint: "选择存放资料或代码的文件夹，空文件夹也可。对话和计划也会保存在此文件夹中。",
      open: "选择文件夹",
      tryComputer: "先不选文件夹试用",
      computerHint: "直接询问有关此电脑的问题。"
    },
    taskCards: {
      compare: { label: "同时向多个 AI 提问", hint: "无需来回复制同一问题即可对比回答。", prompt: "问题：" },
      more: { label: "连接更多 AI", hint: "连接两个及以上 AI 后，可对比同一问题的回答。" },
      plan: { label: "制定计划并委派", hint: "批准计划后，AI 会分步完成工作，并在每一步确认结果。", prompt: "想要制作的内容：\n请先询问需要确认的事项，再编写计划书。" },
      create: { label: "生成产物并直接预览", hint: "在文件夹中生成文档、表格或网页，并在应用内直接打开。", prompt: "要制作的内容：\n参考文件：\n完成后请提供可在此打开的链接。" },
      review: { label: "审查其他 AI 的回答", hint: "让一个 AI 检查另一个 AI 的回答。", prompt: "请找出以下内容中的错误和遗漏。\n待审查内容：" },
      resume: { label: "继续之前的任务", hint: "即使更换 AI，也能结合之前的对话和工作记录继续推进。", prompt: "请查看最近的对话和工作记录，整理未完成事项和下一步工作。" },
      large: { label: "查找大文件夹", hint: "整理占用空间较大的位置。", prompt: "请按大小顺序列出此电脑上占用空间最大的 10 个文件夹和文件。不要删除或移动。" },
      find: { label: "查找文件", hint: "即使只记得大致名称或内容也能查找。", prompt: "要查找的文件：\n记得的内容或日期：\n请在此电脑中查找并告知位置。" },
      diagnose: { label: "排查电脑问题", hint: "填写症状，从原因开始排查。", prompt: "症状：\n开始时间：\n请先说明原因。不要更改设置或删除文件。" }
    },
    loadOlder: "查看更多历史消息",
    loadingOlder: "正在加载历史消息...",
    archiveDivider: function (fileName) { return "前一文件：" + fileName; },
    apiCredit: "API 额度"
  };

  texts.notices = {
    delegationDone: function (count) { return "已请求的 " + count + " 项委派已结束。"; }
  };

  texts.progress = {
    deskLookups: function (count) { return "Desk 查询 " + count + " 次"; },
    denied: function (count) { return "拒绝 " + count; },
    deskPrefix: "Desk ",
    memoryWrites: function (count) { return "记忆写入 " + count + " 次"; }
  };

  texts.taskReport = {
    relayIncomplete: "✕ 未完成的结果 · 中继回复",
    relayDone: "✓ 完成报告 · 中继回复",
    stopped: "运行已中断",
    verified: "已完成 · 验证通过",
    reported: "完成报告",
    relayChecking: "中继 AI 正在核查结果",
    boardFailed: "✕ 准备任务看板失败",
    boardDone: "✓ 任务看板已就绪",
    implemented: "实现完成",
    commitFailed: " · 提交失败",
    commitDone: " · 提交完成",
    commitNone: " · 无提交",
    relayFailed: " · 中继失败",
    relayCompleted: " · 中继完成",
    relayStopped: " · 用户已停止中继",
    openIssuesCount: function (count) { return " · 剩余问题 " + count + " 项"; },
    count: function (label, count) { return label + " " + count + " 项"; },
    mapAudit: { new_files: "缺少映射表行的新文件", stale_rows: "已删除文件的残留行",
      unchanged_rows: "可能未更新的行", misplaced_rows: "节位置错误的行" },
    committedFiles: "已提交文件",
    preexistingChanges: "开始前已有更改",
    planDone: "计划完成",
    checks: "检查",
    noStartBlob: " — 无起始 blob · 无法查询差异",
    diffSinceStart: " — 开始后差异：git diff ",
    startContent: " — 开始时内容：git show ",
    noCommit: " · 无提交",
    details: { files: "变更文件与原因", deviations: "与计划的差异", open_issues: "剩余问题" },
    rawText: "报告原文全文",
    rawTextLoading: "正在加载原文。",
    rawTextFailed: "加载原文失败：",
    commitErrorTitle: "任务完成 · 提交失败",
    gitIdentityHint: '请在项目文件夹中设置 git config --local user.name "姓名" 和 git config --local user.email "邮箱"。',
    assertionChanges: function (count) { return "现有 test 修改 " + count + " 行"; },
    assertionCheckNeeded: "需确认 test 修改",
    assertionPreExisting: " · 含任务前更改",
    assertionOmitted: function (count) { return "省略其余 " + count + " 行（可用 git diff 查看）"; },
    assertionCheckFailed: "查询 test 修改失败："
  };

  texts.taskCost = {
    roles: { implement: "实现", relay: "中继", delegate: "子委派" },
    title: "费用",
    total: "合计约 $",
    unpriced: function (count) { return " + 无单价 " + count + " 项"; },
    partlyUnknown: "部分未确认",
    unknown: "未确认",
    longContext: " · 长上下文计费",
    cache: "缓存 ",
    input: "输入 ",
    output: "输出 ",
    noPrice: "无单价"
  };

  texts.sessionRecommendation = {
    discussionPrefix: "讨论已结束，上下文较长。",
    taskPrefix: "任务已结束。",
    ownerSuffix: "：",
    autoReset: "已开始新会话（自动）",
    started: "已开始新会话",
    button: "新建会话",
    suffix: "（推荐）"
  };

  texts.chatJump = {
    label: "跳转到最新消息",
    labelNew: "有新消息，跳转到最新消息",
    tooltip: function (label, keys) { return keys ? label + " (" + keys.jumpBottom + ")" : label; }
  };

  texts.chatFind = {
    region: "查找对话",
    inputLabel: "查找词语",
    placeholder: "查找对话",
    prev: "上一条结果（更早）",
    next: "下一条结果（更新）",
    close: "关闭查找",
    searching: "查找中...",
    noResults: "无结果",
    failed: "查找失败",
    notFoundInView: "在当前视图中未找到",
    atOldest: " · 最早",
    atNewest: " · 最新",
    position: function (current, total) { return current + " / " + total; },
    unreadable: function (count) { return " · 无法读取的文件 " + count + " 个"; }
  };

  texts.copyMenu = {
    failed: "复制失败。请拖动选中文字后使用 Ctrl+C。",
    selection: "复制所选内容",
    message: "复制此消息",
    quoteAdd: "添加到引用",
    quoteRemove: "从引用中移除"
  };

  texts.composer = {
    autoTips: { on: "自动选择执行 AI，并在步骤完成后满足用量条件时自动运行下一步骤。",
      off: "手动决定执行 AI 和下一步骤进度。当前步骤完成后进入等待。" },
    mentionPrefix: "本次消息：",
    recipientTooltip: function (keys) {
      const base = "点击可展开或收起各 AI 的用量与模型面板。";
      return keys ? base + "（" + keys.cardSelect + " 选择 AI · " + keys.effort + " 思考等级）" : base;
    },
    shortcutPlaceholder: function (keys) {
      return keys.cardSelect + " 选择 AI · " + keys.effort + " 思考等级 · "
        + keys.roomMove + " 切换房间 · " + keys.jumpBottom + " 最新消息";
    },
    noAgent: "无 AI",
    noAgentTooltip: "没有可用的 AI。",
    planFallback: "计划书",
    quoteChip: function (total, other) { return "已选引用 " + total + " 条" + (other ? " · 其他房间 " + other + " 条" : ""); },
    currentRoom: "当前房间",
    roomCount: function (title, count) { return title + " " + count + " 条"; },
    sendModes: { perTarget: "按目标发送", sameTurn: "立即传递", nextTurn: "随后处理", afterRun: "任务后发送", send: "发送" }
  };

  texts.quote = {
    deletedRoom: "已删除的房间",
    projectPrefix: " · 项目：",
    roomPrefix: " · 房间：",
    header: "所选历史对话："
  };

  texts.attachments = {
    preview: function (name) { return "放大查看 " + name; },
    openFile: function (name) { return "打开附件文件 " + name; },
    resized: " · 已缩放",
    deleted: "（已删除）",
    receiving: " · 接收中",
    failed: " · 接收失败",
    remove: function (name) { return "移除附件 " + name; },
    readFailed: "读取附件文件失败。",
    imageUnreadable: "无法读取图片。",
    imageTooLarge: "缩放后的图片超过 5MB。",
    imageReadLimit: "图片必须不超过 50MB。",
    thumbTooLarge: "缩略图超过大小限制。",
    fileTooLarge: "文件必须小于或等于 20MB。",
    tooMany: "每条消息最多可添加 10 个附件。",
    projectChanged: "项目已变更，请重新选择附件。",
    uploading: "正在上传附件",
    uploadFailed: "发送附件失败。"
  };

  texts.discussion = {
    noTopic: "请输入讨论主题。",
    notEnoughAgents: "发起讨论至少需要 2 个已安装且已启用的 AI。",
    contextChanged: "房间或项目已变更，请重新打开讨论窗口。",
    summary: function (count, calls) { return count + " 个 AI · 共调用 " + calls + " 次"; },
    quoted: function (count) { return " · 含勾选消息 " + count + " 条"; },
    needTwo: " · 请至少选择 2 个",
    startFailed: "开始讨论失败："
  };

  texts.contextBudget = {
    chipLabel: function (agent, tokens) { return agent + " 上下文 " + tokens + " token"; },
    resetFailed: "重置上下文失败：",
    total: function (agent, tokens) { return agent + " 上下文总计：" + tokens + " token"; },
    fields: { input_tokens: "输入", cache_read_tokens: "缓存读取", output_tokens: "输出" },
    tokens: " token",
    notProvided: "未提供",
    cacheWrite: "缓存写入：",
    clickToReset: "点击重置",
    confirmReset: function (agent) { return "确定重置 " + agent + " 的上下文吗？"; }
  };

  texts.imageViewer = {
    label: function (name) { return "查看图片 " + name; },
    close: "关闭",
    expired: "原图已过期 · 显示缩略图。"
  };

  texts.gallery = {
    open: function (name) { return "查看产物 " + name; },
    readFailed: "读取失败",
    more: function (count) { return "另有 " + count + " 个"; },
    view: function (count) { return "共 " + count + " 个产物 · 打开查看器"; }
  };
})();
