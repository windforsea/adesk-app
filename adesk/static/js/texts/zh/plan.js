(function () {
  "use strict";

  const { texts } = window.ADesk;

  texts.resultCards = {
    stepUsagePending: "正在检查 AI 用量。检查完成后可选择执行者。",
    resultAction: "查看结果",
    planChangedReason: "批准后计划书已变更",
    gitWarning: "Git 警告：",
    stoppedStatus: "运行已中断 · ",
    checkStates: { passed: "报告通过", failed: "报告失败", notRun: "未运行" },
    preexistingWarning: "既有失败警告：",
    relayFailed: "中继失败：",
    relaySwitch: "更换中继 AI",
    relaySwitchTitle: "更换中继 AI",
    relaySwitchHint: "请选择接手中继的 AI、模型和思考等级。",
    relaySwitchConfirm: "更换并重新中继",
    relaySwitchEmpty: "没有可更换的已安装 AI 候选。",
    relayResetAt: function (time) { return " · 重置时间：" + time; },
    relayResetUnknown: " · 重置时间未确认",
    stepIncomplete: function (numbers) { return "步骤 " + numbers.join("·") + " 未完成 · "; },
    stepReportHint: "请查看步骤报告。",
    progressReportError: " · 进度报告错误：",
    nextStep: function (number) { return "下一步骤 " + number + " · "; },
    nextWave: function (numbers) { return "下一步骤 " + numbers + " 并行执行"; },
    chooseSteps: "请选择要执行的步骤",
    proceed: "运行下一步骤",
    chooseExecutor: "选择执行者",
    redo: "重做",
    forceAccept: "强制接受",
    accept: "接受计划",
    relayCheckingRejection: "中继 AI 正在核查驳回原因",
    relayOrganizing: "中继 AI 正在核查问题",
    commitFailedDone: "已完成 · 提交失败",
    incompleteResult: "未完成的结果",
    answered: "回答已传递",
    autoProcessing: "自动处理中",
    relayCheck: " · 中继检查",
    stoppedWaiting: "已中断的运行 · 等待恢复",
    questionWaiting: "等待回答",
    previousQuestion: "上一个问题",
    rejectionReason: "驳回原因",
    changedFiles: "目前已修改的文件："
  };

  texts.retryDialog = {
    label: "确认重做",
    close: "关闭",
    escalateResume: "提高 effort 并继续",
    escalateNew: "提高 effort 并重新开始",
    escalateLevel: function (level) { return "推荐提高一级难度（" + level + "）"; },
    previousSession: "现有会话",
    instructionHint: "将一并发送输入框中的指示。留空时沿用上次失败内容重做。",
    instructionLabel: "重做指示",
    instructionPlaceholder: "输入指示（留空则使用上次失败内容）",
    customRun: "指定运行"
  };

  texts.proposals = {
    benchFailed: "读取基准表失败",
    confirmDirect: "确认（自主）",
    confirmFirst: "确认（自动第一候选中继）",
    direct: "自主",
    directTooltip: "由 AI 自主处理。",
    customApprove: "指定批准",
    noCandidate: " · 无候选",
    applicantFallback: "申请 AI",
    remainingStaging: "存在已暂存的文件。若这些文件仍留在暂存区，将暂缓任务提交。",
    otherAttempts: count => `有 ${count} 个文件与其他计划的未完成更改重叠。原有更改将保留。`,
    planFallback: "计划",
    awaitingBadge: "等待批准",
    expand: "展开",
    collapse: "折叠",
    record: {
      pending: title => "计划「" + title + "」等待批准",
      approved: title => "✓ 计划「" + title + "」已批准",
      rejected: title => "计划「" + title + "」已取消申请",
      superseded: title => "计划「" + title + "」已修订",
      cancelled: title => "计划「" + title + "」已取消"
    },
    targetStep: "当前目标步骤：",
    stepWork: "工作内容",
    stepAcceptance: "完成后",
    executor: "实现 AI：",
    requestedStep: "待处理步骤：",
    openPlan: "查看计划书",
    pathCheckTitle: "需确认修改文件 · ",
    pathNewTitle: count => "新建文件 " + count + " 个",
    pathSources: { git: "优先使用 Git 拼写", files: "实际文件与文件夹" },
    pathStates: { new: "新建候选", case_mismatch: "需修正大小写",
      ambiguous: "存在多个候选 · 需修正", unknown: "无法确认" },
    pathCandidates: " · 实际候选：",
    pathBlocked: "需要提交反映准确路径和操作类型的修改案。应用不会自动更改批准范围。"
  };

  texts.taskWait = {
    chatDisabled: function (agent) { return "申请 AI（" + agent + "）的对话已关闭，无法传递回答"; },
    unknownAgent: "未知",
    replyGuide: function (name, model) {
      return "接收 AI：" + name + (model ? " · " + model : "") + "。请在下方对话栏选择" + (model ? "该卡片和模型" : "该卡片")
        + "并回答。达成一致后通过申请 AI 的[恢复]继续";
    }
  };

  texts.blackboard = {
    unpushedCount: count => `未推送 ${count}`,
    toggleTitle: "点击打开或关闭任务看板，左右拖动可调整宽度。",
    steps: { verified: "已完成", user_accepted: "用户接受", running: "进行中",
      verification_pending: "未确认", question: "等待回答", interrupted: "受阻",
      verification_failed: "验证失败", pending: "等待中", skipped: "已跳过" },
    closeTitle: "关闭此计划。计划书和已修改的文件将保持不变。",
    closeLockedTitle: "运行期间无法关闭计划。请先中断运行。",
    lockReason: "正在运行已批准任务",
    closeLabel: "关闭计划 · ",
    emptySection: "暂为空",
    noAiLayer: "暂无已确认的 AI 层。",
    planFileCleanup: "需要清理计划文件",
    defaultPlan: "计划",
    retryCleanup: "重试清理文件"
  };

  texts.planCards = {
    discardNotEnded: "请先中断运行并确认锁已释放，再关闭计划。",
    uncommittedError: "\n检查未提交更改失败：",
    uncommittedFiles: function (count) { return "\n此计划的运行修改的 " + count + " 个文件将保持未提交状态：\n"; },
    moreFiles: function (count) { return "\n另有 " + count + " 个"; },
    filePrefix: "文件：",
    fileMissing: "未创建",
    closeConfirm: "关闭此计划。计划书和已修改的文件不会删除或回滚，关闭后的计划无法继续。",
    planPrefix: "\n计划：",
    issuesPrefix: "\n未解决项：",
    none: "无",
    defaultTitle: "计划",
    step: function (number, title) { return "步骤 " + number + " · " + title; },
    waveRunning: function (numbers) { return "步骤 " + numbers + " 并行执行中"; },
    waveChoice: function (numbers) { return "步骤 " + numbers + " 并行执行"; },
    waveSelectAll: "全选",
    waveClearAll: "取消全选",
    waveSelected: function (count, total) { return "已选 " + count + "/" + total; },
    waveRunSteps: function (numbers) { return "步骤 " + numbers; },
    chooseExecutor: "选择执行者",
    required: "必选",
    optional: "可选",
    customInput: "手动填写",
    customInputLabel: function (question) { return question + " 手动填写"; },
    recommended: "推荐",
    reasonPrefix: "推荐依据：",
    note: "补充指示",
    notePlaceholder: "填写实现时需反映的修改事项",
    blocked: "必选决策没有推荐选项，无法批准。请检查计划书。",
    reject: "取消",
    rejectConfirm: function (title) { return "取消申请：" + title + "\n将关闭此申请。文件会保留，修改后可重新申请。"; },
    approve: "批准实现",
    starting: "准备运行中…"
  };

  texts.planFileTools = {
    loading: "读取中",
    readFailed: "读取计划文件信息失败。",
    noFile: "无 MD 文件",
    gitFailed: "Git 查询失败",
    noGit: "未使用 Git",
    uncommitted: function (changed) { return " · 未提交更改：" + (changed ? "有" : "无"); },
    retainBlocked: "无法删除处于保留状态的计划文件。",
    runningBlocked: "无法删除正在运行的计划。",
    deleteConfirm: function (path, gitStatus, closesPlan) { return "确定删除此计划文件吗？\n" + path + (gitStatus ? "\n" + gitStatus : "") + "\n保留：已关闭" + (closesPlan ? "\n关联的计划也将关闭，无法继续。" : "") + "\n仅删除计划书和关联的看板文件。应用已提交的计划书也会将删除提交到 Git。不会回滚其他已修改文件。"; },
    changeFailed: "修改文件失败",
    changeFailedPrefix: "修改文件失败：",
    infoFailed: "查询文件信息失败："
  };

  texts.planWorkspace = {
    backToChat: "返回对话",
    selectPrompt: "请选择计划书。",
    noSelectedDocument: "未选择计划书",
    noSelectedPlan: "未选择计划",
    defaultTitle: "计划书",
    hideSaveFailed: "保存隐藏已完成设置失败："
  };

  texts.planQueue = {
    queuedCount: count => `等待中的计划书 ${count}`,
    next: "后续计划",
    waiting: "等待中",
    checking: "检查中",
    decision: "需要决定",
    kept: "保留原顺序。请重新批准。",
    cancel: "取消预约。不会删除计划书。",
    after: "在上一计划之后开始",
    now: "现在开始",
    start: "立即开始",
    enqueue: "加入队列",
    remove: "移出队列"
  };
  texts.planSchedules = {
    title: "预约调用",
    afterPlan: "计划完成后",
    cancel: "取消预约",
    count: count => `等待中的预约 ${count}`
  };
  texts.planPage = {
    workspace: "计划书工作区",
    badge: "计划书",
    refresh: "刷新计划书列表和正文",
    select: "选择计划书",
    prevPage: "上一页",
    nextPage: "下一页",
    hideClosed: "隐藏已完成计划",
    close: "关闭计划书",
    body: "计划书正文",
    currentPlan: "当前计划：",
    retain: "保留",
    delete: "删除",
    chatReference: "围绕此计划对话"
  };

  texts.planSources = {
    untitled: "无标题",
    incomplete: " · 需补充",
    closed: " · 已结束",
    sourceIdentity: "计划原文 · ",
    closedNote: "已结束计划 · 保留原文",
    listFailed: "加载计划书列表失败。",
    listCursorStuck: "计划书列表游标未前进。",
    errorSuffix: "（错误）",
    noSourceId: "缺少原文标识符。",
    listChanged: "计划书列表已变更，请重新查询。",
    hiddenReplaced: "已完成计划已隐藏，已打开其他计划。",
    deletedReplaced: "原计划已删除，已打开其他计划。",
    refreshed: "计划书已刷新",
    sourceUnreadable: "无法读取计划原文。",
    noPlansGuide: "暂无计划书。可在对话中让 AI 编写计划书。",
    onlyClosedPlans: "没有进行中的计划书。取消勾选上方的「隐藏已完成计划」即可查看已完成计划。",
    sourceCursorStuck: "计划原文查询游标未前进。",
    notFound: "在列表中找不到该文档。",
    fileUnreadable: function (reason) { return "无法读取计划文件：" + reason; },
    sourceFailed: function (message) { return "查询原文失败：" + message; }
  };

})();
