(function () {
  "use strict";
  const { pet } = window.ADesk;

  pet._petWarp = function (ctx) {
    const { W, EDGE, GATE_MS, WARP_WAIT_MS, floors, motion } = ctx;

    function catsOn(floor) {
      return ctx.cats.filter(c => c.mode !== "gone" && c.floor === floor);
    }
    function hasVacancy(floor) {
      return catsOn(floor).length < floors.capacity(floor, EDGE);
    }
    function boxesFit(from, to) {
      return floors.measure(from, EDGE).boxFits && floors.measure(to, EDGE).boxFits;
    }
    function canWarp(cat) {
      if (document.hidden || motion.matches || cat.warp || ctx.cats.some(c => c.warp)) return false;
      if (cat.mode === "gone" || cat.mode === "sleep" || cat.reaction || cat.link || cat.busy()) return false;
      return !ctx.pending;
    }
    function balanceFloors(time) {
      if (document.hidden || motion.matches || ctx.cats.some(c => c.warp)) return;
      for (const floor of ["upper", "lower"]) {
        const list = catsOn(floor);
        if (list.length <= floors.capacity(floor, EDGE)) continue;
        const targetFloor = floors.other(floor);
        if (!hasVacancy(targetFloor) || !boxesFit(floor, targetFloor)) continue;
        const candidate = [...list].reverse().find(c => canWarp(c));
        if (candidate) { candidate.startWarp(targetFloor, time); return; }
      }
    }

    const methods = {
      startWarp(toFloor, time) {
        if (motion.matches || this.warp || this.floor === toFloor || !boxesFit(this.floor, toFloor)) return;
        const trick = this.leaving ? 1 : Math.random();
        if (this.reaction) this.el.classList.remove("react-" + this.reaction);
        this.reaction = null; this.walkAfterReaction = false; this.link = null;
        this.mode = "walk"; this.cycleStart = time; this.last = time; this.facingLeft = false;
        this.el.classList.remove("sleep");
        const [, b] = ctx.bounds(this.floor);
        this.target = b + W;
        this.warp = { from: this.floor, to: trick < .25 ? this.floor : toFloor,
          shake: trick < .5, step: "open", until: time + GATE_MS };
        floors.showGate(this.floor, "open", EDGE);
        this.render(time); this.place();
      },
      cancelWarp(time) {
        const w = this.warp;
        if (!w) return;
        floors.hideGate(w.from); floors.hideGate(w.to);
        if (w.step === "wait") this.floor = w.to;
        this.warp = null; this.el.hidden = false; this.el.style.clipPath = "";
        this.el.remove();
        floors.layer(this.floor).appendChild(this.el);
        const result = ctx.result;
        if (this.leaving && result?.helper === this && result.phase === "return") {
          this.el.classList.remove("returning");
          result.phases = result.phases.filter((p, i) => i <= result.index || !["tap", "wait"].includes(p));
          result.until = time;
        }
        this.set("sit", time); this.render(time); this.place();
      },
      tickWarp(time, delta) {
        const w = this.warp;
        if (!boxesFit(w.from, w.to)) { this.cancelWarp(time); return; }
        floors.placeGate(w.from, EDGE); floors.placeGate(w.to, EDGE);
        if (w.step === "open") {
          if (time >= w.until) {
            w.step = "enter"; this.cycleStart = time; this.last = time;
            floors.showGate(w.from, "active", EDGE);
          }
          this.render(time); this.place(); return;
        }
        if (w.step === "enter") {
          const [, b] = ctx.bounds(this.floor), rightEdge = b + W;
          this.target = rightEdge; this.facingLeft = false;
          const speed = ctx.walkSpeedAt(this) * delta / 1000;
          this.x = Math.min(rightEdge, this.x + speed);
          if (this.x >= rightEdge) {
            w.step = "wait"; w.until = time + WARP_WAIT_MS;
            if (w.shake) floors.showGate(w.from, "shake", EDGE);
            this.el.hidden = true; this.el.style.clipPath = ""; return;
          }
          if (time - this.last >= ctx.walkFrameMs(this)) { this.last = time; this.frame++; }
          this.render(time); this.place(); return;
        }
        if (w.step === "wait") {
          if (!w.swap && w.to !== w.from && time >= w.until - GATE_MS) {
            w.swap = true;
            floors.showGate(w.from, "close", EDGE); floors.showGate(w.to, "open", EDGE);
          }
          if (time < w.until) return;
          if (w.to !== w.from) floors.hideGate(w.from);
          w.step = "exit"; this.floor = w.to;
          floors.ensureLayers();
          const targetLayer = floors.layer(this.floor) || ctx.layer;
          this.el.remove();
          targetLayer.appendChild(this.el);
          this.el.hidden = false;
          floors.showGate(this.floor, "active", EDGE);
          const [, b] = ctx.bounds(this.floor);
          this.x = b + W; this.target = b; this.facingLeft = true;
          this.mode = "walk"; this.cycleStart = time; this.last = time;
          this.render(time); this.place(); return;
        }
        if (w.step === "exit") {
          const [, b] = ctx.bounds(this.floor);
          this.target = b; this.facingLeft = true;
          const speed = ctx.walkSpeedAt(this) * delta / 1000;
          this.x = Math.max(b, this.x - speed);
          if (this.x <= b) {
            this.x = b; this.el.style.clipPath = "";
            w.step = "close"; w.until = time + GATE_MS;
            floors.showGate(this.floor, "close", EDGE);
            this.render(time); this.place(); return;
          }
          if (time - this.last >= ctx.walkFrameMs(this)) { this.last = time; this.frame++; }
          this.render(time); this.place(); return;
        }
        if (w.step === "close") {
          if (time < w.until) { this.place(); return; }
          floors.hideGate(this.floor);
          this.warp = null;
          if (this.leaving) {
            const result = ctx.result;
            if (result?.helper === this && result.phase === "return") {
              this.el.classList.add("returning"); this.set("walk", time, ctx.cats[0].x);
            } else this.set("sit", time);
          } else {
            const [a, b] = ctx.bounds(this.floor);
            this.set("walk", time, a + Math.random() * Math.max(0, b - W - a));
          }
          this.render(time); this.place();
        }
      }
    };

    return { catsOn, hasVacancy, boxesFit, canWarp, balanceFloors, methods };
  };
})();
