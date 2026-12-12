(function () {
  "use strict";

  const { common, settings, sound, texts } = window.ADesk;
  const labels = texts.sound;
  const speaker = document.getElementById("sound-button");
  const volumePopover = document.getElementById("sound-volume-popover");
  const volumeSlider = document.getElementById("sound-volume-slider");
  const volumeValue = document.getElementById("sound-volume-value");
  const panel = document.getElementById("settings-panel-sound");
  const controls = new Map();
  const defaults = {};
  let saved = {}, draft = null, liveVolume = null, saving = Promise.resolve();
  let notice, volumeVersion = 0;

  function add(parent, tag, className, text) {
    const item = document.createElement(tag);
    if (className) item.className = className;
    if (text) item.textContent = text;
    parent.appendChild(item);
    return item;
  }

  function row(parent, name, initial, group) {
    const key = "sound_" + name;
    defaults[key] = initial;
    const container = add(parent, "div", "settings-row");
    const label = add(container, "label", "settings-row-label");
    const range = typeof initial === "number";
    const holder = range ? add(container, "div", "sound-volume") : label;
    const input = add(holder, "input");
    input.setAttribute("id", "input-" + key);
    input.type = range ? "range" : "checkbox";
    label.setAttribute("for", input.id);
    add(label, "span", "", labels[name]);
    const output = range ? add(holder, "output") : null;
    controls.set(key, { input, output });
    input.addEventListener("input", () => {
      draft[key] = range ? Number(input.value) : input.checked;
      if (output) output.textContent = input.value + "%";
      notice.textContent = "";
      apply();
    });
    if (!group) return;
    const preview = add(container, "button", "btn btn-secondary", labels.preview);
    preview.type = "button";
    preview.setAttribute("id", "preview-" + name);
    preview.setAttribute("aria-label", labels[name] + " " + labels.preview);
    preview.addEventListener("click", async () => {
      notice.textContent = await sound.preview(group, name) ? "" : labels.unavailable;
    });
  }

  function build() {
    const master = add(panel, "div", "settings-group");
    row(master, "muted", true);
    row(master, "volume", 50);
    for (const [group, names] of Object.entries({
      task: ["reply", "decision", "all_done", "failure", "hub_post"],
      activity: ["thinking", "running", "cat_yawn"],
      coffee: ["coffee"]
    })) {
      add(panel, "h3", "settings-group-title", labels[group]);
      const section = add(panel, "div", "settings-group");
      row(section, group + "_volume", 100);
      if (group === "task") row(section, "task_background_only", true);
      for (const name of names) row(section, name, group !== "activity", group);
    }
    notice = add(panel, "div", "settings-row-desc");
    notice.setAttribute("role", "status");
  }

  function effective() {
    if (liveVolume === null) return { ...saved };
    return {
      ...saved,
      sound_volume: liveVolume,
      sound_muted: liveVolume > 0 ? false : saved.sound_muted
    };
  }

  function syncSlider(options) {
    const value = options.sound_muted ? 0 : options.sound_volume;
    volumeSlider.value = String(value);
    volumePopover.style.setProperty("--control-value", String(value));
    volumeValue.textContent = String(value);
    volumeSlider.setAttribute("aria-valuetext", value + "%");
  }

  function apply() {
    const options = effective();
    const muted = options.sound_muted || options.sound_volume <= 0;
    speaker.setAttribute("aria-pressed", String(muted));
    speaker.setAttribute("aria-label", labels.volume);
    speaker.setAttribute("data-tooltip", labels.tooltip(muted, options.sound_volume));
    syncSlider(options);
    sound.applySettings(options, draft);
  }

  settings.syncSound = function (options) {
    for (const key of controls.keys()) saved[key] = options[key] ?? defaults[key];
    apply();
  };

  settings._resetSoundEdit = function () {
    draft = effective();
    notice.textContent = "";
    for (const [key, { input, output }] of controls) {
      if (output) {
        input.value = String(draft[key]);
        output.textContent = input.value + "%";
      } else input.checked = draft[key];
    }
    apply();
  };

  settings._beginSoundEdit = function (options) {
    settings.syncSound(options);
    settings._resetSoundEdit();
  };

  settings._finishSoundEdit = function () {
    draft = null;
    apply();
  };

  settings._soundChanges = function () {
    const base = effective();
    return Object.fromEntries(Object.entries(draft).filter(([key, value]) => value !== base[key]));
  };

  settings._saveWithSound = function (payload) {
    const commit = () => {
      const state = common.getCurrentState();
      const changes = {};
      for (const key of controls.keys()) {
        if (key in payload) changes[key] = saved[key] = payload[key];
      }
      if (Object.keys(changes).length) {
        common.setCurrentState({ ...state, settings: { ...state.settings, ...changes } });
      }
      apply();
    };
    const result = saving.then(async () => {
      try {
        const response = await common.invokeBridge("save_settings", payload);
        commit();
        return response;
      } catch (error) {
        if (error.result?.global_saved) commit();
        throw error;
      }
    });
    saving = result.catch(() => {});
    return result;
  };

  function closeVolumePopover() {
    if (volumePopover.matches?.(":popover-open")) volumePopover.hidePopover();
  }

  async function saveVolume() {
    const value = Number(volumeSlider.value);
    liveVolume = value;
    const payload = { sound_volume: value };
    if (value > 0 && saved.sound_muted) payload.sound_muted = false;
    apply();
    const request = settings._saveWithSound(payload);
    const last = ++volumeVersion;
    try {
      await request;
    } catch (error) {
      common.showInputError(texts.settings.saveFailed + error.message);
    } finally {
      if (last === volumeVersion) {
        liveVolume = null;
        apply();
      }
    }
  }

  settings.setupSoundHandlers = function (closeSlide) {
    build();
    settings.syncSound(common.getCurrentState()?.settings || {});
    document.addEventListener("pointerdown", sound.unlock, true);
    document.addEventListener("keydown", sound.unlock, true);
    volumePopover.addEventListener("toggle", event => {
      if (event.newState === "open") syncSlider(effective());
      else volumeValue.hidden = true;
    });
    volumeSlider.addEventListener("pointerdown", () => {
      volumeValue.hidden = false;
    });
    for (const type of ["pointerup", "pointercancel", "blur"]) {
      volumeSlider.addEventListener(type, () => { volumeValue.hidden = true; });
    }
    volumeSlider.addEventListener("input", () => {
      liveVolume = Number(volumeSlider.value);
      volumeValue.hidden = false;
      apply();
    });
    volumeSlider.addEventListener("change", saveVolume);
    function open(event) {
      event.preventDefault();
      closeVolumePopover();
      closeSlide();
      settings._openSound();
    }
    speaker.addEventListener("contextmenu", open);
    speaker.addEventListener("keydown", event => {
      if (event.key === "ContextMenu") open(event);
    });
  };
})();
