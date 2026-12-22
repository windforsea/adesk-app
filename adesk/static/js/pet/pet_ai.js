(function () {
  "use strict";
  const { common, pet } = window.ADesk;
  const floors = pet.petFloors;
  const motion = common.reducedMotionQuery();
  const SLOT = 64;
  const SAMPLE_MS = 5000, RESULT_POLL_MS = 1000, NEAR_SLOTS = 2, REST_MIN = 3000, REST_MAX = 8000, WALK_CHANCE = .5, LATE_MS = 1000;
  const SEATED = ["type", "coffee", "sitDown"], WORK_ACTS = ["think", "type", "write"], RANDOM = "random";
  const SEAT_SETS = { type: "work", coffee: "tea" };
  const ACT_SOUNDS = { type: "running", write: "thinking" };
  const now = common.nowMs;
  const rig = () => pet.aiRig;
  let actors = [], host = null, crew = null, raf = 0, hiddenSince = null, resting = false;
  let timer = 0, wakeAt = Infinity;

  function hostX() {
    const [min, max] = floors.bounds("upper");
    const mid = Math.round((floors.rect("upper").width - SLOT) / 2);
    return Math.max(min + SLOT, Math.min(mid, max - 2 * SLOT));
  }

  function wrap(a, floor, x) {
    const layer = floors.layer(floor);
    if (!layer) return;
    if (!a.el) {
      a.el = document.createElement("div");
      a.el.className = a.person ? "pet-ai is-person" : "pet-ai";
      if (a.person) a.el.setAttribute("data-tooltip", a.name);
    }
    if (a.el.parentNode !== layer) { a.el.remove(); layer.appendChild(a.el); }
    a.floor = floor; a.x = x;
    a.el.style.transform = `translateX(${x}px)`;
  }

  function reset(a) {
    if (a.svg) a.svg.remove();
    a.svg = null; a.act = "";
  }

  function setSeat(a, set) {
    a.set = set;
    if (a.svg) rig().seat(a.svg, set);
  }

  function draw(a, act) {
    reset(a);
    a.svg = rig().build(a.char, act, false);
    if (!a.svg) return;
    setSeat(a, SEAT_SETS[act] || a.set);
    a.el.appendChild(a.svg);
    a.el.classList.toggle("left", motion.matches && a.dir < 0);
    if (!motion.matches && a.dir < 0) rig().face(a.svg, -1);
  }

  function cue(a, again) {
    const name = ACT_SOUNDS[a.act];
    if (!name || a.ending || !crew?.playActivity || document.hidden || hiddenSince !== null) return;
    crew.playActivity(name, again);
  }

  function show(a, act) {
    if (!a.el || (a.act === act && a.svg)) return;
    if (!a.svg || motion.matches) draw(a, act);
    else rig().play(a.svg, act);
    a.act = act;
    cue(a, false);
  }

  function turn(a, dir) {
    if (a.dir === dir) return;
    a.dir = dir;
    if (motion.matches) a.el.classList.toggle("left", dir < 0);
    else if (a.svg) rig().face(a.svg, dir);
  }

  function hold(act, periods) {
    const { RIG, PERIODS } = rig();
    return RIG.blendMs + periods * PERIODS[act];
  }

  const once = act => a => { show(a, act); return rig().ONCE[act]; };
  const loop = (act, periods) => a => { show(a, act); return hold(act, periods); };
  const keep = (act, ms = SAMPLE_MS) => a => {
    const again = a.act === act && Boolean(a.svg);
    show(a, act);
    if (again) cue(a, true);
    return ms;
  };
  const call = fn => a => { fn(a); return 0; };

  function workSteps(a, act) {
    const seated = SEATED.includes(a.act), set = SEAT_SETS[act];
    if (!set) return seated ? [once("standUp"), keep(act)] : [keep(act)];
    if (seated && a.set === set) return [keep(act)];
    const sit = [call(b => setSeat(b, set)), once("sitDown"), keep(act)];
    return seated ? [once("standUp"), ...sit] : sit;
  }

  function reportIndex() {
    const used = new Set(actors.filter(a => a.report !== null).map(a => a.report));
    let i = 0;
    while (used.has(i)) i++;
    return i;
  }

  function takenSlots(floor) {
    return new Set(actors.filter(a => a.slot && a.slot.floor === floor).map(a => a.slot.x));
  }

  function freeSlot() {
    const lower = floors.measure("lower");
    if (lower.usable) {
      const taken = takenSlots("lower");
      for (let x = lower.min; x <= lower.max; x += SLOT) if (!taken.has(x)) return { floor: "lower", x };
    }
    const taken = takenSlots("upper"), [, max] = floors.bounds("upper"), least = hostX() + 2 * SLOT;
    for (let x = max; x >= least; x -= SLOT) if (!taken.has(x)) return { floor: "upper", x };
    return null;
  }

  function atReport(a, act) {
    if (a.report === null) a.report = reportIndex();
    wrap(a, "upper", hostX() + (a.report + 1) * SLOT);
    if (act) show(a, act);
    turn(a, -1);
  }

  function atSlot(a, act) {
    a.report = null;
    wrap(a, a.slot.floor, a.slot.x);
    if (act) show(a, act);
    turn(a, 1);
  }

  function finish(a) {
    if (a.el) a.el.remove();
    actors = actors.filter(b => b !== a);
  }

  const checkResult = call(a => { a.queue = resultSteps(a); });

  function endedResult(key) {
    const ended = crew && crew.ended;
    if (!ended) return "";
    if (Object.prototype.hasOwnProperty.call(ended, key)) return ended[key];
    if (typeof key === "string" && key.startsWith("d:")) {
      const parts = key.split(":");
      if (parts.length === 3 && parts[1] && parts[2] !== parts[1]) {
        const parentKey = "d:" + parts[1] + ":" + parts[1];
        if (Object.prototype.hasOwnProperty.call(ended, parentKey)) return ended[parentKey];
      }
    }
    return "";
  }

  function resultSteps(a) {
    const result = endedResult(a.key);
    a.awaiting = result === "waiting";
    if (a.awaiting) return [keep("idle", RESULT_POLL_MS), checkResult];
    const end = [once("leave"), call(finish)];
    if (result === "completed") return [loop("happy", 2), ...end];
    if (result === "failed") return [loop("sad", 1), ...end];
    return end;
  }

  function endSteps(a) {
    const rise = SEATED.includes(a.act) ? [once("standUp")] : [];
    if (a.talk) return [...rise, once("leave"), call(finish)];
    if (a.cancelled) return [once("leave"), call(finish)];
    const report = [call(b => turn(b, -1)), once("print"), loop("report", 1), checkResult];
    if (a.report !== null) return report;
    if (a.floor === "upper") return [...rise, ...report];
    return [...rise, once("warpIn"), call(b => { b.slot = null; reset(b); atReport(b); }), once("enter"), ...report];
  }

  function backToSlot() {
    return [once("rework"), once("warpIn"), call(b => { reset(b); b.dir = 1; atSlot(b); }), once("enter"),
      call(b => { b.phase = "work"; })];
  }

  function arriveSteps(a) {
    if (!a.rework) return [call(b => atSlot(b)), once("enter"), call(b => { b.phase = "work"; })];
    return [call(b => atReport(b)), once("enter"), ...backToSlot()];
  }

  function resume(a, w, time) {
    Object.assign(a, { key: w.key, want: w.act, rework: true, awaiting: false, ending: false, cancelled: false,
      phase: "arrive", slot: a.slot || freeSlot() || { floor: "upper", x: a.x } });
    cut(a, time);
    a.queue = [loop("sad", 1), ...backToSlot()];
    advance(a, time, nextWork);
  }

  function pickAct(want) {
    return want === RANDOM ? WORK_ACTS[Math.floor(Math.random() * WORK_ACTS.length)] : want;
  }

  function finalAct(a) {
    if (!a.person) return a.want;
    if (a.want !== RANDOM) return a.want || "idle";
    return WORK_ACTS.includes(a.act) ? a.act : pickAct(RANDOM);
  }

  function decide(a) {
    if (a.ending) {
      a.phase = "end";
      a.queue = endSteps(a);
      return;
    }
    if (a.person && !a.want) a.queue = restSteps(a);
    else a.queue = workSteps(a, pickAct(a.want));
  }

  function nextWork(a) {
    if (a.phase !== "work" && a.phase !== "end") return false;
    decide(a);
    return a.queue.length > 0;
  }

  function advance(a, time, next) {
    if (time - a.end > LATE_MS) a.end = time;
    let guard = 32;
    while ((a === host || actors.includes(a)) && time >= a.end && guard-- > 0) {
      if (!a.queue.length && !next(a)) return;
      const step = a.queue.shift();
      a.end = Math.min(time, a.end) + step(a);
    }
  }

  function cut(a, time) {
    a.queue = [];
    a.end = Math.min(a.end, time);
  }

  function startWorker(w, time) {
    const a = { key: w.key, char: w.char, want: w.act, rework: w.rework, talk: w.talk === true,
      person: w.person === true, name: w.name || "", walk: null,
      ending: false, cancelled: false, awaiting: false, el: null, svg: null, act: "", dir: 1, report: null, slot: null,
      phase: "arrive", queue: [], end: -Infinity, floor: "", x: 0 };
    actors.push(a);
    place(a, time);
  }

  function place(a, time) {
    a.slot = a.talk ? { floor: "upper", x: hostX() + (Math.random() * 2 - 1) * SLOT } : freeSlot();
    if (!a.slot) return;
    if (motion.matches) {
      atSlot(a, finalAct(a));
      a.phase = "work"; a.end = Infinity;
      return;
    }
    a.queue = arriveSteps(a);
    advance(a, time, nextWork);
  }

  function endWorker(a, time) {
    a.ending = true;
    a.cancelled = Boolean(crew && crew.ended && crew.ended[a.key] === "cancelled");
    if (!a.slot || motion.matches) { finish(a); return; }
    stopWalk(a, time);
    if (a.phase === "work") cut(a, time);
    advance(a, time, nextWork);
  }

  function hostBusy() {
    return Boolean(crew.hostAct) || crew.workers.some(w => !w.talk) || actors.some(a => !a.talk);
  }

  function wanderTarget(a) {
    const [min, max] = floors.bounds("upper");
    if (max - min < SLOT / 2) return null;
    const to = min + Math.random() * (max - min);
    return Math.abs(to - a.x) >= SLOT / 4 ? to : a.x - min > max - a.x ? min : max;
  }

  const walk = to => h => {
    const { RIG } = rig(), ms = Math.abs(to - h.x) * RIG.width / (RIG.walkSpeed * SLOT) * 1000;
    h.walk = { from: h.x, to, ms };
    turn(h, to < h.x ? -1 : 1);
    show(h, "walk");
    return ms;
  };

  function moveWalker(a, time) {
    const w = a.walk, t = w.ms > 0 ? Math.min(1, Math.max(0, 1 - (a.end - time) / w.ms)) : 1;
    wrap(a, "upper", w.from + (w.to - w.from) * t);
    if (t >= 1) a.walk = null;
  }

  function stopWalk(a, time) {
    if (a.el && a.walk) moveWalker(a, time);
    a.walk = null;
  }

  function isResting(a) {
    if (!resting || !a?.el || a.ending || a.walk || a.act !== "idle" || (a.queue && a.queue.length)) return false;
    if (a === host) return !hostBusy();
    return a.person && !a.want;
  }

  function syncResting() {
    for (const a of actors.concat(host ? [host] : [])) {
      if (!a.el) continue;
      a.el.classList.toggle("is-resting", isResting(a));
    }
  }

  function restSteps(a) {
    if (SEATED.includes(a.act)) return [once("standUp")];
    if (resting) return [keep("idle", REST_MIN + Math.random() * (REST_MAX - REST_MIN))];
    const to = a.act === "idle" && Math.random() < WALK_CHANCE ? wanderTarget(a) : null;
    return to === null ? [keep("idle", REST_MIN + Math.random() * (REST_MAX - REST_MIN))] : [walk(to)];
  }

  function nextHost(h) {
    if (!h.act) { h.queue = [once("enter")]; return true; }
    const home = hostX();
    h.busy = hostBusy();
    if (!h.busy) h.stay = false;
    if (h.busy && h.stay) h.queue = workSteps(h, crew.hostAct || "idle");
    else if (h.busy) {
      const far = Math.abs(h.x - home);
      if (far > NEAR_SLOTS * SLOT) h.queue = [once("leave"), call(b => { reset(b); b.dir = 1; wrap(b, "upper", home); }), once("enter")];
      else if (far > 1) h.queue = [walk(home)];
      else if (h.dir !== 1) h.queue = [call(b => turn(b, 1))];
      else h.queue = workSteps(h, crew.hostAct || "idle");
    } else h.queue = restSteps(h);
    return true;
  }

  function retire(time) {
    const h = host;
    stopWalk(h, time);
    host = null;
    if (!h.el) return;
    const w = crew.workers.find(b => b.talk && b.char === h.char && !actors.some(a => a.key === b.key));
    Object.assign(h, { key: w ? w.key : "", want: w ? w.act : "idle", rework: false, talk: true, ending: !w,
      cancelled: false, report: null, slot: { floor: "upper", x: h.x }, phase: w ? "work" : "end",
      queue: w ? [] : [once("leave"), call(finish)] });
    if (motion.matches) {
      if (!w) { h.el.remove(); return; }
      h.end = Infinity;
    } else if (!w) h.end = Math.min(h.end, time);
    actors.push(h);
  }

  function adopt(keys) {
    const a = actors.find(b => b.talk && !b.person && !b.ending && b.char === (crew.host || "") && !keys.has(b.key));
    if (!a) return;
    actors = actors.filter(b => b !== a);
    host = Object.assign(a, { key: "", talk: false, slot: null, queue: [], busy: false, stay: true });
  }

  function updateHost(time) {
    const char = crew.host || "";
    if (!host) host = { char, el: null, svg: null, act: "", dir: 1, queue: [], end: -Infinity, busy: false, walk: null, stay: false };
    if (!char || !rig().chars[char]) return;
    if (motion.matches && !hostBusy()) host.stay = false;
    if (!host.el || (motion.matches && !host.stay)) wrap(host, "upper", hostX());
    if (motion.matches) { turn(host, 1); show(host, crew.hostAct || "idle"); return; }
    if (host.busy || !hostBusy() || !["idle", "walk"].includes(host.act)) return;
    stopWalk(host, time);
    cut(host, time);
  }

  function updatePerson(a, w, time) {
    if (a.name !== w.name) { a.name = w.name; if (a.el) a.el.setAttribute("data-tooltip", a.name); }
    if (a.want || !w.act || motion.matches || a.phase !== "work" || !["idle", "walk"].includes(a.act)) return;
    stopWalk(a, time);
    cut(a, time);
  }

  function update(next, time = now()) {
    crew = Object.assign({ host: "", hostAct: "", workers: [], ended: {}, people: [] }, next || {});
    floors.ensureLayers();
    pet.aiScene.ensure(floors.layer("upper"), crew.scene === true, crew.sceneKind);
    if (host && host.char !== (crew.host || "")) retire(time);
    const people = crew.people.map(p => ({ key: "p:" + p.key + ":" + p.char, char: p.char, act: p.act,
      name: p.name, rework: false, talk: true, person: true }));
    const workers = crew.workers.concat(people).filter(w => w.char && rig().chars[w.char]);
    const keys = new Set(workers.map(w => w.key));
    if (!host) adopt(keys);
    actors.filter(a => !a.ending && !keys.has(a.key)).forEach(a => endWorker(a, time));
    workers.forEach(w => {
      const a = actors.find(b => b.key === w.key && !b.ending);
      const waiting = !a && w.from && !motion.matches ? actors.find(b => b.key === w.from && b.awaiting) : null;
      if (waiting) { resume(waiting, w, time); return; }
      if (!a) { startWorker(w, time); return; }
      if (a.person) updatePerson(a, w, time);
      a.want = w.act;
      if (motion.matches && a.slot && a.act !== finalAct(a)) show(a, finalAct(a));
    });
    updateHost(time);
    tick(time);
  }

  function tick(time) {
    actors.slice().forEach(a => {
      if (a.walk) moveWalker(a, time);
      advance(a, time, nextWork);
    });
    actors.filter(a => !a.slot && !a.ending).forEach(a => place(a, time));
    if (host && host.el && !motion.matches) {
      if (host.walk) moveWalker(host, time);
      advance(host, time, nextHost);
    }
    syncResting();
    schedule();
  }

  function frame(time) {
    raf = 0;
    if (document.hidden || hiddenSince !== null || motion.matches) return;
    tick(time);
  }

  function schedule() {
    if (hiddenSince !== null || document.hidden || motion.matches) return stop();
    const live = actors.filter(a => (a.slot || a.ending) && !isResting(a));
    if (host?.el && !isResting(host)) live.push(host);
    const due = Math.min(...live.map(a => a.walk ? -Infinity : a.end));
    const time = now();
    if (due <= time) {
      if (!raf) { stop(); raf = common.raf(frame); }
    } else if (raf || due !== wakeAt) {
      stop();
      if (!Number.isFinite(due)) return;
      wakeAt = due;
      timer = window.setTimeout(() => {
        timer = 0; wakeAt = Infinity;
        frame(now());
      }, Math.ceil(due - time));
    }
  }

  function stop() {
    if (timer) window.clearTimeout(timer);
    timer = 0; wakeAt = Infinity;
    if (raf) common.cancelRaf(raf);
    raf = 0;
  }

  function clear() {
    stop();
    actors.forEach(a => a.el && a.el.remove());
    if (host && host.el) host.el.remove();
    actors = []; host = null; crew = null;
  }

  function setResting(next) {
    const value = Boolean(next);
    if (resting === value) return;
    resting = value;
    syncResting();
    schedule();
  }

  function setHidden(hidden) {
    if (hidden) { if (hiddenSince === null) hiddenSince = now(); stop(); return; }
    if (hiddenSince === null) return;
    const pause = now() - hiddenSince;
    hiddenSince = null;
    actors.concat(host ? [host] : []).forEach(a => { if (Number.isFinite(a.end)) a.end += pause; });
    schedule();
  }

  function motionChanged() {
    stop();
    if (!crew) return;
    actors.slice().forEach(a => {
      if (a.ending || !a.slot) { finish(a); return; }
      if (a.person) { stopWalk(a, now()); a.slot.x = a.x; }
      a.queue = []; a.phase = "work"; a.end = motion.matches ? Infinity : -Infinity;
      reset(a); a.dir = 1;
      atSlot(a, finalAct(a));
    });
    if (host) { reset(host); Object.assign(host, { queue: [], end: -Infinity, busy: false, walk: null }); }
    update(crew);
  }

  function settleHost() {
    const [min, max] = floors.bounds("upper");
    const working = host.busy && !host.walk && (SEATED.includes(host.act) || WORK_ACTS.includes(host.act));
    if (!host.stay && (motion.matches || working)) { wrap(host, "upper", hostX()); return; }
    const inside = x => x >= min && x <= max;
    if (inside(host.x) && (!host.walk || inside(host.walk.to))) return;
    const time = now();
    if (host.walk) { stopWalk(host, time); cut(host, time); }
    wrap(host, "upper", Math.max(min, Math.min(host.x, max)));
  }

  function redraw() {
    if (!crew) return;
    if (host && host.el) settleHost();
    actors.forEach(a => { if (a.el && a.report !== null) wrap(a, "upper", hostX() + (a.report + 1) * SLOT); });
    schedule();
  }

  pet.petAi = { update, clear, setHidden, setResting, motionChanged, redraw };
})();
