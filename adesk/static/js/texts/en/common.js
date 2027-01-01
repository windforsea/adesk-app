(function () {
  "use strict";

  const { texts } = window.ADesk;

  texts.confirm = {
    title: "Confirm",
    ok: "OK",
    cancel: "Cancel",
    deleteRoom: "Delete this room and all its messages, attachments, proposals, run and delegation records, and temporary files? This cannot be undone.",
    deleteProject: "Remove this project from the list and delete all rooms, attachments and run records in adk/chat. This cannot be undone.",
    deleteAll: "Delete all ADesk data (entire adk folder)",
    deleteAllWarning: "This also deletes plans, the module map, the task list and any files you added to this folder. This cannot be undone. Delete the entire folder?"
  };

  texts.validation = {
    urlWhitespace: "The address cannot contain spaces or control characters.",
    urlFormat: "The URL format is not valid.",
    urlProtocol: "Only HTTP or HTTPS addresses are allowed.",
    urlHost: "A host name is required.",
    urlPort: "The port number is not valid."
  };

  texts.cardParts = {
    sectionSaveFailed: "Could not save the expand setting: "
  };

  texts.defaults = {
    worker: "Worker"
  };

  texts.input = {
    newChatTitle: "New chat",
    noRoom: "No chat room is selected.",
    noRecipient: "Select a recipient AI or add an @mention."
  };

  texts.markdown = {
    openProjectFile: "Open project file: "
  };

  texts.executorPick = {
    first: "1st choice",
    second: "2nd choice",
    custom: "Custom",
    company: "Company",
    model: "Model",
    effort: "Level",
    newModel: "New",
    cancel: "Cancel"
  };

  texts.bridge = {
    notReady: "Wait for the backend connection, then try again.",
    missingMethod: function (method) { return "The backend for this function is not connected yet: " + method; },
    requestFailed: function (method) { return "Could not process the request: " + method; },
    connected: "Backend connected",
    connecting: "Waiting for connection...",
    connectFailedStatus: "Connection failed (retrying)",
    retry: "Retry",
    connectFailed: "Backend connection failed: ",
    renderFailed: "Could not display the screen: "
  };

  texts.layout = {
    restore: "Restore",
    maximize: "Maximize"
  };

  texts.app = {
    recoveryLabel: "Recover damaged project state",
    recoveryText: "Could not separate the damaged records by chat room. If you open a new state, the app backs up the original state file to adk/chat/runtime/backups/state.damaged-<time>.bak.json. The app does not delete the existing chat room folders and attachment folders. It moves them to rooms/ and attachments/ in adk/chat/runtime/backups/reset-<time>/. To restore the original records, copy the backup to adk/chat/state.json, move the folders in rooms/ to adk/chat/, and move the folders in attachments/ to adk/chat/attachments/. The app deletes the backup and the preserved folders after the \"Run record retention days\" period.",
    recoveryOpen: "Keep chat rooms and open a new state",
    cancel: "Cancel",
    olderStateLabel: "Older state file found",
    olderStateText: function (project, answers) {
      return (project ? "Project: " + project + ". " : "")
        + "Older state file found: keep current content / use disk content. If you keep the current content, the app backs up the disk file. If you use the disk content, the chats change to the earlier state."
        + (answers > 0 ? " You also lose " + answers + (answers === 1 ? " answer that is" : " answers that are") + " not saved yet." : "");
    },
    keepCurrent: "Keep current content",
    useDisk: "Use disk content",
    storageStopped: "Saving stopped, so chats and changes are blocked for now. Check the disk space, then reload the state. Details are in storage_error.log in the app data folder.",
    storageReload: "Reload state",
    closeFailed: "Could not close the app.",
    forceClose: "\n\nClose anyway? Information that is not saved yet will be lost.",
    quarantine: function (message, backupPath, quarantinePath) {
      return message + "\nOriginal backup: " + backupPath + "\nQuarantined data: " + quarantinePath + "\nCopy the backup to state.json to restore it.";
    },
    webUnsupported: "This environment does not support the web workspace.",
    webUnsupportedSlot: "Web workspace not supported",
    webLoading: "Loading..."
  };

  texts.page = {
    viewLabel: "View",
    viewWorkspace: "View Workspace",
    planLabel: "Plan",
    badges: { Auto: "Auto", Reset: "Reset", Hub: "Hub", Keep: "Keep" },
    devVersion: "Dev build",
    toggleLeft: "Toggle left panel",
    toggleLeftTip: "Collapses or expands the chat list.",
    roomTitleEdit: "Rename chat",
    webControls: "Web controls",
    planControls: "Plan controls",
    planButton: "Plan",
    mockPreview: "Mock preview",
    windowControls: "Window controls",
    minimize: "Minimize",
    close: "Close",
    webWorkspace: "Web workspace",
    artifactToolbar: "Artifact navigation",
    reload: "Reload",
    home: "Home",
    back: "Back",
    forward: "Forward",
    artifactAddress: "Address or project file path",
    artifactReveal: "Open location",
    artifactExternal: "Open in external browser",
    artifactDock: "Image draft navigation",
    artifactPrev: "Previous file",
    artifactNext: "Next file",
    leftPanel: "Chat room navigation",
    computerToggle: "This computer",
    computerToggleTip: "Works on your whole computer without a project. (Caution: the work scope has no limit.)",
    sidebarTitle: "Chats",
    addProjectTip: "Adds a project folder to the chat list.",
    addProject: "New project",
    settingsTip: "Manages app and AI run settings.",
    settings: "Settings",
    newChatPlaceholder: "Enter a chat title (Enter)",
    cancel: "Cancel",
    create: "Create",
    roomList: "Chat room list",
    chatPanel: "Chat",
    actions: "To do",
    actionsResizer: "Resize the to-do area",
    actionsResizerTip: "Drag to change the height of the to-do area. Drag to the bottom to show all cards.",
    planReference: "Plan reference:",
    clearPlanReference: "Remove plan reference",
    clearQuote: "Clear checked quotes",
    attachments: "Pending attachments",
    composerLabel: "Message input",
    composerPlaceholder: "Use @cod, @clo, @agy, or @grok to call an AI",
    attachInput: "Select files to attach",
    attachTip: "Attaches files to the chat. (20 MB)",
    attach: "Attach file",
    recipient: "Recipient AI",
    resetTip: "Resets the session automatically after a task or discussion ends.",
    send: "Send",
    discussion: "Multi-AI discussion",
    storageError: "Saving stopped, so chats and changes are blocked for now. Check the disk space or restart the app. Details are in storage_error.log in the app data folder.",
    blackboardStrip: "Shows the blackboard and adjusts the panel width.",
    blackboard: "Blackboard",
    planClose: "Close plan",
    projectTree: "Project structure",
    usageBar: "AI usage",
    discussionTitle: "Select AI participants",
    synthesizer: "Synthesizer (stage 4)",
    startDiscussion: "Start discussion"
  };
})();
