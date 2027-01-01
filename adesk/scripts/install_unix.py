from __future__ import annotations

import argparse
from contextlib import ExitStack, contextmanager
import os
from pathlib import Path
import platform
import plistlib
import shlex
import shutil
import subprocess
import sys
import tempfile

if __package__:
    from . import install_release as installer
    from . import install_release_ui as setup
    from ..src import app_update
    from ..src.texts.release_messages import release_language, release_text
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    sys.path.append(str(Path(__file__).resolve().parents[1] / "src"))
    import install_release as installer
    import install_release_ui as setup
    from release_messages import release_language, release_text
    import app_update

SYSTEMS = {"linux": "linux", "darwin": "macos"}
BUNDLE_ID = "io.github.windforsea.adesk"
PYTHON = "runtime/bin/python3"
REQUIRED = ("release.json", "requirements.txt", "src/app.py", "scripts/install_unix.py", PYTHON)
CHECK_APP = "import sys; from pathlib import Path; sys.path.insert(0, str(Path.cwd().parent)); import adesk.src.app"
CHECK_WEBKIT = ("import gi; gi.require_version('Gtk', '3.0'); gi.require_version('WebKit2', '4.1'); "
                "from gi.repository import Gtk, WebKit2")
STAGING = ".install-"
FINDER_FILE = ".DS_Store"


def install_root() -> Path:
    return Path.home() / "ADesk"


def host_platform() -> str:
    return f"{SYSTEMS.get(sys.platform, sys.platform)}-{platform.machine()}"


def shortcut_path() -> Path:
    if sys.platform == "darwin":
        return Path.home() / "Applications" / "ADesk.app"
    return Path.home() / ".local" / "share" / "applications" / "adesk.desktop"


def read_package(source: Path) -> str:
    if any(not (source / name).is_file() for name in REQUIRED):
        raise ValueError(release_text("unix_package_broken"))
    release = app_update.read_release(source) or {}
    package = release.get("platform")
    if package != host_platform():
        raise ValueError(release_text("unix_package_mismatch", package=package, host=host_platform()))
    return installer.validate_tag(release.get("tag"))


@contextmanager
def app_stopped(target: Path, message_key: str):
    records = target / "records"
    with ExitStack() as held:
        for lock in (records / "app.lock", records / "update" / "session.lock"):
            if lock.is_file():
                held.enter_context(app_update.lock_file(lock, busy_key=message_key))
        yield


class WebKitError(ValueError):
    pass


def probe(product: Path, code: str, message_key: str) -> None:
    result = subprocess.run([str(product / PYTHON), "-I", "-B", "-c", code], cwd=product, capture_output=True,
                            text=True, errors="replace", timeout=120)
    if result.returncode != 0:
        lines = result.stderr.strip().splitlines()
        error = WebKitError if code == CHECK_WEBKIT else ValueError
        raise error(release_text(message_key, error=lines[-1] if lines else result.returncode))


def desktop_quote(path: Path) -> str:
    text = str(path)
    for mark in ("\\", '"', "`", "$"):
        text = text.replace(mark, "\\" + mark)
    return '"' + text.replace("\\", "\\\\").replace("%", "%%") + '"'


def desktop_entry(target: Path) -> str:
    app = target / "src" / "app.py"
    return "\n".join((
        "[Desktop Entry]", "Type=Application", "Name=ADesk",
        f"Exec={desktop_quote(target / PYTHON)} -I -B {desktop_quote(app)}",
        f"Path={target}", f"Icon={target / 'static' / 'images' / 'adesk.png'}",
        "Terminal=false", "Categories=Development;", f"StartupWMClass={app.name}", ""))


def bundle_versions(tag: str) -> tuple[str, str]:
    version = tag.lstrip("v")
    parsed = app_update.package_version(version)
    if parsed is None:
        return version, version
    short = ".".join(map(str, parsed[:3]))
    return short, ".".join(map(str, parsed)) if parsed[3] else short


def write_app_bundle(app: Path, product: Path, tag: str) -> None:
    contents = app / "Contents"
    for folder in ("MacOS", "Resources"):
        (contents / folder).mkdir(parents=True)
    shutil.copy2(product / "runtime" / "ADesk", contents / "MacOS" / "ADesk")
    shutil.copy2(product / "static" / "images" / "adesk.icns", contents / "Resources" / "adesk.icns")
    short_version, bundle_version = bundle_versions(tag)
    with (contents / "Info.plist").open("wb") as stream:
        plistlib.dump(dict(
            CFBundleName="ADesk", CFBundleDisplayName="ADesk", CFBundleIdentifier=BUNDLE_ID,
            CFBundleExecutable="ADesk", CFBundleIconFile="adesk", CFBundlePackageType="APPL",
            CFBundleShortVersionString=short_version, CFBundleVersion=bundle_version,
            LSMinimumSystemVersion="11.0", NSHighResolutionCapable=True,
            NSAppTransportSecurity=dict(NSAllowsArbitraryLoads=True)), stream)
    subprocess.run(["codesign", "--force", "--sign", "-", str(app)], check=True, capture_output=True, timeout=60)


def owned_shortcut(path: Path) -> bool:
    if path.is_symlink():
        return False
    if path.suffix != ".app":
        return path.is_file()
    try:
        with (path / "Contents" / "Info.plist").open("rb") as stream:
            return plistlib.load(stream).get("CFBundleIdentifier") == BUNDLE_ID
    except (OSError, ValueError, AttributeError):
        return False


def remove_shortcut(path: Path) -> None:
    if path.is_dir():
        shutil.rmtree(path)
    else:
        path.unlink()


def make_shortcut(folder: Path, product: Path, target: Path, tag: str) -> Path:
    made = folder / shortcut_path().name
    if sys.platform == "darwin":
        write_app_bundle(made, product, tag)
    else:
        made.write_text(desktop_entry(target), encoding="utf-8")
    return made


def place_shortcut(made: Path, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if owned_shortcut(path):
        remove_shortcut(path)
    shutil.move(made, path)


def install(source: Path, root: Path) -> Path:
    root = Path(root).resolve()
    target = root / "adesk"
    if source.resolve() == target:
        raise ValueError(release_text("unix_already_installed"))
    tag = read_package(source)
    if sys.platform == "linux":
        probe(source, CHECK_WEBKIT, "unix_webkit_missing")
    shortcut = shortcut_path()
    if os.path.lexists(shortcut) and not owned_shortcut(shortcut):
        raise ValueError(release_text("unix_shortcut_unknown", path=shortcut))
    if target.is_symlink():
        raise ValueError(release_text("install_target_link"))
    target.mkdir(parents=True, exist_ok=True)
    with installer.install_lock(target):
        (target / FINDER_FILE).unlink(missing_ok=True)
        setup.check_install_target(target)
        with app_stopped(target, "install_app_running"):
            installer.recover_install(target)
            for left in root.glob(f"{STAGING}*"):
                shutil.rmtree(left)
            with tempfile.TemporaryDirectory(prefix=STAGING, dir=root) as folder:
                staged = Path(folder) / "adesk"
                shutil.copytree(source, staged, symlinks=True)
                probe(staged, CHECK_APP, "unix_check_failed")
                made = make_shortcut(Path(folder), staged, target, tag)
                installer.replace_product(staged, target, tag)
                shutil.rmtree(installer.check_previous(target))
                place_shortcut(made, shortcut)
    return target


def uninstall(root: Path) -> tuple[Path, list[Path]]:
    target = Path(root).resolve() / "adesk"
    if target.is_symlink() or not (target / ".adesk-installed").is_file():
        raise ValueError(release_text("uninstall_not_installed", product=target))
    shortcut = shortcut_path()
    with installer.install_lock(target), app_stopped(target, "uninstall_app_running"):
        installer.recover_install(target)
        if owned_shortcut(shortcut):
            remove_shortcut(shortcut)
        previous = installer.check_previous(target)
        if previous.exists():
            shutil.rmtree(previous)
        for name in sorted(installer.MANAGED_ENTRIES, key=lambda name: name == ".adesk-installed"):
            if (target / name).exists():
                installer.remove_created(target / name, target)
        for name in (".install.lock", FINDER_FILE):
            (target / name).unlink(missing_ok=True)
    left = list(target.iterdir())
    if not left:
        target.rmdir()
        if not any(target.parent.iterdir()):
            target.parent.rmdir()
    return target, left


def report_install(target: Path) -> None:
    print(release_text("unix_install_done", tag=app_update.installed_version(target) or "", target=target,
                       shortcut=shortcut_path()))
    print(release_text("unix_uninstall_command", command=shlex.join(
        [str(target / PYTHON), str(target / "scripts" / "install_unix.py"), "--uninstall"])))


def report_uninstall(target: Path, left: list[Path]) -> None:
    print(release_text("uninstall_done"))
    records = target / "records"
    if records in left:
        print(release_text("uninstall_records_kept", path=records))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="install_unix.py")
    parser.add_argument("--uninstall", action="store_true")
    args = parser.parse_args(argv)
    root = install_root()
    with release_language(root / "adesk" / "records"):
        try:
            if args.uninstall:
                report_uninstall(*uninstall(root))
            else:
                report_install(install(Path(__file__).resolve().parents[1], root))
        except subprocess.CalledProcessError as error:
            detail = (error.stderr or b"").decode("utf-8", errors="replace").strip() or error
            print(release_text("install_failed", error=detail), file=sys.stderr)
            return 1
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            print(release_text("uninstall_failed", problem=error) if args.uninstall
                  else release_text("install_failed", error=error), file=sys.stderr)
            return 3 if isinstance(error, WebKitError) else 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
