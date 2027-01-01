(function () {
  "use strict";

  const { texts } = window.ADesk;

  texts.projectTree = {
    readFailed: "未能读取结构",
    noProject: "请先选择项目",
    noMap: "未找到 mapping.adesk.md。所有文件将显示为未登记。",
    truncated: "文件较多，仅显示部分内容。",
    warnings: function (count) { return "映射表格式警告 " + count + " 条"; }
  };

  texts.rooms = {
    noProject: "未选择项目",
    defaultProject: "默认项目",
    defaultRoom: "对话房间",
    runningBlocked: "无法删除与正在运行的对话相关的项。",
    processUnknown: "未能确认相关进程的所有权或结束状态，无法删除。",
    refreshFailed: "刷新项目列表失败：",
    gitInitFailed: "Git 初始化失败：",
    empty: "暂无对话房间。",
    archivedCount: function (count) { return "已归档对话 " + count + " 个"; },
    titleLabel: "对话名称",
    selectFailed: "未能选择房间。"
  };

  texts.roomTree = {
    failureRooms: function (count) { return "已停止且需确认的对话 " + count + " 个"; },
    decisionRooms: function (count) { return "等待决定的对话 " + count + " 个"; },
    unreadRooms: function (count) { return "有新消息的对话 " + count + " 个"; },
    signalFailure: "运行已停止，需确认",
    signalQuestion: "等待回答问题",
    signalBoundary: "等待选择下一步骤",
    signalPlan: "等待批准",
    gitInitLabel: function (name) { return "初始化项目 " + name + " 的 Git"; },
    gitInitBlocked: "项目运行或初始化期间无法创建 Git 仓库。",
    gitInitHint: "在此项目文件夹中创建 Git 仓库。",
    addChatComputer: "在此电脑上新建对话",
    addChatProject: "在此项目中新建对话",
    addChatComputerTip: "在此电脑上打开新对话房间。",
    addChatProjectTip: "在此项目中打开新对话房间。",
    testBadgeTip: "已开启测试选项。AI 在完成工作前会通过测试验证。",
    projectMenu: "项目菜单",
    testToggle: "测试",
    testToggleTip: "开启后，AI 会为修改的行为编写并运行测试。后续修改破坏该行为时，可通过测试失败发现。",
    archiveList: "归档列表",
    delete: "删除",
    roomsToggle: function (name, expanded) { return (expanded ? "折叠 " : "展开 ") + name + " 对话列表"; },
    roomMenu: "对话房间菜单",
    archive: "归档",
    unarchive: "取消归档",
    quoteCount: function (count) { return "勾选引用 " + count + " 条"; },
    autoHint: "每步完成后重新判断用量和执行 AI 并自动继续。实现过程中出现问题时，中继 AI 会在批准范围内判断并继续，随后报告。关闭时会显示推荐答案并询问是否继续。",
    archivedHint: "已归档的对话。",
    splitDamagedHint: "拆分期间检测到损坏。请归档此房间后打开新对话房间。",
    branchTip: function (name) { return "分支：" + name; },
    deleteRunning: "要中断正在运行的任务并删除吗？",
    deletePending: function (count) { return "要拒绝 " + count + " 个待处理申请并删除吗？"; }
  };
})();
