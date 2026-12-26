(function () {
  "use strict";

  const { texts } = window.ADesk;

  texts.projectTree = {
    readFailed: "Could not read the structure",
    noProject: "Select a project first",
    noMap: "mapping.adesk.md does not exist. All files show as unlisted.",
    truncated: "There are many files, so only some are shown.",
    warnings: function (count) { return count + " mapping format warning(s)"; }
  };

  texts.rooms = {
    noProject: "No project selected",
    defaultProject: "Default project",
    defaultRoom: "Chat room",
    runningBlocked: "You cannot delete items related to a running chat.",
    processUnknown: "The ownership or end state of a related process is not confirmed, so you cannot delete it.",
    refreshFailed: "Could not refresh the project list: ",
    gitInitFailed: "Git initialization failed: ",
    empty: "No chat rooms.",
    archivedCount: function (count) { return count + " archived chat(s)"; },
    titleLabel: "Chat name",
    selectFailed: "Could not select the room."
  };

  texts.roomTree = {
    failureRooms: function (count) { return count + " stopped chat(s) needing review"; },
    decisionRooms: function (count) { return count + " chat(s) waiting for your decision"; },
    unreadRooms: function (count) { return count + " chat(s) with new messages"; },
    signalFailure: "Stopped; needs review",
    signalQuestion: "Waiting for answer",
    signalBoundary: "Waiting for next step",
    signalPlan: "Waiting for approval",
    gitInitLabel: function (name) { return "Initialize Git for project " + name; },
    gitInitBlocked: "You cannot create a Git repository while the project runs or initializes.",
    gitInitHint: "Creates a Git repository in this project folder.",
    addChatComputer: "Add a new chat on this computer",
    addChatProject: "Add a new chat to this project",
    addChatComputerTip: "Opens a new chat on this computer.",
    addChatProjectTip: "Opens a new chat in this project.",
    testBadgeTip: "Tests are on. The AI checks its work with tests before it finishes.",
    judgeBadgeTip: "Judge is on. When the executing AI changes an existing test, a judge AI checks whether the change is valid.",
    projectMenu: "Project menu",
    testToggle: "Tests",
    judgeToggle: "Judge",
    archiveList: "Archived",
    delete: "Delete",
    roomsToggle: function (name, expanded) { return (expanded ? "Collapse chats of " : "Expand chats of ") + name; },
    roomMenu: "Chat room menu",
    archive: "Archive",
    unarchive: "Unarchive",
    quoteCount: function (count) { return "Checked quotes " + count; },
    autoHint: "After each step, the app checks the usage and the run AI again and continues automatically. If the plan has the basis for a question from the implementation AI, the relay AI answers and the run resumes at once. When off, the app shows the recommended answer and asks whether to continue.",
    archivedHint: "This chat is archived.",
    splitDamagedHint: "Damage was detected while splitting this chat. Archive this chat, then open a new one.",
    branchTip: function (name) { return "Branch: " + name; },
    deleteRunning: "Stop the running task and delete?",
    deletePending: function (count) { return "Reject " + count + " pending request(s) and delete?"; }
  };
})();
