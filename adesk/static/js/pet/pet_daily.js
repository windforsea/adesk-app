(function () {
  "use strict";

  const { pet } = window.ADesk;

  pet._petDaily = function (ctx) {
    const { W, delay, now, floors, motion, BOOP_MIN, BOOP_MAX, SLEEP_AFTER,
      TWITCH_MIN, TWITCH_MAX, WARP_CHANCE } = ctx;

    function mainBlocked(cat, time) {
      return cat.kind === "main" && (ctx.pending || time < ctx.lookUntil
        || (!ctx.running && time - ctx.idleSince > SLEEP_AFTER / 2));
    }
    function checkBoop(time) {
      const cats = ctx.cats;
      if (document.hidden || motion.matches || cats.length < 2 || time < ctx.nextBoop) return;
      for (let i = 0; i < cats.length; i++) {
        const a = cats[i];
        if (a.mode !== "sit" || a.reaction || a.link || a.warp || a.busy()) continue;
        if (mainBlocked(a, time)) continue;
        for (let j = i + 1; j < cats.length; j++) {
          const b = cats[j];
          if (b.floor !== a.floor || b.mode !== "sit" || b.reaction || b.link || b.warp || b.busy()) continue;
          if (mainBlocked(b, time)) continue;
          const dx = b.x - a.x;
          if (Math.abs(dx) > W || dx === 0) continue;
          const facing = dx > 0 ? (!a.facingLeft && b.facingLeft) : (a.facingLeft && !b.facingLeft);
          if (!facing) continue;
          ctx.nextBoop = time + delay(BOOP_MIN, BOOP_MAX);
          a.respond("boop", time);
          b.respond("boop", time);
          return;
        }
      }
    }

    const methods = {
      petClick() {
        if (document.hidden || motion.matches || this.busy() || this.warp) return;
        ctx.idleSince = now(); this.set("sit", now());
        this.nextIdle = now() + delay(9000, 14000);
        this.clicks = this.clicks.filter(t => now() - t <= 2000); this.clicks.push(now());
        if (this.clicks.length >= 3) this.respond("tail", now());
        else this.respond("pet", now());
        this.el.classList.remove("petted"); void this.el.offsetWidth; this.el.classList.add("petted");
        this.render(now());
        setTimeout(() => this.el.classList.remove("petted"), 1000);
      },
      twitch(time) {
        const canTwitch = !motion.matches && !this.busy() && !this.warp && !this.link && !this.reaction && this.mode === "sit"
          && (this.kind !== "main" || (!ctx.running && !ctx.pending && time >= ctx.lookUntil && time - ctx.idleSince <= SLEEP_AFTER / 2));
        if (!canTwitch || time < this.nextTwitch) return false;
        this.nextTwitch = time + delay(TWITCH_MIN, TWITCH_MAX);
        this.respond(Math.random() < .5 ? "blink" : "ear", time);
        return true;
      },
      daily(time) {
        const choice = Math.random(), targetFloor = floors.other(this.floor);
        const movable = ctx.canWarp(this) && ctx.hasVacancy(targetFloor) && ctx.boxesFit(this.floor, targetFloor);
        if (movable && choice < WARP_CHANCE) { this.startWarp(targetFloor, time); return; }
        const rest = movable ? (choice - WARP_CHANCE) / (1 - WARP_CHANCE) : choice;
        const mates = ctx.catsOn(this.floor).filter(c => c !== this && !c.warp && !c.leaving && !c.busy());
        if (mates.length) {
          if (rest < .1) {
            const mate = mates[Math.floor(Math.random() * mates.length)];
            const [a, b] = ctx.bounds(this.floor);
            const gap = W * .8;
            const front = mate.facingLeft ? mate.x - gap : mate.x + gap;
            const back = mate.facingLeft ? mate.x + gap : mate.x - gap;
            const target = front >= a && front <= b ? front : back;
            this.set("walk", time, target);
            this.approaching = mate;
            return;
          }
          const scaled = (rest - .1) / .9;
          if (scaled < .65) this.set(scaled < .35 ? "walk" : "sit", time);
          else this.respond(scaled < .85 ? "groom" : "yawn", time);
          return;
        }
        if (rest < .65) this.set(rest < .35 ? "walk" : "sit", time);
        else this.respond(rest < .85 ? "groom" : "yawn", time);
      }
    };

    return { checkBoop, methods };
  };
})();
