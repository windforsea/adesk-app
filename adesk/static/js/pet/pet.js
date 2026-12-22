(function () {
  "use strict";

  const { common, pet } = window.ADesk;
  const { W, H, SCALE, WALK, walkTiming, frame, draw, clipIndex, linkMs, LINK, reactionFrame } = pet.petSprites;
  const floors = pet.petFloors, lane = floors.upperEl;
  const motion = common.reducedMotionQuery();
  let cats = [], layer = null, running = false, idleSince = 0, raf = 0, room = null, hiddenSince = null, lastState = null;
  let previewPet = null, petChoice, aiShown = false;
  let wakeTimer = 0, wakeAt = Infinity;
  let lastInputAt = 0, aiRestTimer = 0, aiResting = false, aiActivityRunning = false;
  let pointerChanged = false;
  let readActivity, readCrew, stopActivities, playActivity;
  pet.configurePet = function (getActivity, getCrew, onStop, onActivity) {
    readActivity = getActivity;
    readCrew = getCrew;
    stopActivities = onStop;
    playActivity = onActivity;
  };
  const now = common.nowMs;
  const clamp = (x, a, b) => Math.max(a, Math.min(b, x));
  const delay = (a, b) => a + Math.random() * (b - a);
  const priority = { surprise: 4, sad: 4, celebrate: 3, affection: 3, cancel: 3, pet: 1, tail: 1, boop: 1, stretch: 0, tap: 0, yawn: 0, groom: 0, blink: 0, ear: 0 };
  const durations = { surprise: 2400, sad: 2800, celebrate: 2800, affection: 2200, cancel: 1400,
    pet: 2200, tail: 600, boop: 2200, stretch: 1600, tap: 1400, yawn: 2200, groom: 2800, blink: 360, ear: 520 };
  const SLEEP_AFTER = 32000, AI_REST_AFTER = 120000, EXIT = 700, GATE_MS = 300, WARP_WAIT_MS = 1000, WARP_CHANCE = .12;
  const TWITCH_MIN = 4000, TWITCH_MAX = 9000, LOOK_MS = 1500, BOOP_MIN = 8000, BOOP_MAX = 14000;
  const DISPLAY_SCALE = 1, EDGE = W * (DISPLAY_SCALE - 1) / 2;
  const WALK_SPEED = 26, RETURN_SPEED = 50, ACTIVE_REST_MIN = 3000, ACTIVE_REST_MAX = 7000, IDLE_REST_MIN = 6000, IDLE_REST_MAX = 10000;
  let seenRuns = new Map(), seenRequests = new Map(), results = [], result = null, pointer = null, lookUntil = 0, lookStart = 0, nextBoop = 0;
  function walkFrameMs(cat) {
    return cat.leaving ? WALK : walkTiming(cat.kind).frameMs;
  }
  function walkStartMs(cat) {
    return cat.link ? cat.linkStart + linkMs(cat.link) : cat.cycleStart;
  }
  function walkSpeedAt(cat) {
    return cat.leaving ? RETURN_SPEED : WALK_SPEED;
  }

  function linkFor(from, to) {
    if (motion.matches || from === to) return null;
    if (to === "walk") return from === "sleep" ? "wake" : "enter";
    if (to === "sit") return from === "walk" ? "leave" : from === "sleep" ? "wake" : null;
    return to === "sleep" ? "sleepIn" : null;
  }

  function bounds(floor = "upper") {
    return floors.bounds(floor, EDGE);
  }
  function remove(cat) {
    if (cat.warp) { floors.hideGate(cat.warp.from); floors.hideGate(cat.warp.to); }
    cat.el.remove();
    cats = cats.filter(c => c !== cat);
  }
  const ctx = {
    W, EDGE, EXIT, GATE_MS, WARP_WAIT_MS, WARP_CHANCE, BOOP_MIN, BOOP_MAX, SLEEP_AFTER,
    TWITCH_MIN, TWITCH_MAX, floors, motion, durations, delay, now, bounds, walkSpeedAt, walkFrameMs, remove,
    newCat: (kind, x) => new Cat(kind, x),
    get cats() { return cats; }, get layer() { return layer; }, get room() { return room; },
    get running() { return running; }, get lookUntil() { return lookUntil; },
    get idleSince() { return idleSince; }, set idleSince(value) { idleSince = value; },
    get result() { return result; }, set result(value) { result = value; }, get results() { return results; },
    get seenRuns() { return seenRuns; }, set seenRuns(value) { seenRuns = value; },
    get seenRequests() { return seenRequests; },
    get nextBoop() { return nextBoop; }, set nextBoop(value) { nextBoop = value; }
  };
  const daily = pet._petDaily(ctx), warp = pet._petWarp(ctx), resultFlow = pet._petResults(ctx);
  Object.assign(ctx, { catsOn: warp.catsOn, hasVacancy: warp.hasVacancy, boxesFit: warp.boxesFit, canWarp: warp.canWarp });
  const { checkBoop } = daily, { boxesFit, balanceFloors } = warp, { signals, advanceResults } = resultFlow;
  class Cat {
    constructor(kind, x) {
      this.kind = kind; this.floor = "upper"; this.warp = null;
      this.x = x; this.target = x; this.mode = "sit"; this.frame = 0; this.last = 0; this.until = 0;
      this.link = null; this.linkStart = 0; this.cycleStart = 0;
      this.facingLeft = false; this.approaching = null; this.loafStart = 0;
      this.reaction = null; this.clicks = []; this.nextIdle = now() + delay(9000, 14000);
      this.nextTwitch = now() + delay(TWITCH_MIN, TWITCH_MAX);
      this.el = document.createElement("div"); this.el.className = "pet-cat " + kind;
      this.el.innerHTML = '<span class="pet-heart">♥</span><span class="pet-zz">z</span><div class="pet-jump"><canvas width="' + W * SCALE + '" height="' + H * SCALE + '"></canvas><span class="pet-body"></span></div>';
      this.canvas = this.el.querySelector("canvas"); this.body = this.el.querySelector(".pet-body");
      this.ctx = this.canvas.getContext("2d");
      layer.appendChild(this.el);
      this.body.addEventListener("click", event => {
        event.stopPropagation();
        floors.withLayout(() => this.petClick());
        schedule();
      });
      this.set("sit", now()); this.draw(frame("sit")); this.place();
    }
    resumeAfterPause(pause) {
      for (const key of ["until", "last", "reactStart", "reactUntil", "linkStart", "cycleStart", "nextIdle", "nextTwitch"]) {
        this[key] += pause;
      }
      if (this.loafStart) this.loafStart += pause;
      if (this.warp) this.warp.until += pause;
      this.clicks = [];
    }
    active() { return this.kind === "main" ? running : true; }
    busy() { return this.leaving || (this.kind === "main" && Boolean(result || results.length)); }
    respond(name, time, forced = false) {
      if (document.hidden || motion.matches || (!forced && (this.busy() || this.warp))) return;
      if (this.reaction && priority[this.reaction] > priority[name]) return;
      this.finish(time); this.set("sit", time);
      if (forced && !this.leaving) this.facingLeft = false;
      if (this.kind === "main" && !["yawn", "groom", "tap", "blink", "ear", "tail", "boop"].includes(name)) idleSince = time;
      this.reaction = name; this.reactStart = time;
      this.meowed = false;
      this.reactUntil = time + durations[name];
      this.el.classList.add("react-" + name); this.render(time);
    }
    finish(time) {
      const walk = this.reaction === "stretch" && this.walkAfterReaction;
      if (this.reaction) this.el.classList.remove("react-" + this.reaction);
      this.reaction = null; this.walkAfterReaction = false; this.set(walk ? "walk" : "sit", time);
    }
    index(time) {
      if (this.reaction) {
        if (this.reaction === "cancel") return null;
        const current = reactionFrame(this.reaction, time - this.reactStart, durations[this.reaction]);
        this.nextPose = this.reactStart + current.until;
        return current.index;
      }
      const value = this.link ? clipIndex(this.link, Math.max(0, time - this.linkStart)) : -1;
      if (value >= 0) return value;
      if (this.mode === "walk") {
        return frame(this.leaving ? "carry" : "walk", Math.floor(Math.max(0, time - walkStartMs(this)) / walkFrameMs(this))).index;
      }
      return null;
    }
    render(time) {
      if (this.warp?.step === "wait") return;
      let pose = this.reaction === "cancel" ? "sit" : this.reaction || (this.mode === "sleep" ? "sleep" : this.mode === "walk" ? "walk" : "sit");
      let drawPose = pose;
      if (!this.reaction && !this.busy() && !this.warp && !this.link && this.kind === "main" && !motion.matches && this.mode === "sit") {
        if (time < lookUntil) { pose = "look"; drawPose = "look"; }
        else if (running) { drawPose = "tail"; }
        else if (time - idleSince > SLEEP_AFTER / 2) { pose = "loaf"; drawPose = "loaf"; }
      }
      if (drawPose === "loaf") { if (!this.loafStart) this.loafStart = time; } else this.loafStart = 0;
      if (this.leaving && this.mode === "walk" && !this.warp) { pose = "carry"; drawPose = "carry"; }
      const b = floors.rect(this.floor), cx = b.left + this.x + W / 2;
      const direction = !this.reaction && !this.warp && this.mode !== "sleep" && !motion.matches && pointer &&
        pointer.y >= b.top && pointer.y <= b.bottom && pointer.x >= b.left && pointer.x <= b.right
        && Math.abs(pointer.x - cx) < 120 && time - pointer.since >= 180 ? Math.sign(pointer.x - cx) : 0;
      this.el.setAttribute("data-pet-gaze", String(direction));
      this.el.setAttribute("data-pet-link", this.link || "");
      this.el.setAttribute("data-pet-idle", drawPose !== pose ? drawPose : "");
      const step = drawPose === "tail" ? Math.floor(time / 200)
        : drawPose === "loaf" ? Math.min(2, Math.floor(Math.max(0, time - this.loafStart) / 220))
        : drawPose === "look" ? Math.min(1, Math.floor(Math.max(0, time - lookStart) / 140))
        : pose === "sit" && time % 16000 >= 14500 ? 1 : 0;
      this.lastRender = time;
      this.nextPose = drawPose === "tail" ? time + 200 - time % 200
        : drawPose === "loaf" && step < 2 ? this.loafStart + (step + 1) * 220
        : drawPose === "look" ? Math.min(lookUntil, step === 0 ? lookStart + 140 : Infinity)
        : drawPose === "sit" ? time + (step === 0 ? 14500 : 16000) - time % 16000
        : Infinity;
      const value = frame(drawPose, step, direction);
      value.pose = pose;
      let index = this.index(time);
      if (index !== null) value.index = index;
      this.draw(value);
    }
    draw(value) {
      this.el.setAttribute("data-pet-pose", value.pose);
      this.el.setAttribute("data-pet-art", pet.petSprites.artName(this.kind));
      const state = draw(this.ctx, this.body, this.kind, value);
      this.el.setAttribute("data-pet-art-state", state);
      if (value.pose === "yawn" && !this.meowed && !this.el.hidden && !document.hidden && !motion.matches
          && state === "ready" && pet.petSprites.mouthOpen(this.kind, value.index)) {
        this.meowed = true;
        playActivity?.("cat_yawn");
      }
    }
    place() {
      if (this.warp?.step === "wait") return;
      const [a, b] = bounds(this.floor);
      if (this.warp && (this.warp.step === "enter" || this.warp.step === "exit")) {
        floors.placeGate(this.floor, EDGE);
        this.x = clamp(this.x, a, b + W);
        const clip = clamp(this.x - b, 0, W);
        this.el.style.clipPath = clip > 0 ? `inset(0px ${clip}px 0px 0px)` : "";
        this.el.style.transform = `translateX(${this.x}px)`;
        this.el.classList.toggle("left", this.warp.step === "exit");
        return;
      }
      if (this.warp) floors.placeGate(this.floor, EDGE);
      this.el.style.clipPath = "";
      this.x = clamp(this.x, a, b);
      this.el.style.transform = `translateX(${this.x}px)`;
      const gaze = Number(this.el.getAttribute("data-pet-gaze") || 0);
      this.el.classList.toggle("left", this.warp?.step === "close" || (this.mode === "walk" ? this.target < this.x
        : this.leaving ? this.facingLeft : (gaze ? gaze < 0 : this.facingLeft)));
    }
    set(mode, time, target) {
      const previous = this.mode;
      this.mode = motion.matches ? "sit" : mode;
      if (this.mode !== "walk") this.approaching = null;
      if (this.mode === "sit" && this.nextTwitch < time) this.nextTwitch = time + delay(TWITCH_MIN, TWITCH_MAX);
      this.link = this.leaving || this.warp ? null : linkFor(previous, this.mode);
      this.linkStart = time; this.cycleStart = time; this.frame = 0;
      this.nextPose = time;
      this.el.classList.toggle("sleep", this.mode === "sleep");
      const [a, b] = bounds(this.floor);
      this.target = clamp(target === undefined ? a + Math.random() * (b - a) : target, a, b);
      this.until = time + (this.active() ? delay(ACTIVE_REST_MIN, ACTIVE_REST_MAX) : delay(IDLE_REST_MIN, IDLE_REST_MAX));
    }
    tick(time, delta) {
      if (this.mode === "gone") { if (time >= this.until) remove(this); return; }
      if (this.warp) { this.tickWarp(time, delta); return; }
      if (this.reaction && time >= this.reactUntil) {
        const daily = ["groom", "yawn"].includes(this.reaction) && this.active() && !this.busy();
        this.finish(time); if (daily) this.set(Math.random() < .35 ? "walk" : "sit", time);
      }
      if (this.reaction) { this.render(time); this.place(); return; }
      if (this.busy() && (!this.leaving || result?.helper !== this || result.phase !== "return")) {
        this.render(time); this.place(); return;
      }
      if (this.link && time - this.linkStart >= linkMs(this.link)) {
        this.link = null; this.cycleStart = time;
        this.nextPose = time;
        balanceFloors(time);
        if (this.warp) return;
      }
      if (this.kind === "main") {
        if (!running && this.mode === "sit" && time - idleSince <= SLEEP_AFTER && time >= this.nextIdle) {
          this.nextIdle = time + delay(12000, 16000); this.respond(time - idleSince > 18000 ? "yawn" : "groom", time);
        }
        if (this.reaction) return;
      }
      if (this.twitch(time)) return;
      const [a, b] = bounds(this.floor); this.target = clamp(this.target, a, b);
      if (this.leaving) {
        this.target = clamp(cats[0].x + (cats[0].x + W * .72 <= b ? W * .72 : -W * .72), a, b);
      }
      if (this.kind === "main" && !this.link && !running && time - idleSince >= SLEEP_AFTER && this.mode !== "sleep")
        this.set(this.mode === "walk" ? "sit" : "sleep", time);
      const restingLoaf = this.kind === "main" && !running && time - idleSince > SLEEP_AFTER / 2;
      if (!this.leaving && !restingLoaf && this.active() && !this.link && time >= this.until) this.daily(time);
      if (this.reaction || this.warp) return;
      if (this.mode === "walk" && !this.link) {
        const d = this.target - this.x, speed = walkSpeedAt(this) * delta / 1000;
        this.facingLeft = d < 0;
        if (Math.abs(d) <= Math.max(1, speed)) {
          this.x = this.target;
          const mate = this.approaching; this.approaching = null;
          if (this.leaving) {
            this.set("sit", time); this.el.classList.remove("returning"); result.until = time;
          } else if (mate) {
            this.set("sit", time); this.facingLeft = this.x > mate.x;
            if (mate.mode === "sit" && !mate.reaction && !mate.link && !mate.warp && !mate.busy()) mate.facingLeft = mate.x > this.x;
          } else if (this.active()) this.daily(time); else this.set("sit", time);
        } else this.x += Math.sign(d) * speed;
      } else if (this.mode === "sit" && !this.link && time > this.until) {
        this.set("sit", time);
      }
      if (this.link) this.render(time);
      const gazeDue = pointer && this.lastRender < pointer.since + 180 && time >= pointer.since + 180;
      const loafDue = this.mode === "sit" && this.kind === "main" && !running && time >= lookUntil
        && !this.loafStart && time - idleSince > SLEEP_AFTER / 2;
      const poseDue = this.mode === "walk" ? time - this.last >= walkFrameMs(this)
        : time >= this.nextPose || gazeDue || loafDue;
      if (!this.link && (poseDue || pointerChanged) && !this.warp) {
        if (poseDue) { this.last = time; this.frame++; }
        this.render(time);
      }
      this.place();
    }
    nextTick(time) {
      if (this.mode === "gone") return this.until;
      if (this.warp) {
        const w = this.warp;
        if (w.step === "wait") return !w.swap && w.to !== w.from ? w.until - GATE_MS : w.until;
        if (w.step === "close") return w.until;
        if (w.step === "open") return Math.min(w.until, this.cycleStart +
          (Math.floor((time - this.cycleStart) / walkFrameMs(this)) + 1) * walkFrameMs(this));
        return time;
      }
      if (this.reaction) return this.reactStart === time ? time : Math.min(this.nextPose, this.reactUntil);
      if (this.link) return this.linkStart + (Math.floor((time - this.linkStart) / LINK) + 1) * LINK;
      if (this.mode === "walk") return time;
      if (this.busy()) return Infinity;
      let due = this.nextPose;
      if (this.mode === "sleep") return due;
      if (pointer && this.lastRender < pointer.since + 180) due = Math.min(due, pointer.since + 180);
      if (this.active()) due = Math.min(due, this.until);
      if (this.kind !== "main") return Math.min(due, this.nextTwitch);
      if (running) return due;
      const loafAt = idleSince + SLEEP_AFTER / 2 + 1;
      due = Math.min(due, this.nextIdle, idleSince + SLEEP_AFTER);
      if (time < loafAt) due = Math.min(due, loafAt, Math.max(lookUntil, this.nextTwitch));
      return due;
    }
    popIn() {
      if (motion.matches) return;
      this.el.classList.add("pop-in");
      setTimeout(() => this.el.classList.remove("pop-in"), 800);
    }
  }
  Object.assign(Cat.prototype, warp.methods, daily.methods);
  let lastFrame = 0;
  function loop(time) {
    raf = 0;
    if (document.hidden || motion.matches || !cats.length) return;
    const delta = lastFrame ? Math.min(100, time - lastFrame) : 16;
    const count = cats.length;
    lastFrame = time;
    floors.withLayout(() => {
      advanceResults(time); cats.slice().forEach(c => c.tick(time, delta)); checkBoop(time); advanceResults(time); balanceFloors(time);
    });
    pointerChanged = false;
    if (cats.length !== count) updatePet(lastState);
    const due = Math.min(result?.until ?? Infinity, nextBoop > time ? nextBoop : Infinity,
      ...cats.map(c => c.nextTick(time)));
    if (due <= time) schedule();
    else {
      lastFrame = 0;
      scheduleWake(due);
    }
  }
  function cancelWake() {
    if (wakeTimer) window.clearTimeout(wakeTimer);
    wakeTimer = 0; wakeAt = Infinity;
  }
  function scheduleWake(due) {
    if (raf || due >= wakeAt) return;
    cancelWake();
    wakeAt = due;
    wakeTimer = window.setTimeout(() => {
      wakeTimer = 0; wakeAt = Infinity;
      loop(now());
    }, Math.max(0, Math.ceil(due - now())));
  }
  function schedule() {
    cancelWake();
    if (!raf && cats.length && !document.hidden && !motion.matches) raf = common.raf(loop);
  }
  function stop() { cancelWake(); if (raf) common.cancelRaf(raf); raf = 0; lastFrame = 0; pointerChanged = false; }
  function clearAiRestTimer() {
    if (aiRestTimer) window.clearTimeout(aiRestTimer);
    aiRestTimer = 0;
  }
  function setAiResting(next) {
    if (aiResting === next) return;
    aiResting = next;
    pet.petAi.setResting(next);
  }
  function scheduleAiRest() {
    clearAiRestTimer();
    if (!aiShown || aiActivityRunning || aiResting || document.hidden) return;
    const wait = Math.max(0, lastInputAt + AI_REST_AFTER - now());
    aiRestTimer = window.setTimeout(() => {
      aiRestTimer = 0;
      if (!aiShown || aiActivityRunning || document.hidden) return;
      if (now() - lastInputAt >= AI_REST_AFTER) setAiResting(true);
      else scheduleAiRest();
    }, wait);
  }
  function noteUserActivity() {
    lastInputAt = now();
    if (aiResting) setAiResting(false);
    if (aiShown && !aiActivityRunning && !document.hidden) scheduleAiRest();
  }
  function clear() {
    clearAiRestTimer();
    aiActivityRunning = false;
    setAiResting(false);
    stopActivities?.();
    stop(); pet.petAi.clear(); cats.forEach(c => c.el.remove()); cats = [];
    seenRuns = new Map(); seenRequests = new Map(); results = []; result = null; pointer = null;
    lookUntil = 0; lookStart = 0; nextBoop = 0;
    floors.clear(); layer = null;
  }
  function redraw() {
    if (cats.length) floors.withLayout(() => {
      cats.forEach(c => { if (c.warp && !boxesFit(c.warp.from, c.warp.to)) c.cancelWarp(now()); });
      balanceFloors(now());
      cats.forEach(c => { c.render(now()); c.place(); });
    });
    pet.petAi.redraw();
    schedule();
  }
  function updateAi(state, roomId, activity) {
    if (!aiShown || cats.length || layer || room !== roomId) { clear(); lastInputAt = now(); room = roomId; aiShown = true; }
    aiActivityRunning = Boolean(activity?.running);
    pet.petAi.update({ ...readCrew?.(state, roomId), sceneKind: state.settings?.pet_scene, playActivity });
    if (aiActivityRunning) { clearAiRestTimer(); setAiResting(false); }
    else if (!aiResting) {
      if (now() - lastInputAt >= AI_REST_AFTER) setAiResting(true);
      else scheduleAiRest();
    }
  }
  function updatePet(state) {
    if (!state) return;
    lastState = state;
    if (document.hidden) return;
    const roomId = state.active_room_id;
    const choice = previewPet === null ? (state.settings?.pet_choice || (state.settings?.pet_enabled === true ? "cream" : "none")) : previewPet;
    petChoice = choice;
    const enabled = (choice !== "none")
      && (state.rooms || []).some(r => r.id === roomId && !r.deleted_at);
    const activity = readActivity?.(state, roomId) || { running: false, count: 0 };
    lane.classList.toggle("pet-enabled", Boolean(enabled));
    lane.hidden = !enabled && !activity.running && !activity.shown;
    if (!enabled) { clear(); room = null; aiShown = false; return; }
    if (choice === "ai") { updateAi(state, roomId, activity); return; }
    if (aiShown) { clear(); aiShown = false; }
    pet.petSprites.ensureLoaded();
    if (room !== roomId) { clear(); room = roomId; idleSince = now(); running = false; }
    floors.withLayout(() => updateCats(state, roomId, activity));
    schedule();
  }
  function updateCats(state, roomId, activity) {
    if (!layer) {
      layer = floors.ensureLayers().upper;
      cats.push(new Cat("main", bounds("upper")[0] + 64));
    } else floors.ensureLayers();
    pet.aiScene.ensure(layer, readCrew?.(state, roomId, true)?.scene === true, state.settings?.pet_scene);
    if (running !== activity.running) {
      running = activity.running; idleSince = now();
      cats[0].nextIdle = now() + delay(9000, 14000);
      if (!cats[0].busy() && !cats[0].warp) {
        if (running && cats[0].mode === "sleep") cats[0].set("walk", now());
        else if (running) { cats[0].respond("stretch", now()); cats[0].walkAfterReaction = true; }
        else cats[0].set("sit", now());
      }
    }
    const desired = Math.min(3, activity.count);
    const runningRequests = (state.requests || []).filter(q => q.room_id === roomId && q.status === common.requestStatus.RUNNING);
    const activeRunIds = runningRequests.length ? new Set((state.runs || [])
      .filter(r => common.isActiveRequestStatus(r.status)).map(r => r.id)) : null;
    const requests = runningRequests.filter(q => activeRunIds.has(q.run_id));
    const active = requests.some(q => typeof q.task_relay === "boolean") ? requests.filter(q => q.task_relay) : requests.slice(1);
    signals(state, now(), active);
    const helpers = cats.filter(c => c.kind === "tux" && !c.leaving);
    helpers.forEach((c, i) => {
      if (!c.requestId && i >= desired) {
        c.leaving = true; if (!c.warp) { c.finish(now()); c.set("sit", now()); }
        if (motion.matches) remove(c); else results.push({outcome: common.requestStatus.CANCELLED, helper: c});
      }
    });
    const available = active.filter(q => !helpers.some(c => !c.leaving && c.requestId === q.id));
    const remaining = cats.filter(c => c.kind === "tux" && !c.leaving).length;
    for (let i = remaining; i < desired; i++) {
      if (cats.filter(c => c.kind === "tux").length >= 3) break;
      const c = new Cat("tux", cats[0].x + (i + 1) * W); c.requestId = available[i - remaining]?.id; c.runId = available[i - remaining]?.run_id; cats.push(c); c.popIn(); c.set("walk", now());
    }
    advanceResults(now()); balanceFloors(now()); cats.forEach(c => { c.render(now()); c.place(); });
  }
  document.addEventListener("visibilitychange", () => {
    floors.setPaused(document.hidden);
    pet.petAi.setHidden(document.hidden);
    if (document.hidden) { clearAiRestTimer(); hiddenSince = now(); stop(); stopActivities?.(); }
    else {
      const pause = hiddenSince === null ? 0 : now() - hiddenSince;
      hiddenSince = null;
      idleSince += pause;
      if (result) result.until += pause;
      if (lookUntil) lookUntil += pause;
      if (lookStart) lookStart += pause;
      if (nextBoop) nextBoop += pause;
      cats.forEach(c => c.resumeAfterPause(pause));
      updatePet(lastState);
      schedule();
    }
  });
  if (motion.addEventListener) motion.addEventListener("change", () => {
    pet.petAi.motionChanged();
    stop(); results = []; result = null; lookUntil = 0; lookStart = 0; floors.clearGates();
    cats.slice().forEach(c => {
      if (c.leaving) remove(c);
      else {
        if (c.warp || c.floor !== "upper") {
          c.warp = null; c.el.hidden = false; c.el.style.clipPath = "";
          c.floor = "upper"; c.el.remove(); if (layer) layer.appendChild(c.el);
        }
        c.finish(now()); c.clicks = [];
      }
    }); redraw(); schedule();
  });
  const textarea = document.getElementById("chat-textarea");
  if (textarea) textarea.addEventListener("input", () => {
    if (document.hidden || motion.matches || !cats.length) return;
    const t = now();
    if (t >= lookUntil) lookStart = t;
    lookUntil = t + LOOK_MS;
    const main = cats[0];
    if (main && !main.reaction && !main.warp && !main.busy()) {
      floors.withLayout(() => { main.render(t); main.place(); });
      schedule();
    }
  });
  document.addEventListener("pointermove", event => {
    if (document.hidden) return;
    noteUserActivity();
    if (motion.matches || !cats.length) return;
    pointer = { x: event.clientX, y: event.clientY, since: now() };
    pointerChanged = true;
    schedule();
  }, { passive: true });
  document.addEventListener("keydown", () => {
    if (!document.hidden) noteUserActivity();
  }, { passive: true });
  document.addEventListener("wheel", () => {
    if (!document.hidden) noteUserActivity();
  }, { passive: true });
  document.addEventListener("pointerleave", () => {
    pointer = null;
    if (document.hidden || motion.matches || !cats.length) return;
    pointerChanged = true;
    schedule();
  });
  floors.observeResize(redraw);
  pet.updatePet = updatePet;
  pet.getPetChoice = () => petChoice;
  pet.getPreviewPet = () => previewPet;
  pet.setPreviewPet = choice => { previewPet = choice; };
  pet.petSprites.onReady(redraw);
})();
