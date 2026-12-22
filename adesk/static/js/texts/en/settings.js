(function () {
  "use strict";

  const { texts } = window.ADesk;

  texts.settings = {
    zoomUnsupported: "This environment does not support screen zoom.",
    zoomUnavailable: "Screen zoom is not available in this environment. ",
    textScaleSaveError: "Could not save the text size.",
    textScaleSaveFailed: "Could not save the text size: ",
    leftUrlError: "Left web address error: ",
    rightUrlError: "Right web address error: ",
    retentionInvalid: "AI work log and attachment retention (days) must be an integer of 0 or more.",
    contextWarnInvalid: "The session suggestion threshold (tokens) must be an integer of 0 or more.",
    delegationMaxRunningInvalid: "Concurrent delegations must be an integer of 1 or more.",
    saveError: "Could not save the settings.",
    nativeWebApplyError: "The settings are saved, but a temporary error occurred while applying them to the native web view: ",
    saveFailed: "Could not save the settings: ",
    claudeApiHelp: "1. At console.anthropic.com → Keys, create an API key.\n"
      + "2. Register the key in the environment variable ADESK_ANTHROPIC_API_KEY. Windows PowerShell: [Environment]::SetEnvironmentVariable('ADESK_ANTHROPIC_API_KEY', '<key>', 'User')\n"
      + "3. Turn on this switch. When the Claude subscription limit runs out, runs continue with API credit. When the limit comes back, the next run uses the subscription. You do not need to restart ADesk.",
    noRetention: "Not retained"
  };

  texts.sound = {
    muted: "Mute all sounds", volume: "Master volume", task: "Task alerts", activity: "Activity sounds", coffee: "Coffee break",
    task_volume: "Task alert volume", activity_volume: "Activity volume", coffee_volume: "Coffee volume",
    task_background_only: "Play task alerts only when the app is in the background",
    reply: "Reply ready", decision: "Decision needed", all_done: "All tasks complete",
    failure: "Failure or limit reached", hub_post: "New shared room post", thinking: "Writing", running: "Typing",
    cat_yawn: "Cat meow", preview: "Preview",
    unavailable: "Cannot play the sound. Check mute, volume and the audio device.",
    tooltip: (muted, volume) => (muted || !volume ? "Muted" : "Volume " + volume + "%") + " · Right-click for sound settings"
  };

  texts.settingsPage = {
    tabSound: "Sound",
    title: "Settings",
    tabs: "Setting categories",
    tabScreen: "Screen",
    tabWork: "Work",
    appearance: "Appearance",
    language: "Language",
    languageHint: "When you save, the screen opens again in the new language.",
    theme: "Theme",
    themeSystem: "Follow system",
    themeLight: "Light",
    themeDark: "Dark",
    themeAuto: "Auto (by time)",
    themeDaytime: "Daytime",
    themeDayStart: "Daytime start",
    themeDayEnd: "Daytime end",
    textScale: "Text size",
    textScaleHint: "Applies to the text, buttons, and spacing of the whole app screen.",
    pet: "Pet",
    petCream: "Cream Longhair (Cat)",
    petWhite: "White Shorthair (Cat)",
    petAi: "AI characters",
    petNone: "None",
    petScene: "Scenery",
    petSceneHint: "When a pet is enabled, the scenery appears behind it while a plan is running.",
    petSceneMeadow: "Meadow",
    petSceneWinter: "Winter",
    webPanel: "Web panel",
    leftUrl: "Left web address",
    leftUrlHint: "If empty, the default (Google / https://www.google.com/) applies and the View panel home button goes to this address.",
    rightUrl: "Right web address",
    rightUrlHint: "If empty, the default (Gemini / https://gemini.google.com/app) applies.",
    computer: "This computer",
    operatorName: "User name",
    startFolder: "This computer start folder",
    startFolderHint: "The folder where AIs run in this computer's chats. Only existing absolute paths are saved.",
    attentionFlash: "Taskbar alert",
    attentionFlashHint: "When the window is in the background, the ADesk taskbar button flashes for AI replies, pending approvals, questions, next-step choices, and exhausted limits. It stops when you bring the window to the front.",
    records: "Records",
    retainPlans: "Retain all plans",
    retainPlansHint: "The initial value for new plans. It does not change the retention of existing plans.",
    retention: "AI work log and attachment retention",
    retentionHint: "0 means the app does not retain them.",
    attachmentRetentionHint: "AI work logs and original attachments are not retained. Attachments and thumbnails of queued or running tasks stay.",
    days: "days",
    contextWarn: "Session suggestion threshold",
    contextWarnHint: "270,000 tokens = 270K. The app warns when the context is above the threshold. 0 turns off only the warning. The context value and the new session button stay.",
    tokens: "tokens",
    desk: "Desk behavior",
    deskGuide: "Attach Desk work guide",
    deskGuideHint: "Sends the common work guide with each AI call.",
    deskMemory: "Use Desk memory",
    deskMemoryHint: "AIs read and write memory in the set folder.",
    memoryDir: "Memory folder",
    memoryDirPlaceholder: "If empty, records/memory/ in the ADesk folder",
    installedAi: "Installed AIs",
    runRules: "Run criteria",
    claudeApiHelp: "How to use the Claude API",
    claudeApiDescription: "Get a key and register it in the environment variable ADESK_ANTHROPIC_API_KEY.",
    noKey: "No key",
    stepContinue: "Next step and executor exclusion threshold",
    stepContinueHint: "When the remaining 5-hour usage is below this value, the next step stops and that executor is excluded.",
    noOutput: "No-output alert",
    noOutputHint: "Alerts when chats, background waits, or step runs produce no output for this time. 0 turns it off.",
    seconds: "s",
    maxRunning: "Concurrent delegations",
    maxRunningHint: "The number of delegations that run at the same time in one chat room. A higher value uses up usage faster and puts more load on the PC.",
    count: "",
    reviewInterval: "Relay AI check interval",
    reviewIntervalHint: "The AI coordinating a plan step and the chat AI that delegated work check progress at this interval. Set to 0 to turn off checks.",
    save: "Save"
  };

  texts.settingsCli = {
    install: "Install",
    login: "Log in",
    installedVersion: function (version) { return "Installed version " + version; },
    actionError: "Could not run the CLI action.",
    actionFailed: "CLI action error: "
  };
})();
