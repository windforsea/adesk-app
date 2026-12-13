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
    from adesk.src.shell import app_events, app_resources, app_window, web_icon
    from adesk.src.shell.app_resources import FONT_ASSETS, PET_ART_NAMES, is_allowed_local_navigation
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
    from adesk.src.shell.web_workspace_layout import capture_window_bounds, configure_native_frame, restore_window_bounds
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


def pump_loop(window, controller, ready, stopped, reload=None):
    return app_events.pump_loop(window, controller, ready, stopped, app_events.pump_events, reload)


def make_save_settings_wrapper(controller, web_workspace, screen_reload=None):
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
                        return {"ok": False, "global_saved": True, "error_stage": "native_web_apply", "error": ws_res.get("error") or server_text(None, "app_web_update_failed")}
        except Exception as exc:
            return {"ok": False, "global_saved": True, "error_stage": "native_web_apply", "error": server_text(None, "app_web_update_error", exc=exc)}
        if screen_reload is not None and screen_reload.request(ui_language(get_settings(st))):
            return dict(res, screen_reload=True)
        return res
    return save_settings


def run_app(store=None, smoke_output=None, workspace_urls=None, on_started=None):
    with AppUpdate(Path(__file__).resolve().parents[1], report_error=STARTUP_LOG.step) as updates:
        return _run_app(store, smoke_output, workspace_urls, on_started, updates)


def _run_app(store, smoke_output, workspace_urls, on_started, updates):
    import webview

    controller = controller_package.LocalController(store=store)
    STARTUP_LOG.step("제어기")
    init_state = controller.get_state()
    screen_reload = app_events.ScreenReload(ui_language(get_settings(init_state)), render_html)
    html = render_html(screen_reload.language)
    stopped = threading.Event()
    ready = threading.Event()
    report_identity = make_error_reporter(controller, "app_identity")
    set_app_id(report_identity)
    window = webview.create_window(
        "ADesk", html=html, width=1280, height=800, min_size=(360, 560), text_select=True,
        frameless=True, easy_drag=False, shadow=True,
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

    save_settings = make_save_settings_wrapper(controller, web_workspace, screen_reload)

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

    expose_methods = [
        getattr(controller, method) for method in (
            "get_state", "create_chat", "select_room", "reload_state", "resolve_older_state", "open_new_state",
            "window_minimize", "window_toggle_maximize", "window_close", "window_get_state", "window_start_resize",
            "window_start_move",
            "send_message", "preview_discussion_participants", "start_discussion", "stop_run", "stop_cli", "resume_run",
            "add_attachment", "remove_attachment", "list_pending_attachments", "read_attachment", "get_message_raw_text",
            "load_older_messages",
            "save_ui_prefs", "select_folder", "clear_context",
            "reject_proposal", "review_plan", "respond_session_recommendation",
            "review_task_report", "manage_plan", "list_plan_files",
            "accept_assertion_judgment", "cancel_held_instruction",
            "set_plan_file_policy", "delete_plan_file",
            "list_plan_sources", "read_plan_source", "get_plan_source",
            "save_report_section",
            "delete_message", "delete_room", "rename_room",
            "set_room_toggle", "set_room_recipient", "set_project_toggle", "set_room_archived",
            "list_project_chats", "create_project_chat", "select_project_chat", "delete_project", "init_project_git",
            "reorder_projects", "reorder_rooms",
            "get_ai_usage_snapshot", "open_external", "reveal_path", "save_text_scale", "save_agent_profile",
            "resolve_artifact", "read_artifact_image", "read_artifact_text", "check_artifacts",
            "get_cli_setup", "run_cli_setup",
            "get_push_status", "push_project", "pull_project", "get_project_map",
            "merge_to_base", "update_from_base", "branch_detail",
            "worktree_options", "worktree_create", "worktree_open", "worktree_merge", "worktree_unlink",
            "worktree_relink", "worktree_cleanup", "worktree_reuse", "worktree_request_start", "worktree_request_cancel",
            "update_get_state", "update_start", "update_later",
            "hub_host", "hub_connect", "hub_reconnect", "hub_disconnect", "hub_stop_host",
            "hub_invite", "hub_new_code", "hub_set_region", "hub_get_state", "hub_prepare",
        )
    ]
    shutdown = AppClose(controller, window, web_workspace, stopped)
    expose_methods.extend([save_settings, set_web_workspace, get_web_workspace_state, navigate_artifact, get_pet_art, get_font_assets,
                           get_donation_art, get_sound_assets, shutdown.window_confirm_close, set_page_zoom, get_web_icon])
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
                    if not is_allowed_local_navigation(args.Uri) and not screen_reload.allow_navigation(args.Uri):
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
        if restored["maximized"]:
            window.maximize()
        controller.parts.window.set_window_maximized(restored["maximized"])
        if on_started is not None:
            threading.Thread(target=on_started, args=(window, controller, web_workspace), daemon=True).start()
            pump_loop(window, controller, ready, stopped, screen_reload)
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
        pump_loop(window, controller, ready, stopped, screen_reload)

    try:
        updates.serve(shutdown.update_close, controller.update_take_result)
        webview.start(
            started, gui="edgechromium" if sys.platform == "win32" else None,
            storage_path=str(controller.core.store.webview_cache_dir()), private_mode=True,
        )
    finally:
        stopped.set()
        if not shutdown.forced.is_set() and not shutdown.complete.is_set():
            try:
                controller.close()
            finally:
                web_workspace.close()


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
        run_app(store, args.smoke_output)
    except Exception as exc:
        report_startup_failure(exc, args.data_dir)
        sys.exit(STARTUP_FAILURE_EXIT_CODE)


if __name__ == "__main__":
    main()
