(function () {
  "use strict";

  const { texts } = window.ADesk;

  texts.cliPanel = {
    stopRelayConfirm: "关闭中继 CLI 也会关闭子级 CLI。确定关闭吗？",
    stopFailed: "结束 CLI 失败。",
    waveTitle: function (steps) { return "步骤 " + steps.join("·") + " 并行执行"; },
    wavePhases: { delegate: "委派中", verify: "验证中", report: "报告中" },
    waveStop: "停止整个批次"
  };

  texts.cliTree = {
    statuses: { running: "运行中", command_wait: "后台等待", queued: "准备中", relaying: "等待中", cleanup: "清理中", ended: "清理中" }
  };

  texts.managedPrograms = {
    role: "程序",
    statuses: {
      starting: "启动中",
      running: "运行中",
      stopping: "停止中",
      exited: "已结束",
      failed: "运行失败",
      stop_failed: "停止失败"
    },
    stop: "停止",
    stopping: "停止中",
    stopIcon: "×",
    stopTarget: function (name, action) { return ["程序", name, action].filter(Boolean).join(" "); },
    stopFailed: "停止程序失败。",
    otherProject: function (project, room) { return [project, room].filter(Boolean).join(" · "); },
    requestKinds: {
      response_save_failed: "响应保存失败",
      rejected: "请求被拒绝",
      duplicate: "重复请求",
      failed: "运行失败",
      invalid: "请求格式错误",
      expired: "请求已过期",
      cancelled: "请求已取消"
    },
    reusedLabel: "已在运行",
    responseSaveFailedSuffix: "响应保存失败",
    dismiss: "关闭",
    dismissLabel: function (kind, name) { return [kind, name, "关闭"].filter(Boolean).join(" "); },
    foldMore: function (count) { return "+" + count; },
    foldToggle: function (count, expanded) { return expanded ? "折叠程序行" : "展开 " + count + " 条已折叠程序行"; },
    tooltip: {
      origin: "来源",
      purpose: "用途",
      executable: "可执行文件",
      args: "参数",
      cwd: "工作文件夹",
      pid: "PID",
      error: "错误",
      responseError: "响应保存错误"
    }
  };
})();
