"use strict";
// The public homepage. It uses app.js's h() and api(). The scene replays ONE real run (web/demo-run.json, written by
// scripts/capture_hero_run.py from Verdict's own judge). Nothing here is typed or timed to look real: the verdicts, timings and
// leaderboard rows come from that file. Text from the file goes through textContent like everything else.

const reducedMotion = () => matchMedia("(prefers-reduced-motion: reduce)").matches;
const count = (el, to, ms) => { if (reducedMotion() || !ms) { el.textContent = String(to); return; } const t0 = performance.now(); const tick = (t) => { const k = Math.min(1, (t - t0) / ms); el.textContent = String(Math.round(to * k)); if (k < 1) requestAnimationFrame(tick); }; requestAnimationFrame(tick); };
const mb = (kbytes) => (kbytes / 1024).toFixed(1);

// Run fn once, when el is at least partly on screen (so the replay is seen from its first moment).
function whenVisible(el, fn) {
  if (!("IntersectionObserver" in window)) { fn(); return; }
  const io = new IntersectionObserver((es) => { if (es.some((e) => e.isIntersecting)) { io.disconnect(); fn(); } }, { threshold: 0.5 });
  io.observe(el); state.timers.push({ cancel: () => io.disconnect() });
}
// The contest chip is computed from the contest's real start and end times (the server's, compared with this browser's clock).
function contestChip() {
  const c = state.contest, now = Date.now() / 1000, span = (s) => { const d = Math.floor(s / 86400), hh = Math.floor((s % 86400) / 3600), m = Math.floor((s % 3600) / 60); return d ? `${d}d ${hh}h` : hh ? `${hh}h ${m}m` : `${Math.max(1, m)}m`; };
  if (now < c.start) return { live: false, text: `Opens in ${span(c.start - now)}` };
  if (now >= c.end) return { live: false, text: "Contest ended" };
  return { live: true, text: `Contest live · ${span(c.end - now)} left` };
}

function homeNav() {
  return h("header", { class: "hnav" },
    h("a", { class: "hbrand", href: "#home", "aria-label": "verdict: home", translate: "no" }, "verdict", h("span", { class: "colon" }, ":")),
    h("nav", { "aria-label": "Homepage" },
      h("a", { class: "hlink", href: "#run-sheet" }, "Watch it judge"),
      h("a", { class: "hlink", href: "#how" }, "How it works"),
      h("a", { class: "hlink", href: "#practice" }, "Contest"),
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
  else { scn.sets[0](); whenVisible(fig, () => setTimeout(player.play, 500)); }   // the replay starts when the scene is actually on screen
  fig.player = player;
  return { fig };
}

// ---------------------------------------------------------------------------------------------------- the sheets below the hero
const trace = () => h("div", { class: "trace", "aria-hidden": "true" });
const eyebrow = (t) => h("p", { class: "eyebrow" }, t);

function replaySheet(fig, run) {
  return h("section", { class: "sheet dark overlap", id: "run-sheet", "aria-labelledby": "run-h" },
    h("div", { class: "split" },
      h("div", { class: "split-text" },
        eyebrow("Recorded run"),
        h("h2", { id: "run-h" }, "One wrong line, one fix, one verdict."),
        trace(),
        h("p", { class: "lead" }, run ? `This is a real run on Verdict's own judge (${run.where}, ${run.captured}). The first attempt printed a + b + 1 and got ${run.attempts[0].verdict}. Removing the + 1 got ${run.attempts[1].verdict}.` : "A recording of a real run is not available."),
        h("p", { class: "lead soft" }, "The timings and standings from this run are in the detail section below."),
        h("a", { class: "hbtn ghost", href: "#run" }, "See the run in detail")),
      fig));
}

function travelSheet(run) {
  const a = run && run.attempts, b1 = run && run.board_after;
  const steps = [
    ["Submit", "The API checks size and cooldown, stores your code and its timestamp under your account, and answers at once. The code stays in your editor.", "POST /api/submissions → 202"],
    ["Queued", "The attempt waits with the status PENDING. If the queue delivers the same message twice, it is judged once and scored once.", "status: PENDING"],
    ["Judging", "A sandbox with no network runs your program on hidden tests with CPU and memory limits and compares the output.", a ? `attempt 1: ${a[0].time_ms} ms · ${mb(a[0].mem_kb)} MB` : "status: RUNNING"],
    ["Verdict", "The verdict is written with the score, and the standings are worked out from that ledger. The first Accepted counts; each earlier wrong try adds 20 penalty minutes.", b1 ? `${run.contestant}: ${b1.solved} solved, penalty ${b1.penalty}` : "status: DONE"],
  ];
  return h("section", { class: "sheet light", id: "how", "aria-labelledby": "how-h" },
    eyebrow("How a submission travels"), h("h2", { id: "how-h" }, "From your editor to the standings."), trace(),
    h("ol", { class: "route" }, steps.map(([t, d, ev], i) => h("li", {}, h("span", { class: "node", "aria-hidden": "true" }, String(i + 1)), h("h3", {}, t), h("p", {}, d), h("code", { class: "ev" }, ev)))),
    h("p", { class: "fine" }, "Verdicts: AC accepted, WA wrong answer, TLE time limit, MLE memory limit, RE runtime error, CE compile error."));
}

function trustSheet() {
  const tiles = [
    ["One verdict, one score", "A retry or a duplicate message is judged once and scored once. The score is written in the same transaction as the verdict.", "Checked locally: 200 scripted submissions with 60 duplicate messages and a killed worker, 1 verdict and 1 score each."],
    ["Status read from records", "Every state you see (waiting, judging, verdict) is read from your submission's stored record, with its stored timestamps. Nothing is estimated.", "The page shows no queue position, because the API does not record one."],
    ["A crash does not lose a submission", "A submission is stored before it is queued. If a judge stops mid-run, another one takes over when the lease runs out. A sweeper re-queues anything that never reached the queue.", "Checked locally, including a worker killed with kill -9. Not yet run on AWS."],
  ];
  return h("section", { class: "sheet dark overlap", id: "trust", "aria-labelledby": "trust-h" },
    eyebrow("Why you can trust the scoreboard"), h("h2", { id: "trust-h" }, "Three promises, each checked."), trace(),
    h("div", { class: "tiles" }, tiles.map(([t, d, n]) => h("article", { class: "tile" }, h("h3", {}, t), h("p", {}, d), h("p", { class: "tile-note" }, n)))));
}

function runSheet(run) {
  if (!run) return "";
  const A = run.problem.label, [a1, a2] = run.attempts, b0 = run.board_before, b1 = run.board_after;
  const cell = (c) => (c.solved ? `+${c.tries - 1 || ""} (${c.minute})` : `−${c.tries}`);
  const line = (a) => a.source.split("\n")[1];
  const att = (i, a) => h("tr", {}, h("td", {}, `Attempt ${i}`), h("td", { class: "vc" }, h("span", { class: `badge verdict ${a.verdict}` }, a.verdict), " ", a.verdict === "AC" ? "Accepted" : "Wrong answer"), h("td", { class: "num" }, `${a.time_ms} ms`), h("td", { class: "num" }, `${mb(a.mem_kb)} MB`), h("td", {}, h("code", {}, line(a))));
  const brow = (label, b) => h("tr", {}, h("td", {}, label), h("td", { class: "num" }, String(b.rank)), h("td", { class: "num" }, String(b.solved)), h("td", { class: "num" }, String(b.penalty)), h("td", { class: `num ${b.problems[A].solved ? "cell-ok" : "cell-bad"}` }, cell(b.problems[A])));
  return h("section", { class: "sheet light", id: "run", "aria-labelledby": "run-d-h" },
    eyebrow("The recorded run, in detail"), h("h2", { id: "run-d-h" }, "What the judge recorded."), trace(),
    h("p", { class: "lead" }, `Contestant ${run.contestant} submitted twice, with a ${run.cooldown_s} second cooldown between the attempts.`),
    h("div", { class: "detail-grid" },
      h("div", {}, h("h3", {}, "Attempts"), h("div", { class: "table-wrap" }, h("table", {},
        h("thead", {}, h("tr", {}, ["Attempt", "Verdict", "Time", "Memory", "Line 2 of the code"].map((t, i) => h("th", { class: i === 2 || i === 3 ? "num" : "" }, t)))),
        h("tbody", {}, att(1, a1), att(2, a2))))),
      h("div", {}, h("h3", {}, "Standings after each attempt"), h("div", { class: "table-wrap" }, h("table", {},
        h("thead", {}, h("tr", {}, h("th", {}, "After"), h("th", { class: "num" }, "Rank"), h("th", { class: "num" }, "Solved"), h("th", { class: "num" }, "Penalty (min)"), h("th", { class: "num" }, A))),
        h("tbody", {}, brow("Attempt 1", b0), brow("Attempt 2", b1)))),
        h("p", { class: "legend" }, `Only one contestant was in this recording, so the rank is 1 both times. Penalty is the minute of the first Accepted (${b1.problems[A].minute}) plus 20 for each earlier wrong try.`))));
}

function practiceSheet(run) {
  const A = run ? run.problem.label : "A", title = run ? run.problem.title : "A + B";
  return h("section", { class: "sheet light", id: "practice", "aria-labelledby": "practice-h" },
    h("div", { class: "split" },
      h("div", { class: "split-text" }, eyebrow("Practice contest"), h("h2", { id: "practice-h" }, state.contest.name), trace(),
        h("p", { class: "lead" }, "Pick the problem, write Python or C++, and submit. A short cooldown separates submissions, and you can keep editing while you wait."),
        h("p", { class: "lead soft" }, "Sign in or create an account to enter. The leaderboard is public.")),
      h("div", { class: "pcard" },
        h("div", { class: "pcard-top" }, h("span", { class: "tag" }, A), h("h3", {}, title)),
        h("dl", { class: "pmeta" },
          h("div", {}, h("dt", {}, "Languages"), h("dd", {}, `${LANG_NAME.python} · ${LANG_NAME.cpp}`)),
          h("div", {}, h("dt", {}, "Scoring"), h("dd", {}, "ICPC-style: solved, then penalty")),
          h("div", {}, h("dt", {}, "Freeze"), h("dd", {}, `Public board freezes ${state.contest.freeze_min} minutes before the end`))),
        h("div", { class: "pcard-cta" }, h("a", { class: "hbtn", href: "#contest" }, "Open contest"), h("a", { class: "hlink quiet", href: "#leaderboard" }, "View the leaderboard")))));
}

function homeFooter() {
  return h("footer", { class: "sheet dark foot-sheet" },
    h("p", { class: "foot-mark", translate: "no" }, "verdict", h("span", { class: "colon" }, ":")),
    h("nav", { class: "foot-links", "aria-label": "Footer" }, h("a", { href: "#contest" }, "Open contest"), h("a", { href: "#leaderboard" }, "Leaderboard"), h("a", { href: "#how" }, "How it works"), h("a", { href: "#run-sheet" }, "Watch it judge")),
    h("p", { class: "fine" }, `${state.contest.name}. Typeset in Geist (SIL Open Font License).`));
}

async function viewHome(main) {
  document.title = "verdict: solve a problem, climb the standings";
  let run = null; try { const r = await fetch("/demo-run.json", { credentials: "same-origin" }); if (r.ok) run = await r.json(); } catch (_) { /* no recording: the scene is simply left out */ }
  const { fig } = await sceneFigure(run);
  const chip = contestChip(), crystalHost = h("div", { class: "crystal", "aria-hidden": "true" });
  main.append(h("div", { class: "home-wrap" },
    h("section", { class: "sheet light hero" }, homeNav(),
      crystalHost,
      h("p", { class: "bigmark", "aria-hidden": "true", translate: "no" }, "verdict", h("span", { class: "colon" }, ":")),
      h("h1", {}, "Solve a problem. ", h("br"), "Climb the standings."),
      h("div", { class: "hero-row" },
        h("p", { class: "hero-sub" }, "Submit Python or C++, watch a sandboxed judge run it against hidden tests, and see the ICPC-style standings move."),
        h("div", { class: "hero-cta" },
          h("span", { class: "chip" + (chip.live ? " live" : ""), "data-testid": "contest-chip" }, h("i", { "aria-hidden": "true" }), chip.text),
          h("a", { class: "hbtn big", href: "#contest" }, "Open contest"), h("a", { class: "hbtn outline big", href: "#leaderboard" }, "Leaderboard")))),
    run ? replaySheet(fig, run) : "", travelSheet(run), trustSheet(), runSheet(run), practiceSheet(run), homeFooter()));
  const crystal = makeCrystal(crystalHost); state.timers.push({ cancel: () => crystal.stop() });
  if (fig.player) state.timers.push({ cancel: () => fig.player.stop() });
}
