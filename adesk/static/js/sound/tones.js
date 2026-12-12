(function () {
  "use strict";

  const { sound } = window.ADesk;
  const files = {
    running: "sounds/keyboard.ogg",
    thinking: "sounds/pencil.ogg",
    coffee: "sounds/coffee.ogg"
  };
  const cache = new WeakMap();
  let bridgeAssets = null;

  function decodeDataUrl(url) {
    const comma = typeof url === "string" ? url.indexOf(",") : -1;
    if (comma < 0) throw new Error();
    const binary = window.atob(url.slice(comma + 1));
    const bytes = new Uint8Array(binary.length);
    for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i);
    return bytes.buffer;
  }

  function loadAudioData(name) {
    const api = window.pywebview?.api?.get_sound_assets;
    if (typeof api === "function") {
      if (!bridgeAssets) {
        bridgeAssets = Promise.resolve().then(() => api()).catch(() => {
          bridgeAssets = null;
          return null;
        });
      }
      return bridgeAssets.then(assets => {
        if (!assets || !assets[name]) throw new Error();
        return decodeDataUrl(assets[name]);
      });
    }
    return Promise.resolve(window.fetch(files[name])).then(response => {
      if (!response.ok) throw new Error();
      return response.arrayBuffer();
    });
  }
  const notes = {
    reply: [[0, 880, .28]],
    decision: [[0, 523, .19], [.24, 784, .32]],
    all_done: [[0, 523, .32], [.11, 659, .32], [.22, 784, .34], [.34, 1047, .48]],
    failure: [[0, 392, .25], [.19, 294, .25], [.38, 196, .38]],
    hub_post: [[0, 988, .12], [.08, 740, .19]]
  };

  function chime(samples, rate, start, frequency, duration, level) {
    const offset = Math.floor(start * rate);
    const step = 2 * Math.PI * frequency / rate;
    for (let i = 0; i < Math.floor(duration * rate); i++) {
      const t = i / rate / duration;
      const envelope = Math.min(1, i / rate / .008) * (1 - t) ** 3;
      samples[offset + i] += level * envelope * (Math.sin(i * step) + .18 * Math.sin(i * step * 2));
    }
  }

  function glide(x) {
    const t = Math.min(1, Math.max(0, x));
    return t * t * (3 - 2 * t);
  }

  const lengths = { cat_yawn: .72 };

  function meow(samples, rate) {
    let phase = 0, flutter = 0;
    for (let i = 0; i < samples.length; i++) {
      const t = i / samples.length;
      const open = glide((t - .06) / .26);
      const round = glide((t - .36) / .45);
      const mouth = open * (1 - round);
      const pitch = 425 + 268 * glide(t / .34) - 340 * glide((t - .33) / .64)
        + 10 * Math.sin(33 * t) + 4 * Math.sin(81 * t);
      flutter += (Math.random() * 2 - 1 - flutter) * (900 / rate);
      phase += 2 * Math.PI * pitch * (1 + .085 * flutter) / rate;
      const nasal = Math.sin(phase) + (.2 + .25 * round) * Math.sin(2 * phase)
        + round * (.15 * Math.sin(3 * phase) + .08 * Math.sin(5 * phase));
      const vowel = .69 * Math.sin(2 * phase) + .36 * Math.sin(3 * phase)
        + (.46 - .34 * round) * Math.sin(4 * phase) + .14 * Math.sin(5 * phase);
      const envelope = glide(t / .09) * (1 - glide((t - .56) / .44));
      samples[i] = .034 * envelope * (1 + .32 * flutter) * ((.66 + .34 * open) * nasal + mouth * vowel);
    }
  }

  sound._tone = function (context, name) {
    const rate = context.sampleRate;
    const length = lengths[name] || Math.max(...notes[name].map(([start, , duration]) => start + duration));
    const buffer = context.createBuffer(1, Math.ceil(rate * length), rate);
    const samples = buffer.getChannelData(0);
    if (name === "cat_yawn") meow(samples, rate);
    else for (const note of notes[name]) chime(samples, rate, ...note, .17);
    return buffer;
  };

  sound._loadTone = function (context, name) {
    const fixed = Object.hasOwn(notes, name);
    if (!fixed && !files[name]) return Promise.resolve(sound._tone(context, name));
    let store = cache.get(context);
    if (!store) {
      store = new Map();
      cache.set(context, store);
    }
    if (store.has(name)) return store.get(name);
    if (fixed) {
      const tone = Promise.resolve(sound._tone(context, name));
      store.set(name, tone);
      return tone;
    }
    let pending;
    try {
      pending = loadAudioData(name)
        .then(data => context.decodeAudioData(data))
        .catch(() => {
          store.delete(name);
          return null;
        });
    } catch {
      return Promise.resolve(null);
    }
    store.set(name, pending);
    return pending;
  };
})();
