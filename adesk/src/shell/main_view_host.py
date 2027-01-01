from __future__ import annotations

import logging
import sys
import time
from typing import Any, Callable, Optional

from .app_resources import MAIN_VIEW_URL, is_allowed_local_navigation

logger = logging.getLogger(__name__)

_BASE_WEBVIEW2_CLASSES: dict[int, type] = {}
_HTML_RESPONSE_HEADERS = "Content-Type: text/html; charset=utf-8\r\nCache-Control: no-store"


def _default_runtime():
    from System import Action, Text
    from System.IO import MemoryStream
    from System.Threading.Tasks import Task, TaskScheduler
    from Microsoft.Web.WebView2.Core import (
        CoreWebView2Environment,
        CoreWebView2EnvironmentOptions,
        CoreWebView2WebResourceContext,
    )

    def make_stream(html: str):
        return MemoryStream(Text.Encoding.UTF8.GetBytes(html))

    def wrap_env_callback(callback):
        return Action[Task[CoreWebView2Environment]](callback)

    return {
        "create_environment": CoreWebView2Environment.CreateAsync,
        "create_options": CoreWebView2EnvironmentOptions,
        "make_stream": make_stream,
        "get_scheduler": TaskScheduler.FromCurrentSynchronizationContext,
        "wrap_env_callback": wrap_env_callback,
        "document_context": CoreWebView2WebResourceContext.Document,
    }


def _copy_creation_properties(props: Any, options: Any) -> tuple[Any, Any, bool]:
    browser_folder = getattr(props, "BrowserExecutableFolder", None) or None
    user_data_folder = getattr(props, "UserDataFolder", None) or None
    extra_args = getattr(props, "AdditionalBrowserArguments", None)
    language = getattr(props, "Language", None)
    in_private = bool(getattr(props, "IsInPrivateModeEnabled", False))
    if extra_args:
        options.AdditionalBrowserArguments = extra_args
    if language:
        options.Language = language
    return browser_folder, user_data_folder, in_private


def build_main_webview2_class(
    base_cls: type,
    get_html: Callable[[], str],
    *,
    url: str = MAIN_VIEW_URL,
    runtime: Optional[dict[str, Any]] = None,
    on_failure: Optional[Callable[[Any], None]] = None,
) -> type:
    def failed(error):
        logger.error("WebView2 initialization failed: %s", error)
        if on_failure is not None:
            on_failure(error)

    class MainWebView2(base_cls):
        def __init__(self):
            super().__init__()
            self._env_init_started = False
            self._env_init_task = None
            self._environment = None
            self.in_private_mode = False
            self.CoreWebView2InitializationCompleted += self._on_main_core_ready

        def _runtime(self) -> dict[str, Any]:
            return runtime if runtime is not None else _default_runtime()

        def _on_main_core_ready(self, sender, args):
            if not getattr(args, "IsSuccess", False):
                failed(getattr(args, "InitializationException", None) or "unknown")
                return
            core = sender.CoreWebView2
            rt = self._runtime()
            core.AddWebResourceRequestedFilter(url + "*", rt["document_context"])
            core.WebResourceRequested += self._on_main_web_resource_requested

        def _on_main_web_resource_requested(self, sender, args):
            uri = str(getattr(getattr(args, "Request", None), "Uri", "") or "")
            if not is_allowed_local_navigation(uri):
                return
            env = self._environment or getattr(sender, "Environment", None)
            if env is None:
                return
            rt = self._runtime()
            stream = rt["make_stream"](get_html())
            args.Response = env.CreateWebResourceResponse(stream, 200, "OK", _HTML_RESPONSE_HEADERS)

        def EnsureCoreWebView2Async(self, environment=None, controllerOptions=None):
            if environment is not None:
                if controllerOptions is None:
                    return super().EnsureCoreWebView2Async(environment)
                return super().EnsureCoreWebView2Async(environment, controllerOptions)
            if self._env_init_started:
                return self._env_init_task
            self._env_init_started = True
            rt = self._runtime()
            props = getattr(self, "CreationProperties", None)
            options = rt["create_options"]()
            browser_folder, user_data_folder, in_private = _copy_creation_properties(props, options)
            self.in_private_mode = in_private
            self.CreationProperties = None
            scheduler = rt["get_scheduler"]()

            def on_env_created(task):
                if getattr(task, "IsFaulted", False) or getattr(task, "IsCanceled", False):
                    failed(getattr(task, "Exception", None) or "canceled")
                    return
                try:
                    env = task.Result
                    self._environment = env
                    ctrl_options = env.CreateCoreWebView2ControllerOptions()
                    ctrl_options.IsInPrivateModeEnabled = in_private
                    super(MainWebView2, self).EnsureCoreWebView2Async(env, ctrl_options)
                except Exception as exc:
                    failed(exc)

            env_task = rt["create_environment"](browser_folder, user_data_folder, options)
            callback = rt["wrap_env_callback"](on_env_created)
            self._env_init_task = env_task.ContinueWith(callback, scheduler)
            return self._env_init_task

    return MainWebView2


def base_webview2_class(module: Any = None) -> type:
    if module is None:
        import webview.platforms.edgechromium as module
    return _BASE_WEBVIEW2_CLASSES.get(id(module), module.WebView2)


def shared_environment(window: Any) -> tuple[Any, bool]:
    native = getattr(window, "native", None)
    browser = getattr(native, "browser", None)
    main_wv = getattr(browser, "webview", None)
    if main_wv is None:
        return None, False
    in_private = bool(getattr(main_wv, "in_private_mode", False))
    core = getattr(main_wv, "CoreWebView2", None)
    env = getattr(core, "Environment", None) if core is not None else None
    if env is None:
        env = getattr(main_wv, "_environment", None)
    return env, in_private


def watch_processes(window, update, failed):
    native = window.native
    core = native.browser.webview.CoreWebView2
    kinds = {"Browser": "browser", "Gpu": "gpu", "Renderer": "renderer"}
    env = None
    visible = None

    def visibility(*_):
        nonlocal visible
        shown = native.Visible and str(native.WindowState) != "Minimized"
        if shown == visible:
            return
        try:
            flag = "true" if shown else "false"
            core.ExecuteScriptAsync(f"window.ADesk?.common.inputDelay?.setVisible({flag})")
            visible = shown
        except Exception:
            logger.debug("WebView2 visibility unavailable")

    def changed(*_):
        try:
            processes = {int(info.ProcessId): kinds[str(info.Kind)]
                         for info in env.GetProcessInfos() if str(info.Kind) in kinds}
        except Exception:
            processes = None
        update(processes)

    def on_failure(sender, args):
        at = time.time() * 1000
        kind = str(args.ProcessFailedKind)
        try:
            reason, code = str(args.Reason), int(args.ExitCode)
        except Exception:
            reason, code = "Unknown", None
        failed(dict(at_ms=at, kind=kind, reason=reason, exit_code=code))

    core.ProcessFailed += on_failure
    native.VisibleChanged += visibility
    native.Resize += visibility
    visibility()
    try:
        env = core.Environment
        env.ProcessInfosChanged += changed
    except Exception:
        env = None
    changed()

    def disconnect():
        nonlocal env, core
        native.VisibleChanged -= visibility
        native.Resize -= visibility
        try:
            core.ProcessFailed -= on_failure
        finally:
            if env is not None:
                env.ProcessInfosChanged -= changed

    return disconnect


def install_main_view_host(
    get_html: Callable[[], str],
    *,
    url: str = MAIN_VIEW_URL,
    module: Any = None,
    runtime: Optional[dict[str, Any]] = None,
    on_failure: Optional[Callable[[Any], None]] = None,
) -> bool:
    if module is None:
        if sys.platform != "win32":
            return False
        webview_mod = sys.modules.get("webview")
        if webview_mod is not None and not hasattr(webview_mod, "__path__"):
            return False
        import webview.platforms.edgechromium as module
    mod_key = id(module)
    base_cls = _BASE_WEBVIEW2_CLASSES.setdefault(mod_key, module.WebView2)
    module.WebView2 = build_main_webview2_class(
        base_cls,
        get_html,
        url=url,
        runtime=runtime,
        on_failure=on_failure,
    )
    return True


def navigate_main_view(window: Any, url: str = MAIN_VIEW_URL) -> None:
    native = getattr(window, "native", None)

    def _navigate():
        browser = getattr(native, "browser", None)
        webview_ctrl = getattr(browser, "webview", None)
        core = getattr(webview_ctrl, "CoreWebView2", None)
        if core is not None and hasattr(core, "Navigate"):
            core.Navigate(url)
            return True
        return False

    if native is not None and getattr(native, "InvokeRequired", False) and hasattr(native, "Invoke"):
        from System import Action
        invoked = {"done": False}

        def _run():
            invoked["done"] = _navigate()

        native.Invoke(Action(_run))
        if invoked["done"]:
            return
        window.load_url(url)
        return
    if _navigate():
        return
    window.load_url(url)
