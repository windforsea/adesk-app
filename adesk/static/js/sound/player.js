(function () {
  "use strict";

  const { common, sound } = window.ADesk;
  let device, current, loading = null, pendingCoffee = false, version = 0;
  let pendingTasks = null;
  let saved = {}, draft = null;
  const voices = new Set();
  let voiceVersion = 0;

  function cutVoice(voice) {
    voice.source.onended = null;
    voice.gain.disconnect();
    voice.source.stop();
    voices.delete(voice);
  }

  function stopVoices() {
    voiceVersion++;
    [...voices].forEach(cutVoice);
  }

  sound.stopActivities = stopVoices;

  async function playVoice(name, strength) {
    const busy = () => current || loading || pendingTasks || document.hidden;
    if (device?.state !== "running" || !enabled("activity", name) || busy()) return false;
    const target = device;
    const request = version;
    const voiceRequest = voiceVersion;
    let buffer;
    try {
      buffer = await sound._loadTone(target, name);
    } catch {
      buffer = null;
    }
    if (!buffer || request !== version || voiceRequest !== voiceVersion || device !== target
      || device?.state !== "running" || !enabled("activity", name) || busy()) return false;
    try {
      const source = target.createBufferSource();
      source.buffer = buffer;
      const gain = target.createGain();
      gain.gain.value = volume(saved, "activity") * strength;
      source.connect(gain);
      gain.connect(target.destination);
      const voice = { source, gain, name, strength };
      source.onended = () => {
        gain.disconnect();
        voices.delete(voice);
      };
      source.start();
      voices.add(voice);
      return true;
    } catch {
      return false;
    }
  }

  function volume(options, group) {
    if (options.sound_muted !== false) return 0;
    return options.sound_volume * options["sound_" + group + "_volume"] / 10000;
  }

  function enabled(group, name) {
    return saved["sound_" + name] && volume(saved, group) && (!draft || volume(draft, group));
  }

  function stopCurrent() {
    version++;
    loading = null;
    if (!current) return;
    const { source, gain } = current;
    current = null;
    source.onended = null;
    gain.disconnect();
    source.stop();
  }

  sound.stop = function () {
    pendingTasks = null;
    pendingCoffee = false;
    stopCurrent();
    stopVoices();
  };

  sound.applySettings = function (options, editing = null) {
    if (editing !== draft || (editing || options).sound_muted) version++;
    const active = current || loading;
    if (editing !== draft && active?.preview) stopCurrent();
    saved = options;
    draft = editing;
    if (!volume(saved, "task") || (draft && !volume(draft, "task"))) pendingTasks = null;
    if (!enabled("coffee", "coffee")) pendingCoffee = false;
    for (const voice of [...voices]) {
      if (!enabled("activity", voice.name)) cutVoice(voice);
      else voice.gain.gain.value = volume(saved, "activity") * voice.strength;
    }
    if (!current) {
      if (loading) {
        const level = volume(loading.preview && draft ? draft : saved, loading.group);
        if (!level || (!loading.preview && !enabled(loading.group, loading.name))) {
          stopCurrent();
          flushCoffee();
        }
      } else flushCoffee();
      return;
    }
    const { group, name, preview, gain, strength } = current;
    const level = volume(preview && draft ? draft : saved, group);
    if (!level || (!preview && !enabled(group, name))) {
      stopCurrent();
      flushCoffee();
    } else gain.gain.value = level * strength;
  };

  sound.unlock = async function () {
    try {
      if (!device || device.state === "closed") {
        device = new window.AudioContext();
        device.onstatechange = () => {
          if (device.state !== "running") sound.stop();
        };
      }
      if (device.state !== "running") await device.resume();
      return device.state === "running";
    } catch {
      return false;
    }
  };

  function flushCoffee() {
    if (!pendingCoffee || pendingTasks) return;
    pendingCoffee = false;
    sound.coffee();
  }

  async function play(group, name, preview = false, strength = 1) {
    if (device?.state !== "running" || (!preview && !enabled(group, name))) return false;
    const level = volume(preview && draft ? draft : saved, group);
    if (!level) return false;
    const active = current || loading;
    if (!preview) {
      if (group === "coffee" && (pendingTasks || active?.group === "task")) {
        pendingCoffee = true;
        return true;
      }
      if (group === "task" && active?.group === "coffee" && !active.preview) pendingCoffee = true;
    }
    stopCurrent();
    stopVoices();
    const target = device;
    const request = version;
    loading = { group, name, preview, request };
    let buffer;
    try {
      buffer = await sound._loadTone(target, name);
    } catch {
      buffer = null;
    }
    if (loading?.request === request) loading = null;
    if (!buffer || request !== version || device !== target || device?.state !== "running") {
      if (!current && !loading) flushCoffee();
      return false;
    }
    const nextLevel = volume(preview && draft ? draft : saved, group);
    if (!nextLevel || (!preview && !enabled(group, name))) {
      if (!current && !loading) flushCoffee();
      return false;
    }
    try {
      const source = target.createBufferSource();
      source.buffer = buffer;
      const gain = target.createGain();
      gain.gain.value = nextLevel * strength;
      source.connect(gain);
      gain.connect(target.destination);
      source.onended = () => {
        if (source !== current?.source) return;
        gain.disconnect();
        current = null;
        flushCoffee();
      };
      source.start();
      current = { source, gain, group, name, preview, strength };
      return true;
    } catch {
      flushCoffee();
      return false;
    }
  }

  sound.preview = async function (group, name) {
    const request = ++version;
    if (!volume(draft || saved, group)) return false;
    if (!await sound.unlock() || request !== version) return false;
    return play(group, name, true);
  };

  const priority = ["failure", "decision", "all_done", "reply", "hub_post"];
  const received = new Set();

  sound.notifyTasks = async function (items) {
    const fresh = new Set();
    for (const { name, id } of items) {
      const key = name + ":" + id;
      if (!id || received.has(key)) continue;
      received.add(key);
      if (received.size > 1024) received.delete(received.values().next().value);
      fresh.add(name);
    }
    if (device?.state !== "running" || !priority.some(name => fresh.has(name) && enabled("task", name))) return;
    if (pendingTasks) for (const name of pendingTasks) fresh.add(name);
    pendingTasks = fresh;
    let foreground = false;
    if (saved.sound_task_background_only !== false) {
      try {
        foreground = (await common.invokeBridge("window_get_state")).foreground;
      } catch {
        foreground = null;
      }
      if (pendingTasks !== fresh) return;
      foreground ??= document.hasFocus?.();
    }
    pendingTasks = null;
    const next = priority.find(name => fresh.has(name) && enabled("task", name));
    const active = current || loading;
    const keepCurrent = active?.group === "task" && !active.preview &&
      priority.indexOf(active.name) <= priority.indexOf(next);
    if (!foreground && next && !keepCurrent) sound.task(next);
    if (!current && !loading) flushCoffee();
  };

  sound.task = name => play("task", name);
  sound.activity = (name, again = false) => playVoice(name, again ? .72 + Math.random() * .24 : 1);
  sound.coffee = () => play("coffee", "coffee");
})();
