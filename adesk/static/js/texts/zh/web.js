(function () {
  "use strict";

  const { texts } = window.ADesk;

  texts.artifacts = {
    statuses: { missing: "文件已被删除或尚未创建。",
      preview_missing: "源文件所在文件夹中缺少所需的预览文件。",
      preview_stale: "预览比源文件旧，尚未确认内容一致。",
      directory: "文件夹无法作为预览显示。", error: "无法读取文件。" },
    loading: "加载中",
    original: "原文件：",
    compare: "比较",
    compareOnTooltip: "结束比较并仅显示选中的一张图片。",
    compareOffTooltip: "此模式会将主窗口中选中的图片添加到比较列表。",
    compareEmpty: "请点击主窗口中的图片链接以添加到比较。",
    zoomIn: "放大图片",
    zoomOut: "缩小图片",
    zoomInTooltip: "放大（向上滚动滚轮）\n拖动以移动 · 双击以适应窗口",
    zoomOutTooltip: "缩小（向下滚动滚轮）\n拖动以移动 · 双击以适应窗口",
    removeCompare: "从比较中移除",
    addressUnsupported: "地址栏不支持显示此格式。",
    compareLimit: "图片比较最多支持 64 张。"
  };

  texts.remoteViewer = {
    button: "查看产物",
    title: "产物",
    list: "产物列表",
    zoomIn: "放大",
    zoomOut: "缩小",
    retry: "重试",
    empty: "此对话中没有可查看的产物。",
    unsupported: "远程界面无法打开此格式。"
  };

  texts.webWorkspace = {
    layoutFailed: "Web 界面布局失败",
    geminiButton: "Gemini"
  };
})();
