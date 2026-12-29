(function () {
  "use strict";

  const { common, texts } = window.ADesk;
  const escapeHTML = common.escapeHTML;
  const TEXTS = texts.bridge;
  let fontAssetsLoading = null;
  let backendReady = false;
  let connecting = null;
  let connection;

  common.configureConnection = function (handlers) { connection = handlers; };
  common.configureStateCache = function (cache) { common.stateCache = cache; };
  common.isBackendReady = function () { return backendReady; };
  const connectionStatus = document.getElementById("connection-status");
  const connectionDot = document.querySelector(".status-dot");
  const connectionText = document.getElementById("connection-status-text");


  function loadFontAssets() {
    const adapter = window.pywebview && window.pywebview.api;
    if (!window.FontFace || !document.fonts || !adapter || typeof adapter.get_font_assets !== "function") {
      return Promise.resolve();
    }
    if (fontAssetsLoading) return fontAssetsLoading;
    fontAssetsLoading = (async function () {
      const assets = await adapter.get_font_assets();
      await Promise.all(assets.map(async function (asset) {
        const face = new window.FontFace(asset.family, 'url("' + asset.source + '")', {
          weight: asset.weight, style: "normal", display: "swap"
        });
        await face.load();
        document.fonts.add(face);
      }));
    })().catch(function (error) {
      console.warn("동봉 글꼴을 불러오지 못해 대체 글꼴을 사용합니다.", error);
    });
    return fontAssetsLoading;
  }

  common.isRemoteScreen = function () {
    return Boolean(document.documentElement?.getAttribute?.("data-remote"));
  };

  common.isRemotePhone = function () {
    return common.isRemoteScreen() && document.documentElement.getAttribute("data-remote-kind") !== "pc";
  };

  function isBackendRequired() {
    return Boolean(window.LOCAL_REQUIRE_BACKEND);
  }

  function isBackendWaiting() {
    return common.isBackendRequired() && !common.isBackendReady();
  }

  async function invokeBridge(method, ...args) {
    if (isBackendWaiting() && !method.startsWith("window_")) {
      throw new Error(TEXTS.notReady);
    }
    const adapter = window.pywebview && window.pywebview.api;
    if (!adapter || typeof adapter[method] !== "function") {
      throw new Error(TEXTS.missingMethod(method));
    }
    const finishCall = common.inputDelay?.trackCall(method);
    let result;
    try {
      result = await adapter[method](...args);
    } finally {
      finishCall?.(result);
    }
    if (result && result.ok === false && !(method === "select_folder" && result.cancelled === true)) {
      const error = new Error(result.error || TEXTS.requestFailed(method));
      error.result = result;
      if (result.error_code) error.code = result.error_code;
      throw error;
    }
    return result;
  }

  async function invokeBridgeOk(failText, method, ...args) {
    try {
      const res = await invokeBridge(method, ...args);
      if (res && res.ok === false) {
        common.showInputError(res.error || failText);
        return false;
      }
      return true;
    } catch (err) {
      common.showInputError((err && err.message) ? err.message : String(err));
      return false;
    }
  }

  function updateConnectionIndicator(status) {
    if (connectionStatus) connectionStatus.hidden = status === "connected";
    if (status === "connected") {
      if (connectionDot) connectionDot.className = "status-dot connected";
      if (connectionText) connectionText.textContent = TEXTS.connected;
    } else if (status === "connecting") {
      if (connectionDot) connectionDot.className = "status-dot connecting";
      if (connectionText) connectionText.textContent = TEXTS.connecting;
    } else if (status === "failed") {
      if (connectionDot) connectionDot.className = "status-dot disconnected";
      if (connectionText) connectionText.textContent = TEXTS.connectFailedStatus;
    }
  }

  function showConnectionError(msg) {
    const markup = '<span>' + escapeHTML(msg) + '</span>' +
      '<button type="button" id="btn-retry-connection" class="btn btn-xs btn-primary" style="margin-left:8px;">' + escapeHTML(TEXTS.retry) + '</button>';
    common._writeInputError(markup, true);
    const retryBtn = document.getElementById("btn-retry-connection");
    if (retryBtn) {
      retryBtn.addEventListener("click", function () {
        common.connectBackend();
      });
    }
  }

  async function requestBackendState() {
    const wasReady = backendReady;
    backendReady = false;
    updateConnectionIndicator("connecting");

    let state;
    try {
      state = await window.pywebview.api.get_state();
    } catch (err) {
      updateConnectionIndicator("failed");
      showConnectionError(TEXTS.connectFailed + (err.message || err));
      return false;
    }

    backendReady = true;
    updateConnectionIndicator("connected");
    common.clearInputError();
    try {
      connection.onState(state);
    } catch (err) {
      showConnectionError(TEXTS.renderFailed + (err.message || err));
    }
    common.loadFontAssets();
    if (!wasReady) connection.onConnected();
    return true;
  }

  common.isBackendRequired = isBackendRequired;
  common.isBackendWaiting = isBackendWaiting;
  common.invokeBridge = invokeBridge;
  common.invokeBridgeOk = invokeBridgeOk;
  common.connectBackend = function () {
    if (connecting) return connecting;
    if (!window.pywebview || !window.pywebview.api) {
      backendReady = false;
      updateConnectionIndicator("connecting");
      return Promise.resolve(false);
    }
    connecting = requestBackendState().finally(function () { connecting = null; });
    return connecting;
  };
  common.loadFontAssets = loadFontAssets;
})();
