from __future__ import annotations

import json
import logging
from pathlib import Path


PLUGIN_ROOTS = (".agents", ".agent")


def with_plugin_mcp(params):
    servers = _plugin_servers(Path(params["cwd"]))
    return dict(params, mcpServers=servers) if servers else params


def _warn(path, kind):
    logging.getLogger(__name__).warning("Antigravity plugin MCP skipped: %s (%s)", path, kind)


def _read_object(path):
    try:
        value = json.loads(path.read_text(encoding="utf-8-sig", errors="replace"))
        if not isinstance(value, dict):
            raise TypeError()
    except (OSError, ValueError, TypeError, RecursionError) as err:
        _warn(path, type(err).__name__)
        return None
    return value


def _search_folders(cwd):
    chain = [cwd, *cwd.parents]
    for index, folder in enumerate(chain):
        if (folder / ".git").exists():
            return chain[:index + 1]
    return [cwd]


def _plugin_folders(cwd):
    found = {}
    for base in _search_folders(cwd):
        for root in PLUGIN_ROOTS:
            plugins = base / root / "plugins"
            try:
                if not plugins.is_dir():
                    continue
                for folder in sorted(plugins.iterdir()):
                    if (folder.name not in found and (folder / "plugin.json").is_file()
                            and (folder / "mcp_config.json").is_file()
                            and folder.resolve().is_relative_to(plugins.resolve())):
                        found[folder.name] = folder
            except (OSError, RuntimeError) as err:
                _warn(plugins, type(err).__name__)
    return list(found.values())


def _user_switches():
    try:
        path = Path.home() / ".gemini/config/config.json"
        if not path.is_file():
            return {}
    except (OSError, RuntimeError):
        return {}
    value = (_read_object(path) or {}).get("plugins")
    return value if isinstance(value, dict) else {}


def _plugin_servers(cwd):
    folders = _plugin_folders(cwd)
    switches = _user_switches() if folders else {}
    servers = []
    for folder in folders:
        manifest = _read_object(folder / "plugin.json")
        if manifest is None:
            continue
        switch = switches.get(folder.name)
        if isinstance(switch, dict) and "enabled" in switch:
            if not switch["enabled"]:
                continue
        elif manifest.get("disabled") is True:
            continue
        path = folder / "mcp_config.json"
        config = _read_object(path)
        if config is None:
            continue
        entries = config.get("mcpServers", {})
        if not isinstance(entries, dict):
            _warn(path, "InvalidServerList")
            continue
        plugin = manifest.get("name")
        plugin = plugin if isinstance(plugin, str) and plugin else folder.name
        for name, entry in entries.items():
            server = _server(f"{plugin}_{name}", entry, folder)
            if server is None:
                _warn(path, "InvalidServer")
            else:
                servers.append(server)
    return servers


def _pairs(value):
    if not isinstance(value, dict) or not all(isinstance(item, str) for item in value.values()):
        return None
    return [dict(name=name, value=item) for name, item in value.items()]


def _server(name, entry, folder):
    if not isinstance(entry, dict):
        return None
    if "command" in entry:
        command, args, env = entry["command"], entry.get("args", []), _pairs(entry.get("env", {}))
        if (not isinstance(command, str) or not command or env is None or not isinstance(args, list)
                or not all(isinstance(item, str) for item in args)):
            return None
        return dict(name=name, command=_anchored(command, folder),
                    args=[_anchored(item, folder) for item in args], env=env)
    url = entry.get("url") or entry.get("serverUrl")
    headers = _pairs(entry.get("headers", {}))
    if not isinstance(url, str) or not url or headers is None:
        return None
    return dict(type="http", name=name, url=url, headers=headers)


def _anchored(value, folder):
    if Path(value).anchor or not (folder / value).is_file():
        return value
    return str(folder / value)
