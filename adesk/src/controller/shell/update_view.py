from __future__ import annotations

from ...texts import server_text
from pathlib import Path
import threading

from ... import app_update
from ...shell import release_check
from ...storage.store_settings import get_settings, ui_language


class WindowUpdateView:
    def _update_lock(self):
        lock = getattr(self, "_update_view_lock", None)
        if lock is None:
            lock = self._update_view_lock = threading.RLock()
        return lock

    def _update_view(self):
        view = getattr(self, "_update_state", None)
        if view is None:
            view = self._update_state = dict(phase="none", version="", current="", received=0, total=0,
                                             error="", notice="", blockers=[], command="")
        return view

    def _update_emit(self):
        with self._update_lock():
            snapshot = dict(self._update_view())
            snapshot["blockers"] = list(snapshot["blockers"])
        self.core.events.put({"type": "UPDATE_STATE", "update": snapshot})

    def _update_record(self, message):
        self.core.store.records.error("update_check", message, project_root=getattr(self.core, 'root', None))

    def update_begin_check(self, product, base=None):
        product = Path(product)
        current = app_update.installed_version(product)
        if current is None:
            return
        self._update_product = product
        self.update_take_result(product)
        try:
            base = release_check.channel_url() if base is None else base
            latest = release_check.fetch_latest(base)
            platform = app_update.package_platform(product)
        except Exception as exc:
            self._update_record(f"최신 버전을 확인하지 못했습니다: {type(exc).__name__}: {exc}")
            return
        command = ""
        version, total = latest["tag"], latest["size"]
        if platform is not None:
            package = latest.get("packages", {}).get(platform)
            if package is None:
                return
            version = package.get("tag", latest["tag"])
            new_version = app_update.package_version(version)
            old_version = app_update.package_version(current)
            if new_version is None or old_version is None or new_version <= old_version:
                return
            total = package["size"]
            command = release_check.install_command(package)
        elif not release_check.is_newer(latest, current):
            return
        with self._update_lock():
            if not command:
                self._update_base, self._update_latest = base, latest
            self._update_view().update(phase="offer", version=version, current=current, command=command,
                                       received=0, total=total, error="")
        self._update_emit()

    def update_take_result(self, product):
        product = Path(product)
        with self._update_lock():
            try:
                success, notice = release_check.take_result_notice(product)
            except Exception as exc:
                self._update_record(f"업데이트 결과를 읽지 못했습니다: {type(exc).__name__}: {exc}")
                return
            if not notice:
                return
            view = self._update_view()
            if not success and view["phase"] in ("started", "waiting", "failed"):
                view.update(phase="failed", error=notice, notice="", blockers=[])
            else:
                view["notice"] = notice
        self._update_emit()

    def update_waiting(self, blockers):
        with self._update_lock():
            self._update_view().update(phase="waiting", blockers=list(blockers), error="")
        self._update_emit()

    def update_failed(self, reason):
        with self._update_lock():
            view = self._update_view()
            if view["phase"] == "failed":
                return
            view.update(phase="failed", error=server_text(None, "update_failed_detail", detail=reason), notice="", blockers=[])
        self._update_emit()

    def update_get_state(self):
        with self._update_lock():
            view = dict(self._update_view())
            view["blockers"] = list(view["blockers"])
            return {"ok": True, "update": view}

    def update_later(self):
        with self._update_lock():
            view = self._update_view()
            if view["phase"] in ("offer", "failed"):
                view["phase"] = "none"
            view["notice"] = ""
        self._update_emit()
        return self.update_get_state()

    def update_start(self):
        with self._update_lock():
            view = self._update_view()
            if view["phase"] not in ("offer", "failed") or getattr(self, "_update_latest", None) is None:
                return {"ok": False, "error": server_text(None, "update_none_to_start")}
            view.update(phase="downloading", received=0, error="", notice="", blockers=[])
        self._update_emit()
        threading.Thread(target=self._update_run, daemon=True, name="update-download").start()
        return self.update_get_state()

    def _update_progress(self, received, total):
        with self._update_lock():
            view = self._update_view()
            before = view["received"] * 100 // max(total, 1)
            view.update(received=received, total=total)
            changed = received * 100 // max(total, 1) != before or received == total
        if changed:
            self._update_emit()

    def _update_notes(self, latest):
        settings = get_settings(getattr(self.core, "state", None))
        if ui_language(settings) != "ko" and latest.get("notes_en"):
            return latest["notes_en"]
        return latest.get("notes")

    def _update_run(self):
        latest, product = self._update_latest, self._update_product
        try:
            archive = release_check.download_release(self._update_base, latest, product, self._update_progress)
            try:
                release_check.start_worker(product, archive, latest["tag"], self._update_notes(latest))
            except BaseException:
                archive.unlink(missing_ok=True)
                raise
        except Exception as exc:
            with self._update_lock():
                self._update_view().update(phase="failed", error=server_text(None, "update_failed_detail", detail=exc))
            self._update_emit()
            return
        with self._update_lock():
            self._update_view().update(phase="started", notice=server_text(None, "update_started"))
        self._update_emit()
