import json
from pathlib import Path
import re
import sys

from ..fileio import atomic_text
from .app_resources import MAIN_VIEW_URL
from .extension_source import extension_copy_root


_SCRIPT = "adesk_tab_redirect.js"
_WRAPPER = "adesk_tab_redirect_sw.js"
_WORKER = re.compile(r'"service_worker"\s*:\s*')


def build_tab_redirect_script(main_url: str = MAIN_VIEW_URL) -> str:
    return """(() => {
  const prefix = %s;
  const {tabs, windows} = chrome;
  if (!tabs?.query) return;
  const rawQuery = tabs.query.bind(tabs);
  const rawUpdate = tabs.update?.bind(tabs);
  const rawSend = chrome.debugger?.sendCommand?.bind(chrome.debugger);
  const rawDetach = chrome.debugger?.detach?.bind(chrome.debugger);
  let realId = null;
  let virtualId = null;
  const isMain = tab => tab?.url?.startsWith(prefix) || tab?.pendingUrl?.startsWith(prefix);
  function track(tab) {
    if (!tab) return null;
    if (realId !== tab.id) {
      realId = tab.id;
      if (virtualId == null || virtualId < tab.id) virtualId = tab.id;
    }
    return tab;
  }
  const toReal = id => (virtualId != null && id === virtualId ? realId : id);
  const toRealIds = ids => (Array.isArray(ids) ? ids.map(toReal) : toReal(ids));
  const toVirt = id => (realId != null && id === realId ? virtualId : id);
  const mapTab = tab => (tab && realId != null && tab.id === realId ? {...tab, id: virtualId} : tab);
  const mapWin = win => (win && Array.isArray(win.tabs) ? {...win, tabs: win.tabs.map(mapTab)} : win);
  const mapTargetIn = target => (target && typeof target === "object" && "tabId" in target
    ? {...target, tabId: toReal(target.tabId)} : target);
  const mapTargetOut = target => (target && typeof target === "object" && "tabId" in target
    ? {...target, tabId: toVirt(target.tabId)} : target);
  const mapDetailsOut = details => {
    if (!details || typeof details !== "object") return details;
    const out = {...details};
    if ("tabId" in out) out.tabId = toVirt(out.tabId);
    if ("sourceTabId" in out) out.sourceTabId = toVirt(out.sourceTabId);
    return out;
  };
  function watch(event, mapArgs) {
    const listeners = new Map();
    if (event?.addListener) {
      const add = event.addListener.bind(event);
      const drop = event.removeListener?.bind(event);
      event.addListener = listener => {
        if (listeners.has(listener)) return;
        const wrapped = mapArgs ? (...args) => listener(...mapArgs(args)) : listener;
        listeners.set(listener, wrapped);
        return add(wrapped);
      };
      if (drop) {
        event.removeListener = listener => {
          const wrapped = listeners.get(listener) ?? listener;
          listeners.delete(listener);
          return drop(wrapped);
        };
      }
    }
    return (...args) => {
      for (const listener of [...listeners.keys()]) {
        try { listener(...args); } catch {}
      }
    };
  }
  function wrap(api, name, mapArgs, mapRes) {
    if (!api?.[name]) return;
    const original = api[name].bind(api);
    api[name] = (...args) => {
      const callback = typeof args.at(-1) === "function" ? args.at(-1) : null;
      const callArgs = callback ? args.slice(0, -1) : args;
      const mapped = mapArgs ? mapArgs(callArgs) : callArgs;
      if (callback) return original(...mapped, value => callback(mapRes ? mapRes(value) : value));
      const res = original(...mapped);
      return mapRes && res?.then ? res.then(mapRes) : (mapRes ? mapRes(res) : res);
    };
  }
  const fireCreated = watch(tabs.onCreated, ([tab]) => [mapTab(tab)]);
  const fireActivated = watch(tabs.onActivated, ([info]) => [mapDetailsOut(info)]);
  const fireRemoved = watch(tabs.onRemoved, ([id, info]) => [toVirt(id), info]);
  watch(tabs.onUpdated, ([id, info, tab]) => [toVirt(id), info, mapTab(tab)]);
  watch(tabs.onReplaced, ([added, removed]) => [toVirt(added), toVirt(removed)]);
  const fireDetached = watch(chrome.debugger?.onDetach, ([src, reason]) => [mapTargetOut(src), reason]);
  watch(chrome.debugger?.onEvent, ([src, method, params]) => [mapTargetOut(src), method, params]);
  for (const name of ["onBeforeNavigate", "onCommitted", "onCompleted", "onErrorOccurred",
    "onCreatedNavigationTarget", "onDOMContentLoaded", "onHistoryStateUpdated", "onReferenceFragmentUpdated"]) {
    watch(chrome.webNavigation?.[name], ([details]) => [mapDetailsOut(details)]);
  }
  wrap(tabs, "query", null, list => (Array.isArray(list) ? list.map(t => mapTab(isMain(t) ? track(t) : t)) : list));
  for (const name of ["get", "update", "reload", "discard"]) {
    wrap(tabs, name, ([id, ...rest]) => [toReal(id), ...rest], mapTab);
  }
  wrap(tabs, "sendMessage", ([id, ...rest]) => [toReal(id), ...rest]);
  wrap(tabs, "group", ([opts, ...rest]) => [
    opts && typeof opts === "object" && "tabIds" in opts ? {...opts, tabIds: toRealIds(opts.tabIds)} : opts,
    ...rest
  ]);
  wrap(tabs, "ungroup", ([ids, ...rest]) => [toRealIds(ids), ...rest]);
  for (const name of ["get", "getLastFocused", "getCurrent"]) {
    wrap(windows, name, null, mapWin);
  }
  wrap(windows, "getAll", null, list => (Array.isArray(list) ? list.map(mapWin) : list));
  for (const name of ["attach", "detach", "sendCommand"]) {
    wrap(chrome.debugger, name, ([target, ...rest]) => [mapTargetIn(target), ...rest]);
  }
  wrap(chrome.debugger, "getTargets", null, list => (Array.isArray(list) ? list.map(mapTargetOut) : list));
  for (const name of ["executeScript", "insertCSS", "removeCSS"]) {
    wrap(chrome.scripting, name, ([inj, ...rest]) => [
      inj && typeof inj === "object" && inj.target ? {...inj, target: mapTargetIn(inj.target)} : inj,
      ...rest
    ]);
  }
  const mapRule = rule => {
    if (!rule?.condition) return rule;
    const cond = {...rule.condition};
    if (Array.isArray(cond.tabIds)) cond.tabIds = cond.tabIds.map(toReal);
    if (Array.isArray(cond.excludedTabIds)) cond.excludedTabIds = cond.excludedTabIds.map(toReal);
    return {...rule, condition: cond};
  };
  wrap(chrome.declarativeNetRequest, "updateSessionRules", ([opts, ...rest]) => [
    opts?.addRules ? {...opts, addRules: opts.addRules.map(mapRule)} : opts,
    ...rest
  ]);
  function notifyOpened(tab) {
    const vTab = mapTab(tab);
    fireCreated(vTab);
    fireActivated({tabId: vTab.id, windowId: vTab.windowId});
    return vTab;
  }
  async function release(tab) {
    const closedId = virtualId ?? tab.id;
    const realTarget = {tabId: tab.id};
    try {
      if (rawSend) {
        const {frameTree} = await rawSend(realTarget, "Page.getFrameTree");
        const world = await rawSend(realTarget, "Page.createIsolatedWorld",
          {frameId: frameTree.frame.id, worldName: "muse-takeover"});
        await rawSend(realTarget, "Runtime.evaluate", {expression: "globalThis.__museTakeover?.dispose?.()",
          contextId: world.executionContextId});
      }
    } catch {}
    let detached = false;
    try {
      if (rawDetach) {
        await rawDetach(realTarget);
        detached = true;
      }
    } catch {}
    if (detached) fireDetached({tabId: closedId}, "target_closed");
    fireRemoved(closedId, {windowId: tab.windowId, isWindowClosing: false});
    virtualId = closedId + 1;
  }
  async function mainTab() {
    try {
      return track((await rawQuery({})).find(isMain) ?? null);
    } catch {
      return null;
    }
  }
  function redirect(api, name, handle) {
    if (!api?.[name]) return;
    const original = api[name].bind(api);
    api[name] = (...args) => {
      const callback = typeof args.at(-1) === "function" ? args.at(-1) : null;
      const result = mainTab().then(tab => {
        if (!tab) return original(...args);
        return handle(tab, args, original, value => callback ? callback(value) : value);
      });
      if (!callback) return result;
    };
  }
  redirect(tabs, "create", async (tab, args, original, done) => {
    try { if (rawUpdate) await rawUpdate(tab.id, {active: true}); } catch {}
    return done(notifyOpened(tab));
  });
  redirect(windows, "create", async (tab, args, original, done) => {
    let win;
    try { win = await windows.get(tab.windowId, {populate: true}); } catch {}
    const vTab = notifyOpened(tab);
    return done(win ? mapWin(win) : {id: tab.windowId, tabs: [vTab]});
  });
  redirect(tabs, "remove", async (tab, [ids, ...rest], original, done) => {
    const isMainId = id => id === tab.id || (virtualId != null && id === virtualId);
    if (!Array.isArray(ids)) {
      if (!isMainId(ids)) return original(ids, ...rest);
      await release(tab);
      return done();
    }
    const others = ids.filter(id => !isMainId(id));
    if (others.length < ids.length) await release(tab);
    return others.length ? original(others, ...rest) : done();
  });
})();
""" % json.dumps(main_url)


def _wrapper(original, module):
    worker = json.loads(original)
    if not isinstance(worker, str) or not worker or worker in (_WRAPPER, _SCRIPT):
        raise ValueError("background.service_worker")
    if module:
        start = f"import './{_SCRIPT}';\nimport {json.dumps('./' + worker.removeprefix('./').lstrip('/'))};"
    else:
        start = f"importScripts('{_SCRIPT}', {json.dumps(worker)});"
    return f"{original};\n{start}\n"


def _install(script, wrapper, content, manifest, changed):
    created = []
    try:
        for path, text in ((script, build_tab_redirect_script()), (wrapper, content)):
            with path.open("x", encoding="utf-8", errors="replace", newline="") as output:
                created.append(path)
                output.write(text)
        atomic_text(manifest, changed)
    except OSError:
        for path in created:
            path.unlink(missing_ok=True)
        raise


def _sync(directory, enabled):
    manifest = directory / "manifest.json"
    if manifest.is_symlink():
        raise ValueError(str(manifest))
    raw = manifest.read_bytes()
    text = raw.decode(encoding="utf-8", errors="replace")
    if text.encode("utf-8") != raw:
        raise ValueError(str(manifest))
    data = json.loads(text.removeprefix("\ufeff"))
    background = data.get("background") if isinstance(data, dict) else None
    if not isinstance(background, dict) or not background.get("service_worker"):
        return
    worker = background["service_worker"]
    if not enabled and worker != _WRAPPER:
        return
    matches = list(_WORKER.finditer(text))
    if len(matches) != 1 or not isinstance(worker, str):
        raise ValueError(f"{manifest}: background.service_worker")
    start = matches[0].end()
    value, end = json.JSONDecoder().raw_decode(text, start)
    if value != worker:
        raise ValueError(f"{manifest}: background.service_worker")
    script, wrapper = directory / _SCRIPT, directory / _WRAPPER
    module = background.get("type") == "module"
    if worker == _WRAPPER:
        content = wrapper.read_text(encoding="utf-8", errors="replace")
        original = content.partition("\n")[0].removesuffix(";")
        if content != _wrapper(original, module) or script.is_symlink() or wrapper.is_symlink():
            raise ValueError(str(wrapper))
        if enabled:
            current = build_tab_redirect_script()
            if not script.is_file() or script.read_text(encoding="utf-8", errors="replace") != current:
                atomic_text(script, current)
            return
        atomic_text(manifest, text[:start] + original + text[end:])
        wrapper.unlink()
        script.unlink(missing_ok=True)
    elif enabled:
        changed = text[:start] + json.dumps(_WRAPPER) + text[end:]
        _install(script, wrapper, _wrapper(text[start:end], module), manifest, changed)


def sync_tab_redirect(data_dir, extension_dir, enabled, report_error):
    if sys.platform != "win32" or not extension_dir:
        return True
    try:
        root = extension_copy_root(data_dir)
        directory = Path(extension_dir)
        if directory.parent != root or directory.resolve() != directory:
            return True
        _sync(directory, enabled)
    except (OSError, ValueError, RuntimeError) as exc:
        report_error(f"{_SCRIPT}: {exc}")
        return False
    return True
