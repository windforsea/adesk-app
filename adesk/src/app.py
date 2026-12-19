from __future__ import annotations

import argparse
import ctypes
import os
from pathlib import Path
import sys
import threading

if __package__ in (None, ""):
    sys.dont_write_bytecode = True
    os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))


from adesk.src.shell import app_startup
from adesk.src.shell.app_startup import (
    STARTUP_FAILURE_EXIT_CODE,
    StartupLog, argv_data_dir, default_data_dir,
)

STARTUP_LOG = StartupLog()


def show_startup_error(text):
    return app_startup.show_startup_error(text, ctypes)


def confirm_settings_recovery(data_dir=None):
    return app_startup.confirm_settings_recovery(data_dir)


def report_startup_failure(exc, data_dir=None) -> Path:
    return app_startup.report_startup_failure(
        exc, data_dir, log=STARTUP_LOG,
        get_data_dir=lambda: store_module.user_data_dir(), show_error=show_startup_error,
    )


if __name__ == "__main__":
    STARTUP_LOG.open(argv_data_dir(sys.argv[1:]) or default_data_dir())
    STARTUP_LOG.step("시작")

try:
    from adesk.src.texts import server_text
    from adesk.src.texts.release_messages import release_language, release_text
    from adesk.src.shell import app_events, app_resources, app_window, extension_panel, extension_source, extension_update, main_view_host, sleep_guard, web_icon
    from adesk.src.shell.app_resources import FONT_ASSETS, MAIN_VIEW_URL, PET_ART_NAMES, is_allowed_local_navigation
    from adesk.src.shell.app_window import APP_ID, APP_ICON, AppClose, apply_page_zoom, apply_window_icon, make_error_reporter
    from adesk.src.cli_runner import cli_paths
    from adesk.src.app_update import AppUpdate
    from adesk.src import controller as controller_package
    from adesk.src.storage import store as store_module
    from adesk.src.storage.store import LocalStore
    from adesk.src.storage.store_settings import get_settings, remember_ui_language, setting_value, ui_language
    from adesk.src.storage.ui_locale import read_ui_language
    from adesk.src.shell import web_toast as web_toast_module
    from adesk.src.shell import web_workspace as web_workspace_module
    from adesk.src.shell.web_workspace import DEFAULT_URLS
    from adesk.src.shell.web_workspace_layout import capture_window_bounds, configure_native_frame, restore_window_bounds, shared_profile_dir
except Exception as exc:
    if __name__ != "__main__":
        raise
    report_startup_failure(exc, argv_data_dir(sys.argv[1:]) or default_data_dir())
    sys.exit(STARTUP_FAILURE_EXIT_CODE)

STARTUP_LOG.step("가져오기 끝")


def set_app_id(report):
    return app_window.set_app_id(report, ctypes, APP_ID)


def get_pet_art():
    return app_resources.get_pet_art(app_resources.resource_dir(), PET_ART_NAMES)


def get_font_assets():
    return app_resources.get_font_assets(app_resources.resource_dir(), FONT_ASSETS)


def get_donation_art():
    return app_resources.get_donation_art(app_resources.resource_dir())


def get_sound_assets():
    return app_resources.get_sound_assets(app_resources.resource_dir())


def render_html(language):
    return app_resources.render_html(app_resources.resource_dir(), language)


def pump_loop(window, controller, ready, stopped, reload=None, guard=None, keep_awake=None):
    return app_events.pump_loop(
        window, controller, ready, stopped, app_events.pump_events, reload,
        sleep_guard=guard, keep_awake=keep_awake,
    )


def make_save_settings_wrapper(controller, web_workspace, screen_reload=None, extension_panel=None):
    def save_settings(payload):
        res = controller.save_settings(payload)
        if not isinstance(res, dict) or not res.get("ok"):
            if isinstance(res, dict):
                res.setdefault("global_saved", False)
                res.setdefault("error_stage", "store_save")
            return res
        try:
            st = controller.get_state()
        except Exception as exc:
            return {"ok": False, "global_saved": True, "error_stage": "get_state", "error": server_text(None, "app_state_error", exc=exc)}
        result = res
        try:
            web_urls = setting_value(st, "web_urls")
            if isinstance(web_urls, dict):
                urls_to_set = {}
                left = web_urls.get("left")
                right = web_urls.get("right")
                if left:
                    urls_to_set["chatgpt"] = left
                if right:
                    urls_to_set["gemini"] = right
                if urls_to_set:
                    ws_res = web_workspace.set_urls(urls_to_set)
                    if isinstance(ws_res, dict) and not ws_res.get("ok"):
                        result = {"ok": False, "global_saved": True, "error_stage": "native_web_apply", "error": ws_res.get("error") or server_text(None, "app_web_update_failed")}
        except Exception as exc:
            result = {"ok": False, "global_saved": True, "error_stage": "native_web_apply", "error": server_text(None, "app_web_update_error", exc=exc)}
        if extension_panel is not None and hasattr(extension_panel, "apply_settings"):
            try:
                extension_panel.apply_settings(get_settings(st))
            except Exception:
                pass
        if screen_reload is not None and screen_reload.request(ui_language(get_settings(st))):
            return dict(result, screen_reload=True)
        return result
    return save_settings


def extension_panel_state(panel):
    state = dict(panel.get_state())
    state.setdefault("applied_extension", None)
    state.setdefault("active_view", "extension")
    state.setdefault("can_switch_view", False)
    return state


def run_app(store=None, smoke_output=None, workspace_urls=None, on_started=None, recovery_notice=None):
    with AppUpdate(Path(__file__).resolve().parents[1], report_error=STARTUP_LOG.step) as updates:
        return _run_app(store, smoke_output, workspace_urls, on_started, updates, recovery_notice)


def _run_app(store, smoke_output, workspace_urls, on_started, updates, recovery_notice=None):
    import webview

    controller = controller_package.LocalController(store=store)
    STARTUP_LOG.step("제어기")
    init_state = controller.get_state()
    init_settings = get_settings(init_state)
    screen_reload = app_events.ScreenReload(ui_language(init_settings), render_html)
    report_extension_panel = make_error_reporter(controller, "extension_panel")
    extension_enabled = bool(init_settings.get("extension_panel_enabled", False))
    extension_dir = str(init_settings.get("extension_panel_dir", "") or "")
    on_extension_loaded = extension_update.apply_startup_update(
        controller.core.store.data_dir, extension_dir, extension_enabled, report_extension_panel,
    )
    ext_panel = extension_panel.ExtensionPanel(
        enabled=extension_enabled,
        extension_dir=extension_dir,
        report_error=report_extension_panel,
        data_dir=controller.core.store.data_dir,
        notify_user=lambda message: controller.core.events.put({"type": "ERROR", "error": message}),
        on_extension_loaded=on_extension_loaded,
    )
    awake_guard = sleep_guard.SleepGuard()

    def should_keep_awake():
        return bool(ext_panel.get_state().get("open")) and controller.parts.cli_runs.has_active_runs()
    use_virtual_host = main_view_host.install_main_view_host(
        screen_reload.current_html,
        extensions_enabled=ext_panel.should_enable_extensions(),
        on_env_fallback=lambda detail: report_extension_panel(
            server_text(None, "extension_panel_env_fallback", detail=detail)
        ),
    )
    if use_virtual_host:
        screen_reload.open_screen = lambda win, _html: main_view_host.navigate_main_view(win, MAIN_VIEW_URL)
        window_source = {"url": MAIN_VIEW_URL}
    else:
        screen_reload.open_screen = lambda win, html: win.load_html(html)
        window_source = {"html": render_html(screen_reload.language)}
    stopped = threading.Event()
    ready = threading.Event()
    report_identity = make_error_reporter(controller, "app_identity")
    set_app_id(report_identity)
    window = webview.create_window(
        "ADesk", width=1280, height=800, min_size=(360, 560), text_select=True,
        frameless=True, easy_drag=False, shadow=True, **window_source,
    )
    controller.parts.window.bind_window(window)
    restored = {"maximized": False}
    report_window_bounds = make_error_reporter(controller, "window_bounds")

    def apply_saved_bounds():
        try:
            saved = controller.core.store.records.pc().get("window")
            if restore_window_bounds(window, saved):
                restored["maximized"] = saved["maximized"]
        except Exception as err:
            report_window_bounds(f"창 위치를 복원하지 못했습니다: {type(err).__name__}: {err}")

    def save_window_bounds():
        try:
            bounds = capture_window_bounds(window)
            if bounds is not None:
                controller.core.store.records.save_pc(dict(window=bounds))
        except Exception as err:
            report_window_bounds(f"창 위치를 저장하지 못했습니다: {type(err).__name__}: {err}")

    window.events.before_show += apply_saved_bounds
    window.events.maximized += lambda: controller.parts.window.set_window_maximized(True)
    window.events.restored += lambda: controller.parts.window.set_window_maximized(False)
    controller.parts.window.bind_folder_dialog(lambda: window.create_file_dialog(webview.FOLDER_DIALOG))

    def emit_web_event(event):
        controller.core.events.put(event)

    init_urls = dict(DEFAULT_URLS)
    settings_web_urls = setting_value(init_state, "web_urls")
    if isinstance(settings_web_urls, dict):
        init_urls["chatgpt"] = settings_web_urls.get("left", DEFAULT_URLS["chatgpt"])
        init_urls["gemini"] = settings_web_urls.get("right", DEFAULT_URLS["gemini"])

    if workspace_urls:
        init_urls.update(workspace_urls)

    toast = web_toast_module.WebToast()
    web_workspace = web_workspace_module.WebWorkspace(
        window=window,
        data_dir=controller.core.store.data_dir,
        emit=emit_web_event,
        urls=init_urls,
        project_root=lambda: str(controller.core.root or ""),
        toast=toast,
    )

    save_settings = make_save_settings_wrapper(controller, web_workspace, screen_reload, ext_panel)

    def set_web_workspace(payload):
        return web_workspace.set_layout(payload)

    def get_web_workspace_state():
        return web_workspace.get_state()

    def navigate_artifact(payload):
        return web_workspace.navigation.command(payload)

    def set_page_zoom(scale):
        return apply_page_zoom(window, scale)

    def get_web_icon(url):
        return {"ok": True, "icon": web_icon.find_icon(url)}

    def open_extension_panel(payload):
        return ext_panel.open(payload)

    def update_extension_panel_bounds(payload):
        return ext_panel.update_bounds(payload)

    def collapse_extension_panel():
        return ext_panel.collapse()

    def get_extension_panel_state():
        return extension_panel_state(ext_panel)

    def list_chrome_extensions(current_dir=None):
        return extension_source.query_chrome_extensions(
            current_dir, lambda: setting_value(controller.get_state(), "extension_panel_dir", ""),
            data_dir=controller.core.store.data_dir,
        )

    def select_chrome_extension(payload):
        return extension_source.select_extension(payload, controller.core.store.data_dir)

    expose_methods = [getattr(controller, method) for method in controller_package.SCREEN_METHODS]
    shutdown = AppClose(controller, window, web_workspace, stopped)
    expose_methods.extend([save_settings, set_web_workspace, get_web_workspace_state, navigate_artifact, get_pet_art, get_font_assets,
                           get_donation_art, get_sound_assets, shutdown.window_confirm_close, set_page_zoom, get_web_icon,
                           open_extension_panel, update_extension_panel_bounds, collapse_extension_panel, get_extension_panel_state,
                           list_chrome_extensions, select_chrome_extension])
    window.expose(*expose_methods)
    window.events.loaded += ready.set

    def closing():
        if not shutdown.complete.is_set():
            save_window_bounds()
        return shutdown.closing()

    window.events.closing += closing

    def block_external_navigation():
        from System import Action
        native = window.native

        def attach_guard():
            try:
                wv = native.browser.webview
                wv.CoreWebView2.Settings.IsZoomControlEnabled = False
                def on_nav(sender, args):
                    if not screen_reload.allow_navigation(args.Uri) and not is_allowed_local_navigation(args.Uri):
                        args.Cancel = True
                wv.NavigationStarting += on_nav
            except Exception as err:
                controller.core.events.put({"type": "ERROR", "error": server_text(None, "app_navigation_protection", err=err)})

        native.BeginInvoke(Action(attach_guard))

    report_attention = make_error_reporter(controller, "window_attention")

    def bind_window_attention():
        from System import Action
        native = window.native

        def read_handle():
            try:
                handle = int(native.Handle.ToInt64())
                controller.parts.window.bind_attention(handle, lambda job: native.BeginInvoke(Action(job)))
                controller.parts.window.bind_decision_toast(toast.show)
            except Exception as err:
                report_attention(f"작업 표시줄 알림을 준비하지 못했습니다: {type(err).__name__}: {err}")

        native.BeginInvoke(Action(read_handle))

    def started():
        if not ready.wait(timeout=20):
            controller.core.events.put({"type": "ERROR", "error": server_text(None, "app_page_timeout")})
            return
        STARTUP_LOG.step("창 표시")
        block_external_navigation()
        bind_window_attention()
        apply_window_icon(window, report_identity)
        configure_native_frame(window)
        if recovery_notice is not None:
            title, body = recovery_notice
            try:
                from System import Action
                native = window.native

                def show_recovery_toast():
                    try:
                        toast.show(title, body, lambda: web_toast_module.activate_window(window))
                    except Exception as err:
                        STARTUP_LOG.step(f"복구 알림 실패 {type(err).__name__}")

                native.BeginInvoke(Action(show_recovery_toast))
            except Exception as err:
                STARTUP_LOG.step(f"복구 알림 실패 {type(err).__name__}")
        if restored["maximized"]:
            window.maximize()
        controller.parts.window.set_window_maximized(restored["maximized"])
        if use_virtual_host and ext_panel.active:
            ext_panel.attach(window)
        if on_started is not None:
            threading.Thread(target=on_started, args=(window, controller, web_workspace), daemon=True).start()
            pump_loop(window, controller, ready, stopped, screen_reload, awake_guard, should_keep_awake)
            return
        if smoke_output is not None:
            result = {}
            try:
                if not ready.wait(timeout=20):
                    raise TimeoutError("GUI 페이지 로딩 대기 초과")
                result_ready = threading.Event()

                def completed(value):
                    result.update(value)
                    result_ready.set()

                window.evaluate_js(
                    "new Promise(resolve => { let n=0; const timer=setInterval(async()=>{"
                    "if(window.pywebview && window.pywebview.api && window.localApp && "
                    "window.ADesk?.common?.isBackendReady()){clearInterval(timer);"
                    "try{const state=await window.pywebview.api.get_state();"
                    "const methods=['get_state','send_message','start_discussion','clear_context','review_plan','delete_message','delete_room','set_web_workspace','get_web_workspace_state','list_project_chats','create_project_chat','select_project_chat','reorder_projects','reorder_rooms','get_ai_usage_snapshot'];"
                    "const bridgeComplete=methods.every(name=>typeof window.pywebview.api[name]==='function');"
                    "const webState=await window.pywebview.api.get_web_workspace_state();"
                    "resolve({ok:bridgeComplete,state:state,title:document.title,webWorkspace:webState,bridgeComplete:bridgeComplete,uiConnected:true,"
                    "uiLanguage:document.documentElement.lang,"
                    "backendRequired:window.LOCAL_REQUIRE_BACKEND===true,"
                    "connection:document.getElementById('connection-status-text').textContent});}"
                    "catch(e){resolve({ok:false,error:String(e)});}}"
                    "else if(++n>100){clearInterval(timer);resolve({ok:false,error:'bridge timeout'});}},100);})",
                    completed,
                )
                if not result_ready.wait(timeout=20):
                    raise TimeoutError("JS bridge 왕복 대기 초과")
            except Exception as err:
                result = {"ok": False, "error": str(err)}
            shutdown.smoke_close(smoke_output, result)
            return
        threading.Thread(target=controller.update_begin_check, args=(Path(__file__).resolve().parents[1],),
                         daemon=True, name="update-check").start()
        pump_loop(window, controller, ready, stopped, screen_reload, awake_guard, should_keep_awake)

    try:
        updates.serve(shutdown.update_close, controller.update_take_result)
        profile_dir = shared_profile_dir(controller.core.store.data_dir)
        os.makedirs(profile_dir, exist_ok=True)
        webview.start(
            started, gui="edgechromium" if sys.platform == "win32" else None,
            storage_path=str(profile_dir), private_mode=False,
        )
    finally:
        stopped.set()
        cleanups = [awake_guard.release, ext_panel.close]
        if not shutdown.forced.is_set() and not shutdown.complete.is_set():
            cleanups.extend([controller.close, web_workspace.close])
        first_error = None
        for cleanup in cleanups:
            try:
                cleanup()
            except Exception as exc:
                if first_error is None:
                    first_error = exc
        if first_error is not None:
            raise first_error


def main():
    data_dir = argv_data_dir(sys.argv[1:]) or store_module.user_data_dir()
    remember_ui_language({"ui_language": read_ui_language(data_dir)})
    parser = argparse.ArgumentParser(description=server_text(None, "app_description"))
    parser.add_argument("--data-dir", type=Path, help=server_text(None, "app_data_dir_help"))
    parser.add_argument("--smoke-output", type=Path, help=server_text(None, "app_smoke_help"))
    args = parser.parse_args()
    try:
        cli_paths.add_bundled_tools_to_path()
        store = LocalStore(data_dir=args.data_dir)
        STARTUP_LOG.step("저장소")
        recovery = store.prepare_settings_startup(confirm_reset=lambda: confirm_settings_recovery(store.data_dir))
        if recovery["status"] == "cancelled":
            STARTUP_LOG.step("설정 복구 종료 선택")
            sys.exit(0)
        remember_ui_language({"ui_language": read_ui_language(store.data_dir)})
        recovery_notice = None
        if recovery["status"] == "recovered":
            STARTUP_LOG.step("설정 자동 복구")
            with release_language(store.data_dir):
                recovery_notice = (
                    release_text("settings_recovery_notice_title"),
                    release_text("settings_recovery_notice_body"),
                )
        run_app(store, args.smoke_output, recovery_notice=recovery_notice)
    except Exception as exc:
        report_startup_failure(exc, args.data_dir)
        sys.exit(STARTUP_FAILURE_EXIT_CODE)


if __name__ == "__main__":
    main()
