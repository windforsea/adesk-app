(function () {
  "use strict";
  const { common, pet } = window.ADesk;
  const DEFAULT_SCENE = "winter";
  const motion = common.reducedMotionQuery();
  const foldTimers = new WeakMap();

  function pauseWhenFolded(scene) {
    window.clearTimeout(foldTimers.get(scene));
    foldTimers.delete(scene);
    if (!scene.classList.contains("is-raised")) scene.classList.add("is-folded");
  }

  const roundTree = (right, width, height) => `
    <svg style="right: ${right}px" width="${width}" height="${height}" viewBox="0 0 30 34">
      <path class="pet-scene-wood" d="M13 34V15h4v19Z"/>
      <path class="pet-scene-leaf" d="M15 2a8 8 0 0 1 8 7 8 8 0 0 1-1 16H8A8 8 0 0 1 7 9a8 8 0 0 1 8-7Z"/>
      <path class="pet-scene-leaf-light" d="M14 5a6 6 0 0 0-5 6 6 6 0 0 0 0 11h4a8 8 0 0 1 0-12Z"/>
    </svg>`;
  const pineTree = (right, width, height) => `
    <svg style="right: ${right}px" width="${width}" height="${height}" viewBox="0 0 24 33">
      <path class="pet-scene-wood" d="M10 33V19h4v14Z"/>
      <path class="pet-scene-leaf" d="M12 0 20 13h-3l6 11H1l6-11H4Z"/>
      <path class="pet-scene-leaf-light" d="M12 0v24H1l6-11H4Z"/>
    </svg>`;
  const bush = (right, width, height) => `
    <svg style="right: ${right}px" width="${width}" height="${height}" viewBox="0 0 30 14">
      <path class="pet-scene-leaf" d="M0 14v-2a5 5 0 0 1 7-5 7 7 0 0 1 13-3 6 6 0 0 1 10 5v5Z"/>
      <path class="pet-scene-leaf-light" d="M0 14v-2a5 5 0 0 1 7-5 7 7 0 0 1 9-5 9 9 0 0 0-4 12Z"/>
    </svg>`;

  const leftScenery = [
    roundTree(386, 28, 32), bush(481, 30, 14), pineTree(589, 19, 26),
    roundTree(683, 23, 26), pineTree(797, 24, 33), bush(885, 23, 11),
    roundTree(984, 29, 33), pineTree(1089, 22, 30), roundTree(1181, 24, 27),
    bush(1293, 27, 13), pineTree(1382, 20, 28), roundTree(1485, 28, 32),
    pineTree(1599, 24, 33), bush(1690, 28, 13), roundTree(1793, 25, 28),
    pineTree(1888, 19, 26), roundTree(1999, 29, 33), bush(2090, 25, 12),
    pineTree(2195, 22, 30), roundTree(2287, 26, 29), pineTree(2380, 23, 32),
    roundTree(2467, 22, 25), bush(2550, 28, 13),
  ].join("");

  const meadowMarkup = `
    <div class="pet-scene-grass"></div>
    ${leftScenery}
    ${roundTree(100, 21, 24)}
    ${pineTree(207, 18, 25)}
    ${roundTree(285, 23, 26)}
    ${pineTree(350, 22, 30)}
    <svg style="right: 79px" width="18" height="8" viewBox="0 0 18 8">
      <path class="pet-scene-leaf" d="M3 8 1 4l4 2 2 2Zm7 0 2-5 3-1-2 6Z"/>
      <circle class="pet-scene-flower" cx="4" cy="3" r="2"/>
      <circle class="pet-scene-bloom" cx="14" cy="2.5" r="2.5"/>
    </svg>
    <svg style="right: 170px" width="20" height="9" viewBox="0 0 20 9">
      <path class="pet-scene-leaf" d="m4 9-2-5 5 3 2 2Zm9 0-2-4 4 1 3-2-1 5Z"/>
      <circle class="pet-scene-bloom" cx="5" cy="3.5" r="2"/>
      <circle class="pet-scene-flower" cx="11" cy="2.5" r="2.5"/>
      <circle class="pet-scene-bloom" cx="17" cy="4" r="2"/>
    </svg>
    <svg style="right: 245px" width="20" height="9" viewBox="0 0 20 9">
      <path class="pet-scene-leaf" d="m4 9-2-5 5 3 2 2Zm9 0-2-4 4 1 3-2-1 5Z"/>
      <circle class="pet-scene-flower" cx="5" cy="3.5" r="2"/>
      <circle class="pet-scene-bloom" cx="11" cy="2.5" r="2.5"/>
      <circle class="pet-scene-flower" cx="17" cy="4" r="2"/>
    </svg>
    <svg style="right: 324px" width="16" height="7" viewBox="0 0 16 7">
      <path class="pet-scene-leaf" d="M4 7 2 3l5 2 1 2Zm6 0 3-4 2 1-2 3Z"/>
      <circle class="pet-scene-bloom" cx="4" cy="2.5" r="2.5"/>
      <circle class="pet-scene-flower" cx="12" cy="3" r="2"/>
    </svg>
    <svg style="right: 125px" width="40" height="40" viewBox="0 0 40 40">
      <path class="pet-scene-stone" d="m14 16-3 24h18l-3-24Z"/>
      <path class="pet-scene-wood" d="M11 17 20 9l9 8ZM18 40v-7a2 2 0 0 1 4 0v7Z"/>
      <g class="pet-scene-rotor">
        <path class="pet-scene-blade" d="m19 16 6-13 4 2-8 13 13 4-2 4-13-7-4 13-4-2 7-13-13-4 2-4Z"/>
      </g>
      <circle class="pet-scene-wood" cx="20" cy="17" r="2"/>
    </svg>
    <svg class="pet-scene-night pet-scene-moon" style="right: 101px" width="13" height="13" viewBox="0 0 13 13">
      <path d="M8.6.4A6.4 6.4 0 1 0 12.5 9 5.4 5.4 0 0 1 8.6.4Z"/>
    </svg>
    <svg class="pet-scene-night pet-scene-star" style="right: 84px; top: 15px" width="4" height="4" viewBox="0 0 4 4">
      <path d="M2 0 2.6 1.4 4 2 2.6 2.6 2 4 1.4 2.6 0 2 1.4 1.4Z"/>
    </svg>
    <svg class="pet-scene-night pet-scene-star" style="right: 121px; top: 6px" width="3" height="3" viewBox="0 0 3 3">
      <circle cx="1.5" cy="1.5" r="1.2"/>
    </svg>
    <svg class="pet-scene-night pet-scene-star" style="right: 166px; top: 4px" width="5" height="5" viewBox="0 0 4 4">
      <path d="M2 0 2.6 1.4 4 2 2.6 2.6 2 4 1.4 2.6 0 2 1.4 1.4Z"/>
    </svg>
    <svg class="pet-scene-night pet-scene-star" style="right: 240px; top: 12px" width="3" height="3" viewBox="0 0 3 3">
      <circle cx="1.5" cy="1.5" r="1.2"/>
    </svg>
    <svg class="pet-scene-night pet-scene-star" style="right: 313px; top: 8px" width="4" height="4" viewBox="0 0 4 4">
      <path d="M2 0 2.6 1.4 4 2 2.6 2.6 2 4 1.4 2.6 0 2 1.4 1.4Z"/>
    </svg>`;

  const scenes = { meadow: meadowMarkup };
  let made = 0;

  function add(id, markup) { scenes[id] = markup; }

  function resolve(kind) {
    return Object.hasOwn(scenes, kind) ? kind : DEFAULT_SCENE;
  }

  function ensure(layer, raised, kind) {
    if (!layer) return null;
    let scene = layer.querySelector(".pet-scene");
    if (!scene) {
      scene = document.createElement("div");
      scene.className = "pet-scene is-folded";
      scene.setAttribute("aria-hidden", "true");
      scene.addEventListener("transitionend", event => {
        if (event.target === scene && event.propertyName === "visibility") pauseWhenFolded(scene);
      });
      layer.insertBefore(scene, layer.firstChild);
    }
    const name = resolve(kind);
    if (scene.getAttribute("data-scene") !== name) {
      scene.setAttribute("data-scene", name);
      scene.innerHTML = (scenes[name] || "").replaceAll("__ID__", String(++made));
    }
    const wasRaised = scene.classList.contains("is-raised");
    scene.classList.toggle("is-raised", raised);
    if (raised) {
      window.clearTimeout(foldTimers.get(scene));
      foldTimers.delete(scene);
      scene.classList.remove("is-folded");
    } else if (motion.matches) {
      pauseWhenFolded(scene);
    } else if (wasRaised) {
      foldTimers.set(scene, window.setTimeout(() => pauseWhenFolded(scene), 850));
    }
    return scene;
  }

  pet.aiScene = { ensure, resolve, add };
})();
