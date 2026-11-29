(function () {
  "use strict";

  const { common, pet } = window.ADesk;

  pet._petResults = function (ctx) {
    const { W, EXIT, durations, delay, motion } = ctx;

    function signals(state, time, active) {
      const room = ctx.room, seenRequests = ctx.seenRequests;
      const runs = (state.runs || []).filter(r => r.room_id === room);
      const requests = (state.requests || []).filter(q => q.room_id === room), ended = new Set();
      active.forEach(q => { if (!seenRequests.has(q.id)) seenRequests.set(q.id, {...q, task_relay: true}); });
      seenRequests.forEach(q => {
        if (q.handled || active.some(a => a.id === q.id)) return;
        const current = requests.find(a => a.id === q.id), run = runs.find(r => r.id === q.run_id);
        const outcome = common.isTerminalStatus(current?.status) ? current.status : common.isTerminalStatus(run?.status) ? run.status : "cancelled";
        q.handled = true; ended.add(q.run_id);
        const helper = ctx.cats.find(c => c.requestId === q.id);
        if (helper) { helper.leaving = true; if (!helper.warp) { helper.finish(time); helper.set("sit", time); } }
        if (motion.matches) { if (helper) ctx.remove(helper); return; }
        ctx.results.push({outcome, helper, requestId: q.id, runId: q.run_id});
      });
      const seenRuns = ctx.seenRuns;
      runs.forEach(r => {
        if (["running", "queued"].includes(seenRuns.get(r.id)) && common.isTerminalStatus(r.status)) {
          const related = requests.filter(q => q.run_id === r.id);
          const delegated = [...seenRequests.values()].some(q => q.run_id === r.id);
          const main = related.some(q => !seenRequests.has(q.id));
          if (delegated && (!main || (ended.has(r.id) && !related.some(q => !seenRequests.has(q.id) && common.isTerminalStatus(q.status))))) return;
          if (!motion.matches) ctx.results.push({outcome: r.status});
        }
      });
      ctx.seenRuns = new Map(runs.map(r => [r.id, r.status]));
      const waiting = (state.requests || []).some(q => q.room_id === room && q.status === "pending");
      if (waiting !== ctx.pending) {
        ctx.pending = waiting; ctx.cats[0].nextTap = time + delay(6000, 10000);
        if (!ctx.pending && ctx.cats[0].reaction === "tap" && !ctx.cats[0].busy()) ctx.cats[0].finish(time);
      }
    }

    function advanceResults(time) {
      if (document.hidden || motion.matches) return;
      while (ctx.result || ctx.results.length) {
        let result = ctx.result;
        if (!result) {
          if (ctx.cats.some(c => c.warp)) return;
          const next = ctx.results[0];
          if (next.requestId && !next.helper) {
            if (ctx.cats.filter(c => c.kind === "tux").length >= 3) return;
            next.helper = ctx.newCat("tux", ctx.cats[0].x + W); next.helper.leaving = true;
            next.helper.requestId = next.requestId; next.helper.runId = next.runId; ctx.cats.push(next.helper);
          }
          result = ctx.result = ctx.results.shift(); result.index = -1;
          const success = result.outcome === "completed", failed = result.outcome === "failed";
          result.phases = success ? ["stretch", "celebrate", "affection"] : failed ? ["surprise", "sad"] : ["cancel"];
          if (result.helper) result.phases = (success || failed ? result.phases : []).concat("return", success || failed ? "tap" : "wait", failed ? ["celebrate", "exit"] : ["exit"]);
          result.until = time;
          ctx.cats[0].finish(time); ctx.cats[0].set("sit", time);
        }
        if (time < result.until) return;
        const helper = result.helper, main = ctx.cats[0];
        main.finish(time); if (helper) helper.finish(time);
        const phase = result.phases[++result.index]; result.phase = phase;
        if (!phase) {
          if (helper && ctx.cats.includes(helper)) ctx.remove(helper);
          ctx.result = null; ctx.idleSince = time; ctx.cats[0].nextIdle = time + delay(9000, 14000); continue;
        }
        if (phase === "return") {
          if (helper.floor !== main.floor && !ctx.boxesFit(helper.floor, main.floor)) {
            result.phases = result.phases.filter((p, i) => i <= result.index || !["tap", "wait"].includes(p));
            result.until = time; continue;
          }
          helper.el.classList.add("returning");
          if (helper.floor !== main.floor) helper.startWarp(main.floor, time);
          else helper.set("walk", time, main.x);
          result.until = Infinity;
        } else if (phase === "exit") {
          helper.el.classList.add("pop-out");
          helper.mode = "gone"; helper.until = time + EXIT; result.until = helper.until;
        } else if (phase === "wait") result.until = time + 2600;
        else {
          const afterReturn = result.phases.indexOf("return") < result.index && result.phases.includes("return");
          if (!helper || phase === "tap" || (!afterReturn && phase !== "sad")) main.respond(phase, time, true);
          if (helper && phase !== "tap") helper.respond(phase, time, true);
          result.until = time + durations[phase];
        }
        main.render(time); if (helper) { helper.render(time); helper.place(); }
        return;
      }
    }

    return { signals, advanceResults };
  };
})();
