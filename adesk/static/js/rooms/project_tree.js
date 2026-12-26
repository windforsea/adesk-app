(function () {
  "use strict";

  const { common, texts, rooms } = window.ADesk;

  const TEXTS = texts.projectTree;
  const expandedByRoot = new Map();
  let lastKey = null;
  let lastVersionRoot = null;
  let lastVersion = null;
  let requestId = 0;

  function renderNodes(list, nodes, expanded) {
    nodes.forEach(function (node) {
      const item = document.createElement("li");
      if (node.dir) {
        const toggle = document.createElement("button");
        toggle.type = "button";
        toggle.className = "bb-tree-toggle";
        const children = document.createElement("ul");
        function update(animate) {
          const open = expanded.has(node.path);
          toggle.setAttribute("aria-expanded", String(open));
          toggle.textContent = "";
          toggle.appendChild(common.icon(open ? "chevron-down" : "chevron-right", { size: 12 }));
          toggle.appendChild(common.icon(open ? "folder-open" : "folder", { size: 14 }));
          const label = document.createElement("span");
          label.textContent = node.name;
          label.setAttribute("data-overflow-tooltip", node.name);
          toggle.appendChild(label);
          if (!animate) {
            common.cancelSizeSlide(children, "height");
            children.hidden = !open;
            children.textContent = "";
            if (open) renderNodes(children, node.children, expanded);
            return;
          }
          if (open) {
            if (children.hidden) {
              children.textContent = "";
              renderNodes(children, node.children, expanded);
              children.hidden = false;
            }
            common.slideSize(children, "height", 0, null, { fold: "open" });
          } else {
            if (children.hidden) {
              children.textContent = "";
              return;
            }
            common.slideSize(children, "height", null, 0, {
              fold: "close",
              onComplete: function () {
                children.hidden = true;
                children.textContent = "";
              }
            });
          }
        }
        toggle.addEventListener("click", function () {
          if (expanded.has(node.path)) expanded.delete(node.path);
          else expanded.add(node.path);
          update(true);
        });
        update(false);
        item.appendChild(toggle);
        item.appendChild(children);
      } else {
        item.className = "bb-tree-file";
        const name = document.createElement("span");
        name.className = "bb-tree-name";
        if (!node.mapped) name.classList.add("bb-tree-unmapped");
        name.appendChild(common.icon("file", { size: 14 }));
        const label = document.createElement("span");
        label.textContent = node.name;
        name.appendChild(label);
        item.appendChild(name);
        if (node.mapped && node.func) {
          const func = document.createElement("span");
          func.className = "bb-tree-func";
          func.textContent = "(" + node.func + ")";
          item.appendChild(func);
        }
        item.setAttribute("data-tooltip", node.mapped && node.func ? node.name + " (" + node.func + ")" : node.name);
      }
      list.appendChild(item);
    });
  }

  function render(map, root, failed) {
    const tree = document.getElementById("bb-tree");
    const note = document.getElementById("bb-tree-note");
    const warnings = document.getElementById("bb-tree-warnings");
    const notes = [];
    if (failed) notes.push(TEXTS.readFailed);
    else if (!map) notes.push(TEXTS.noProject);
    else {
      if (!map.exists) notes.push(TEXTS.noMap);
      if (map.truncated) notes.push(TEXTS.truncated);
    }
    if (note) {
      note.textContent = notes.join("\n");
      note.hidden = notes.length === 0;
    }
    if (warnings) {
      warnings.textContent = "";
      const messages = map ? map.warnings : [];
      warnings.hidden = messages.length === 0;
      const summary = document.createElement("summary");
      summary.textContent = messages.length ? TEXTS.warnings(messages.length) : "";
      const list = document.createElement("ul");
      messages.forEach(function (message) {
        const item = document.createElement("li");
        item.textContent = message;
        list.appendChild(item);
      });
      warnings.appendChild(summary);
      warnings.appendChild(list);
    }
    if (tree) {
      tree.textContent = "";
      if (map) {
        if (!expandedByRoot.has(root)) expandedByRoot.set(root, new Set());
        renderNodes(tree, map.tree.children, expandedByRoot.get(root));
      }
    }
  }

  async function refresh(root = common.projectRoot()) {
    const id = ++requestId;
    if (!root) {
      lastVersionRoot = null;
      lastVersion = null;
      render(null, root, false);
      return;
    }
    if (root !== lastVersionRoot) {
      lastVersionRoot = null;
      lastVersion = null;
    }
    const knownVersion = lastVersion;
    let map = null;
    let failed = false;
    let result = null;
    try {
      result = knownVersion
        ? await common.invokeBridge("get_project_map", knownVersion)
        : await common.invokeBridge("get_project_map");
      if (result && result.unchanged && knownVersion) {
        if (id === requestId && root === common.projectRoot()) {
          lastVersionRoot = root;
          lastVersion = typeof result.version === "string" && result.version ? result.version : knownVersion;
        }
        return;
      }
      map = result ? result.map : null;
    } catch (err) {
      failed = true;
    }
    if (id === requestId && root === common.projectRoot()) {
      if (!failed && map && result && typeof result.version === "string" && result.version) {
        lastVersionRoot = root;
        lastVersion = result.version;
      } else {
        lastVersionRoot = null;
        lastVersion = null;
      }
      render(map, root, failed);
    }
  }

  function refreshFor(state) {
    const root = common.projectRoot(state);
    const key = common.projectRefreshKey(state);
    if (key === lastKey) return;
    lastKey = key;
    return refresh(root);
  }

  function setup() {
    window.addEventListener("focus", function () {
      if (common.projectRoot()) refresh();
    });
  }

  rooms.refreshProjectTreeFor = refreshFor;
  rooms.refreshProjectTree = refresh;
  rooms.setupProjectTree = setup;
})();
