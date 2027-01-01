(function () {
  "use strict";

  const { texts } = window.ADesk;

  texts.confirm = {
    title: "确认",
    ok: "确认",
    cancel: "取消",
    deleteRoom: "将删除此房间的对话、附件、申请、运行与委派记录以及临时文件。此操作无法恢复。确定删除吗？",
    deleteProject: "将从列表中移除此项目，并删除所有房间的对话记录、附件和运行记录（adk/chat）。此操作无法恢复。",
    deleteAll: "删除所有 ADesk 数据（整个 adk 文件夹）",
    deleteAllWarning: "此操作还会删除该文件夹中的计划书、映射表、任务列表以及手动添加的文件，无法恢复。确定删除整个文件夹吗？"
  };

  texts.validation = {
    urlWhitespace: "不能包含空格或控制字符。",
    urlFormat: "URL 格式无效。",
    urlProtocol: "仅允许 HTTP 或 HTTPS 地址。",
    urlHost: "需要填写主机名。",
    urlPort: "端口号无效。"
  };

  texts.cardParts = {
    sectionSaveFailed: "保存展开设置失败："
  };

  texts.defaults = {
    worker: "操作员"
  };

  texts.input = {
    newChatTitle: "新建对话",
    noRoom: "未选择对话房间。",
    noRecipient: "请选择接收 AI 或使用 @提及。"
  };

  texts.markdown = {
    openProjectFile: "打开项目文件："
  };

  texts.executorPick = {
    first: "第一候选",
    second: "第二候选",
    custom: "手动指定",
    company: "厂商",
    model: "模型",
    effort: "等级",
    newModel: "新模型",
    cancel: "取消"
  };

  texts.bridge = {
    notReady: "请等待后端连接就绪后重试。",
    missingMethod: function (method) { return "该功能的后端尚未连接：" + method; },
    requestFailed: function (method) { return "处理请求失败：" + method; },
    connected: "后端已连接",
    connecting: "等待连接中...",
    connectFailedStatus: "连接失败（重试）",
    retry: "重试",
    connectFailed: "后端连接失败：",
    renderFailed: "显示界面失败："
  };

  texts.layout = {
    restore: "还原",
    maximize: "最大化"
  };

  texts.app = {
    recoveryLabel: "恢复损坏的项目状态",
    recoveryText: "未能按房间拆分损坏的记录。以新状态打开时，会将原状态文件备份到 adk/chat/runtime/backups/state.damaged-<时间>.bak.json。现有房间文件夹和附件文件夹不会被删除，而是移动到 adk/chat/runtime/backups/reset-<时间>/ 下的 rooms/ 和 attachments/ 中保留。将备份复制为 adk/chat/state.json，并将 rooms/ 中的文件夹移回 adk/chat/、将 attachments/ 中的文件夹移回 adk/chat/attachments/，即可恢复原记录。备份和保留文件夹将在「运行记录保留天数」到期后清理。",
    recoveryOpen: "保留房间并以新状态打开",
    cancel: "取消",
    olderStateLabel: "检测到旧版状态文件",
    olderStateText: function (project, answers) {
      return (project ? "项目：" + project + "。" : "")
        + "检测到旧版状态文件：保留当前内容 / 使用磁盘内容。保留当前内容时会备份磁盘文件。使用磁盘内容后，对话将恢复到先前状态。"
        + (answers > 0 ? "尚未保存的 " + answers + " 条回答也将丢失。" : "");
    },
    keepCurrent: "保留当前内容",
    useDisk: "使用磁盘内容",
    storageStopped: "保存已停止，对话和更改已暂时阻止。请检查磁盘空间后重新读取状态。详细信息位于应用数据文件夹的 storage_error.log。",
    storageReload: "重新读取状态",
    closeFailed: "无法退出。",
    forceClose: "\n\n仍要退出吗？尚未保存的信息将会丢失。",
    quarantine: function (message, backupPath, quarantinePath) {
      return message + "\n原始备份：" + backupPath + "\n隔离数据：" + quarantinePath + "\n将备份复制为 state.json 即可恢复。";
    },
    webUnsupported: "当前环境不支持 Web 工作区。",
    webUnsupportedSlot: "不支持 Web 工作区的环境",
    webLoading: "加载中..."
  };

  texts.page = {
    viewLabel: "视图",
    viewWorkspace: "Web 工作区",
    planLabel: "计划书",
    badges: { Auto: "自动", Reset: "重置", Hub: "共享", Keep: "归档" },
    devVersion: "开发版",
    toggleLeft: "切换左侧面板",
    toggleLeftTip: "折叠或展开对话列表。",
    roomTitleEdit: "重命名对话",
    webControls: "Web 操作",
    planControls: "计划书操作",
    planButton: "计划书",
    mockPreview: "Mock 预览",
    windowControls: "窗口操作",
    minimize: "最小化",
    close: "关闭",
    webWorkspace: "Web 工作区",
    artifactToolbar: "产物导航",
    reload: "刷新",
    home: "主页",
    back: "后退",
    forward: "前进",
    artifactAddress: "地址或项目文件路径",
    artifactReveal: "打开位置",
    artifactExternal: "在外部浏览器中打开",
    artifactDock: "图片稿导航",
    artifactPrev: "上一个文件",
    artifactNext: "下一个文件",
    leftPanel: "房间导航",
    computerToggle: "此电脑",
    computerToggleTip: "不关联项目，直接操作整个电脑。（注意：没有工作范围限制）",
    sidebarTitle: "对话列表",
    addProjectTip: "将项目文件夹添加到对话列表。",
    addProject: "新建项目",
    settingsTip: "管理应用环境和 AI 运行设置。",
    settings: "设置",
    newChatPlaceholder: "输入对话标题 (Enter)",
    cancel: "取消",
    create: "创建",
    roomList: "房间列表",
    chatPanel: "对话正文",
    actions: "待办",
    actionsResizer: "调整待办栏高度",
    actionsResizerTip: "拖动以调整待办栏高度。拖到底部可显示全部卡片。",
    planReference: "引用计划：",
    clearPlanReference: "取消引用计划书",
    clearQuote: "清除勾选引用",
    attachments: "待发送附件",
    composerLabel: "对话输入框",
    composerPlaceholder: "输入 @cod、@clo、@agy、@grok 调用 AI",
    attachInput: "选择附件文件",
    attachTip: "将文件附加到对话中。（20MB）",
    attach: "添加附件",
    recipient: "接收 AI",
    resetTip: "任务或讨论结束后自动重置会话。",
    send: "发送",
    discussion: "多 AI 讨论",
    storageError: "保存已停止，对话和更改已暂时阻止。请检查磁盘空间或重启应用。详细信息位于应用数据文件夹的 storage_error.log。",
    blackboardStrip: "调整黑板显示与面板宽度。",
    blackboard: "黑板",
    planClose: "关闭计划",
    projectTree: "项目结构",
    usageBar: "AI 用量概览",
    discussionTitle: "选择参与 AI",
    synthesizer: "汇总担当（第 4 阶段）",
    startDiscussion: "开始讨论"
  };
})();
