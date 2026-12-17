"use strict";
// The public homepage. It uses app.js's h() and api(). The scene replays ONE real run (web/demo-run.json, written by
// scripts/capture_hero_run.py from Verdict's own judge). Nothing here is typed or timed to look real: the verdicts, timings and
// leaderboard rows come from that file. Text from the file goes through textContent like everything else.

const reducedMotion = () => matchMedia("(prefers-reduced-motion: reduce)").matches;
const count = (el, to, ms) => { if (reducedMotion() || !ms) { el.textContent = String(to); return; } const t0 = performance.now(); const tick = (t) => { const k = Math.min(1, (t - t0) / ms); el.textContent = String(Math.round(to * k)); if (k < 1) requestAnimationFrame(tick); }; requestAnimationFrame(tick); };
const mb = (kbytes) => (kbytes / 1024).toFixed(1);

function homeNav() {
  return h("header", { class: "hnav" },
    h("a", { class: "hbrand", href: "#home", "aria-label": "Verdict home", translate: "no" }, "Verdict"),
    h("nav", { "aria-label": "Homepage" },
      h("a", { class: "hlink", href: "#practice" }, "Contest"),
      h("a", { class: "hlink", href: "#run" }, "Recorded run"),
      h("a", { class: "hlink", href: "#how" }, "How it works"),
      h("a", { class: "hlink", href: "#leaderboard" }, "Leaderboard")),
    h("a", { class: "hbtn", href: "#contest" }, "Open contest"));
}

// ---------------------------------------------------------------------------------------------------- the hero image: one line of code, one verdict
function codeLines(run, scene) {
  // Line 2 carries the mistake: "print(a + b" + [" + 1"] + ")". The bracketed span is what the scene highlights and then removes.
  const src = run.attempts[0].source.split("\n"), fixed = run.attempts[1].source.split("\n");
  const wrongLine = src[1], at = wrongLine.indexOf(" + 1)");
  const head = wrongLine.slice(0, at), tail = wrongLine.slice(at + " + 1".length);
  const chg = h("span", { class: "chg" }, " + 1");
  scene.chg = chg; scene.rightLine = fixed[1];
  return h("pre", { class: "code" },
    h("span", { class: "ln ctx" }, h("i", {}, "1"), h("span", { class: "tx" }, src[0])),
    h("span", { class: "ln key" }, h("i", {}, "2"), h("span", { class: "tx" }, head, chg, tail)));
}

function buildScene(run) {
  const [a1, a2] = run.attempts;
  const A = run.problem.label;
  const scene = {};
  const submit = h("span", { class: "sbtn" }, "Submit");
  const n = h("span", { class: "vs-n" }, "Attempt 1");
  const body = h("div", { class: "vs-body" });
  const note = h("p", { class: "vs-note" }, "");
  const pen = h("b", { class: "vs-pen" }, "0");
  const verdictEl = (a) => [h("span", { class: `att-v verdict ${a.verdict}` }, a.verdict), h("span", { class: "att-t" }, a.verdict === "AC" ? "Accepted" : "Wrong answer")];
  const idle = () => body.replaceChildren(h("span", { class: "vs-j" }, "Not submitted yet"));
  const judging = () => body.replaceChildren(h("span", { class: "vs-j judging" }, "Judging…"));
  const codeEl = codeLines(run, scene);
  const root = h("div", { class: "scene", "data-step": "0" },
    h("div", { class: "bar" }, h("span", { class: "tag" }, A), h("span", { class: "bar-t" }, run.problem.title), h("span", { class: "grow" }), h("span", { class: "lang" }, "Python 3"), submit),
    codeEl,
    h("div", { class: "vstage", "aria-hidden": "true" }, n, body, note));
  const score = (on, ms) => { note.className = on ? "vs-note score" : "vs-note"; if (on) { note.replaceChildren(`${b1.solved} solved · penalty `, pen); count(pen, b1.penalty, ms); } };
  const b1 = run.board_after;

  const sets = {
    0: () => { root.dataset.step = "0"; chg(); n.textContent = "Attempt 1"; idle(); submit.className = "sbtn"; score(false); note.textContent = ""; },
    1: () => { root.dataset.step = "1"; submit.className = "sbtn press"; judging(); },
    2: () => { root.dataset.step = "2"; submit.className = "sbtn"; body.replaceChildren(...verdictEl(a1)); note.textContent = "The extra + 1 is the mistake."; chgMark(); },
    3: () => { root.dataset.step = "3"; chgGone(); note.textContent = "Remove it and submit again."; },
    4: () => { root.dataset.step = "4"; submit.className = "sbtn press"; n.textContent = "Attempt 2"; judging(); note.textContent = ""; },
    5: () => { root.dataset.step = "5"; submit.className = "sbtn"; body.replaceChildren(...verdictEl(a2)); note.textContent = "Fixed."; },
    6: () => { root.dataset.step = "6"; score(true, 700); },
  };
  function chg() { scene.chg.className = "chg"; }
  function chgMark() { scene.chg.className = "chg marked"; }
  function chgGone() { scene.chg.className = "chg gone"; }
  // The reduced-motion view: the whole story at once, with the removed text still visible and struck through.
  function showAll() {
    sets[5](); sets[6](); root.dataset.step = "static"; scene.chg.className = "chg struck"; n.textContent = "Attempt 2";
  }
  return { root, sets, showAll };
}

const STEP_AT = [0, 1800, 3100, 5500, 6800, 8000, 8900];   // ms from the start of the replay: time to read the line, hold the Wrong answer, remove + 1, then Accepted and the score. The real cooldown (10 s) is not waited out
function scenePlayer(scn, ctl) {
  let timers = [], at = -1, paused = false;
  const stop = () => { timers.forEach(clearTimeout); timers = []; };
  const sync = () => { ctl.pause.textContent = paused ? "Play" : "Pause"; ctl.pause.disabled = at >= STEP_AT.length - 1; ctl.skip.disabled = at >= STEP_AT.length - 1; };
  const run = (from) => {                                  // schedule steps from..end, keeping their original spacing
    stop(); const base = STEP_AT[from];
    STEP_AT.forEach((t, i) => { if (i >= from) timers.push(setTimeout(() => { at = i; scn.sets[i](); scn.root.classList.toggle("playing", i < STEP_AT.length - 1); sync(); }, t - base)); });
  };
  const play = () => { paused = false; at = -1; scn.root.classList.remove("static"); run(0); };
  const pause = () => { if (at >= STEP_AT.length - 1) return; if (paused) { paused = false; run(Math.min(at + 1, STEP_AT.length - 1)); } else { paused = true; stop(); } sync(); };
  const skip = () => { stop(); paused = false; for (let i = at + 1; i < STEP_AT.length; i++) scn.sets[i](); at = STEP_AT.length - 1; scn.root.classList.remove("playing"); sync(); };
  return { play, pause, skip, stop };
}

async function sceneFigure(run) {
  const fig = h("figure", { class: "hero-fig", id: "demo" });
  if (!run || !run.attempts || run.attempts.length < 2) { fig.hidden = true; return { fig }; }
  const scn = buildScene(run);
  const replay = h("button", { class: "replay", type: "button", "data-testid": "replay" }, "Replay");
  const pauseBtn = h("button", { class: "replay", type: "button", "data-testid": "pause" }, "Pause");
  const skipBtn = h("button", { class: "replay", type: "button", "data-testid": "skip" }, "Skip to result");
  const player = scenePlayer(scn, { pause: pauseBtn, skip: skipBtn });
  replay.addEventListener("click", player.play); pauseBtn.addEventListener("click", player.pause); skipBtn.addEventListener("click", player.skip);
  const description = `A recorded run on problem ${run.problem.label}. The first attempt printed a + b + 1 and got ${run.attempts[0].verdict} in ${run.attempts[0].time_ms} ms. Removing the + 1 and resubmitting got ${run.attempts[1].verdict} in ${run.attempts[1].time_ms} ms.`;
  const ctl = h("div", { class: "ctl" }, pauseBtn, skipBtn, replay);
  fig.append(h("div", { class: "slab-wrap" }, h("span", { class: "tilt" }, "Recorded run"), h("div", { class: "slab", role: "img", "aria-label": description }, scn.root)), ctl);
  if (reducedMotion()) { scn.showAll(); replay.textContent = "Replay without animation"; pauseBtn.disabled = true; skipBtn.disabled = true; }
  else { scn.sets[0](); const start = () => setTimeout(player.play, 900); /* after the entrance has settled */ document.readyState === "complete" ? start() : addEventListener("load", start, { once: true }); }
  fig.player = player;
  return { fig };
}

// ---------------------------------------------------------------------------------------------------- how judging works
function howSection(run) {
  const a = run && run.attempts, A = run ? run.problem.label : "A";
  const steps = [
    ["Submit", "The API checks your size and cooldown, stores the code under your account and answers at once. Your code stays in the editor.", "POST /api/submissions → 202 Accepted"],
    ["Queue", "The attempt waits in a queue. If the queue delivers the same message twice, it is judged once and scored once.", "one attempt, one verdict, one score"],
    ["Judge", "A sandbox with no network runs your program on hidden tests with a CPU and memory limit, and compares the output.", a ? `attempt 1: ${a[0].verdict} · ${a[0].time_ms} ms · ${mb(a[0].mem_kb)} MB` : ""],
    ["Score", "The verdict goes into a ledger, and the leaderboard is worked out from it. The first Accepted counts. Each earlier wrong try adds 20 penalty minutes.", run ? `attempt 2: ${a[1].verdict}, so ${run.contestant} has ${run.board_after.solved} solved, penalty ${run.board_after.penalty}` : ""],
  ];
  return h("section", { class: "band how", id: "how", "aria-labelledby": "how-h" }, h("div", { class: "band-in" },
    h("h2", { id: "how-h" }, "How judging works"),
    h("p", { class: "how-lead" }, run ? "Follow the attempt from the recording, print(a + b + 1), through the four stages." : "Follow one attempt through the four stages."),
    h("ol", { class: "steps" }, steps.map(([t, d, ev], i) => h("li", {}, h("span", { class: "sn", "aria-hidden": "true" }, String(i + 1)), h("h3", {}, t), h("p", {}, d), ev ? h("code", { class: "ev" }, ev) : ""))),
    h("p", { class: "how-foot" }, "Verdicts: AC accepted, WA wrong answer, TLE time limit, MLE memory limit, RE runtime error, CE compile error."),
    h("div", { class: "how-cta" }, h("a", { class: "hbtn", href: "#contest" }, "Open contest"), h("a", { class: "hlink quiet", href: "#leaderboard" }, "See the leaderboard"))));
}

// ---------------------------------------------------------------------------------------------------- the white content area
function practiceSection(run) {
  const A = run ? run.problem.label : "A", title = run ? run.problem.title : "A + B";
  return h("section", { class: "band", id: "practice", "aria-labelledby": "practice-h" },
    h("div", { class: "band-in two" },
      h("div", {},
        h("h2", { id: "practice-h" }, "Practice contest"),
        h("p", { class: "band-lead" }, `${state.contest.name}. Pick the problem, write Python or C++, and submit. A short cooldown separates submissions, and you can keep editing while you wait.`),
        h("p", { class: "band-lead soft" }, "Sign in or create an account to enter. The leaderboard is public.")),
      h("div", { class: "pcard" },
        h("div", { class: "pcard-top" }, h("span", { class: "tag" }, A), h("h3", {}, title)),
        h("dl", { class: "pmeta" },
          h("div", {}, h("dt", {}, "Languages"), h("dd", {}, `${LANG_NAME.python} · ${LANG_NAME.cpp}`)),
          h("div", {}, h("dt", {}, "Scoring"), h("dd", {}, "ICPC-style: solved, then penalty"))),
        h("div", { class: "pcard-cta" }, h("a", { class: "hbtn", href: "#contest" }, "Open contest"), h("a", { class: "hlink quiet", href: "#leaderboard" }, "View the leaderboard")))));
}

function runSection(run) {
  if (!run) return "";
  const A = run.problem.label, [a1, a2] = run.attempts, b0 = run.board_before, b1 = run.board_after;
  const cell = (c) => (c.solved ? `+${c.tries - 1 || ""} (${c.minute})` : `−${c.tries}`);
  const line = (a) => a.source.split("\n")[1];
  const att = (i, a) => h("tr", {}, h("td", {}, `Attempt ${i}`), h("td", { class: "vc" }, h("span", { class: `badge verdict ${a.verdict}` }, a.verdict), " ", a.verdict === "AC" ? "Accepted" : "Wrong answer"), h("td", { class: "num" }, `${a.time_ms} ms`), h("td", { class: "num" }, `${mb(a.mem_kb)} MB`), h("td", {}, h("code", {}, line(a))));
  const brow = (label, b) => h("tr", {}, h("td", {}, label), h("td", { class: "num" }, String(b.rank)), h("td", { class: "num" }, String(b.solved)), h("td", { class: "num" }, String(b.penalty)), h("td", { class: `num ${b.problems[A].solved ? "cell-ok" : "cell-bad"}` }, cell(b.problems[A])));
  return h("section", { class: "band tint", id: "run", "aria-labelledby": "run-h" },
    h("div", { class: "band-in" },
      h("h2", { id: "run-h" }, "The recorded run, in detail"),
      h("p", { class: "band-lead" }, `One real run on Verdict's own judge (${run.where}, ${run.captured}). Contestant ${run.contestant} submitted twice, with a ${run.cooldown_s} second cooldown between the attempts.`),
      h("div", { class: "detail-grid" },
        h("div", {}, h("h3", {}, "Attempts"), h("div", { class: "table-wrap" }, h("table", {},
          h("thead", {}, h("tr", {}, ["Attempt", "Verdict", "Time", "Memory", "Line 2 of the code"].map((t, i) => h("th", { class: i === 2 || i === 3 ? "num" : "" }, t)))),
          h("tbody", {}, att(1, a1), att(2, a2))))),
        h("div", {}, h("h3", {}, "Standings after each attempt"), h("div", { class: "table-wrap" }, h("table", {},
          h("thead", {}, h("tr", {}, h("th", {}, "After"), h("th", { class: "num" }, "Rank"), h("th", { class: "num" }, "Solved"), h("th", { class: "num" }, "Penalty (min)"), h("th", { class: "num" }, A))),
          h("tbody", {}, brow("Attempt 1", b0), brow("Attempt 2", b1)))),
          h("p", { class: "legend" }, `Only one contestant was in this recording, so the rank is 1 both times. Penalty is the minute of the first Accepted (${b1.problems[A].minute}) plus 20 for each earlier wrong try.`)))));
}

async function viewHome(main) {
  document.title = "Verdict: solve a problem, climb the standings";
  let run = null; try { const r = await fetch("/demo-run.json", { credentials: "same-origin" }); if (r.ok) run = await r.json(); } catch (_) { /* no recording: the scene is simply left out */ }
  const { fig } = await sceneFigure(run);
  main.append(h("div", { class: "home-wrap" },
    h("section", { class: "hero" }, homeNav(),
      h("h1", {}, "Solve a problem.", h("br"), "Climb the standings."),
      h("div", { class: "hero-grid" },
        fig,
        h("div", { class: "hero-side" },
          h("p", { class: "hero-sub" }, "Submit Python or C++, watch a sandboxed judge run it against hidden tests, and see the ICPC-style standings move."),
          h("div", { class: "hero-cta" }, h("a", { class: "hbtn big", href: "#contest" }, "Open contest")),
          h("p", { class: "hero-cap" }, h("a", { class: "hlink quiet", href: "#run" }, "See the recorded run in detail"))))),
    practiceSection(run), runSection(run), howSection(run),
    h("footer", { class: "hfoot" }, h("span", { translate: "no" }, "Verdict"), h("span", { class: "muted" }, state.contest.name), h("a", { class: "hlink", href: "#contest" }, "Open contest"), h("a", { class: "hlink", href: "#leaderboard" }, "Leaderboard"))));
  if (fig.player) state.timers.push({ cancel: () => fig.player.stop() });
}
