"use strict";
// The public homepage. Plain JS, native scrolling, nothing pinned. The page does one thing with motion: it replays ONE real run (web/demo-run.json,
// captured from Verdict's own judge by scripts/capture_hero_run.py) as a short story: code, the extra "+ 1", Wrong answer, the fix, Accepted, the standing.
// Every number on this page comes from that file, the contest record, /api/board, or a saved measurement named in its caption (docs/redesign/CLAIMS.md).
// Server text goes through textContent (h()); innerHTML is not used.

const reducedMotion = () => matchMedia("(prefers-reduced-motion: reduce)").matches;
const mb = (kbytes) => (kbytes / 1024).toFixed(1);

function contestChip() {
  const c = state.contest, now = Date.now() / 1000, span = (s) => { const d = Math.floor(s / 86400), hh = Math.floor((s % 86400) / 3600), m = Math.floor((s % 3600) / 60); return d ? `${d}d ${hh}h` : hh ? `${hh}h ${m}m` : `${Math.max(1, m)}m`; };
  if (now < c.start) return { live: false, text: `Opens in ${span(c.start - now)}` };
  if (now >= c.end) return { live: false, text: "Contest ended" };
  return { live: true, text: `Contest live · ${span(c.end - now)} left` };
}

// ------------------------------------------------------------------------------------------------ header: the one home of "Open contest" and "Leaderboard"
function homeHeader() {
  const links = [["#judge", "Watch it judge"], ["#how", "How judging works"], ["#leaderboard", "Leaderboard"]];
  const menuBtn = h("button", { class: "menu-btn", "aria-expanded": "false", "aria-controls": "home-menu", "aria-label": "Menu" }, h("span", { "aria-hidden": "true", class: "bars" }));
  const panel = h("div", { id: "home-menu", class: "menu", hidden: true }, links.map(([href, t]) => h("a", { href }, t)));
  const nav = h("nav", { class: "hlinks", "aria-label": "Homepage" }, links.map(([href, t]) => h("a", { class: "hlink", href }, t)));
  const bar = h("header", { class: "hnav" }, h("a", { class: "hbrand", href: "#top", "aria-label": "verdict: back to the top", translate: "no" }, "verdict", h("span", { class: "colon" }, ":")),
    nav, h("a", { class: "hbtn hopen", href: "#contest" }, "Open contest"), menuBtn, panel);
  // mobile menu: Escape and link taps close it, Tab stays inside while it is open, focus returns to the button
  const close = (back) => { panel.hidden = true; menuBtn.setAttribute("aria-expanded", "false"); if (back) menuBtn.focus(); };
  menuBtn.addEventListener("click", () => { const open = panel.hidden; panel.hidden = !open; menuBtn.setAttribute("aria-expanded", String(open)); if (open) panel.querySelector("a").focus(); });
  panel.addEventListener("click", (e) => { if (e.target.closest("a")) close(false); });
  bar.addEventListener("keydown", (e) => {
    if (panel.hidden) return;
    if (e.key === "Escape") { e.preventDefault(); close(true); return; }
    if (e.key !== "Tab") return;
    const f = [menuBtn, ...panel.querySelectorAll("a")], i = f.indexOf(document.activeElement);
    if (e.shiftKey && i <= 0) { e.preventDefault(); f[f.length - 1].focus(); } else if (!e.shiftKey && i === f.length - 1) { e.preventDefault(); f[0].focus(); }
  });
  return { bar, nav, panel };
}

// ------------------------------------------------------------------------------------------------ the recorded run, as a story you can follow at normal speed
function replayWindow(run) {
  const [a1, a2] = run.attempts, src1 = a1.source.split("\n")[0], head = "print(a + b", wrongTail = " + 1", close = ")";
  const l1 = h("span", { class: "tx" }), pre = h("span"), chg = h("span", { class: "chg" }), post = h("span"), l2 = h("span", { class: "tx" }, pre, chg, post);
  const code = h("pre", { class: "code", "aria-label": "The submitted code" }, h("span", { class: "ln ctx" }, h("i", {}, "1"), l1), h("span", { class: "ln key" }, h("i", { class: "gut" }, "2"), l2));
  const hint = h("p", { class: "hint" }, "");
  const press = h("span", { class: "sbtn", "aria-hidden": "true" }, "Submit");
  const vN = h("span", { class: "vs-n" }, "Attempt 1"), vBody = h("div", { class: "vs-body", "aria-live": "polite" }), vMeta = h("p", { class: "vs-meta" }), vNote = h("p", { class: "vs-note" });
  const stand = h("p", { class: "stand" }, h("span", { class: "k" }, "Standing"), h("span", { class: "v", "data-testid": "standing" }, "0 solved"));
  const bplay = h("button", { class: "mini", "data-testid": "replay", type: "button" }, "Replay"), bskip = h("button", { class: "mini", "data-testid": "skip", type: "button" }, "Skip to result");
  const win = h("div", { class: "window", id: "judge-window" },
    h("div", { class: "bar" }, h("span", { class: "tag" }, run.problem.label), h("span", {}, run.problem.title), h("span", { class: "rec", "data-testid": "recorded-label" }, `Recorded run · ${run.captured}`), h("span", { class: "grow" }), h("span", { class: "pill on" }, LANG_NAME[a1.lang] || "Python 3"), press),
    code, hint, h("div", { class: "vpanel" }, vN, vBody, vMeta, vNote, stand), h("div", { class: "wctl" }, bplay, bskip));
  const verdict = (a) => [h("span", { class: `att-v verdict ${a.verdict}` }, a.verdict), h("span", { class: "att-t" }, a.verdict === "AC" ? "Accepted" : "Wrong answer")];
  const meta = (a) => `${a.time_ms} ms · ${mb(a.mem_kb)} MB`;
  const full = head + wrongTail + close;
  let gen = 0, timers = [];
  const clear = () => { gen++; timers.forEach(clearTimeout); timers = []; };
  const at = (ms, fn) => { const g = gen; timers.push(setTimeout(() => { if (g === gen) fn(); }, ms)); };
  const setCode = (n1, n2) => { l1.textContent = src1.slice(0, n1); const t = full.slice(0, n2); pre.textContent = t.slice(0, head.length); chg.textContent = t.slice(head.length, head.length + wrongTail.length); post.textContent = t.slice(head.length + wrongTail.length); };
  const reset = () => { setCode(0, 0); chg.className = "chg"; win.className = "window"; hint.textContent = ""; hint.classList.remove("on"); vN.textContent = "Attempt 1"; vBody.replaceChildren(h("span", { class: "vs-j" }, "Not submitted yet")); vMeta.textContent = ""; vNote.textContent = ""; stand.querySelector(".v").textContent = "0 solved"; stand.classList.remove("bump"); press.classList.remove("press"); };
  const judging = (n) => { vN.textContent = `Attempt ${n}`; vBody.replaceChildren(h("span", { class: "vs-j judging" }, "Judging…")); vMeta.textContent = ""; vNote.textContent = "Running against hidden tests."; };
  const showWA = () => { win.classList.add("wa"); vBody.replaceChildren(...verdict(a1)); vMeta.textContent = meta(a1); vNote.textContent = "The tests stay hidden: you see the verdict, not the cases."; };
  const showAC = () => { win.classList.remove("wa"); win.classList.add("ac"); vBody.replaceChildren(...verdict(a2)); vMeta.textContent = meta(a2); vNote.textContent = ""; };
  const finalState = () => { setCode(src1.length, full.length - wrongTail.length); chg.textContent = ""; chg.className = "chg gone"; pre.textContent = head; post.textContent = close; hint.textContent = ""; vN.textContent = "Attempt 2"; showAC(); stand.querySelector(".v").textContent = `${run.board_after.solved} solved · penalty ${run.board_after.penalty}`; bplay.hidden = false; bskip.hidden = true; };
  // The beats (ms). Reading time is deliberate: the code is typed in about 2 s and held until 3.8 s before anything is pointed at.
  function play() {
    clear(); reset(); bplay.hidden = true; bskip.hidden = false;
    for (let i = 0; i <= src1.length; i++) at(300 + i * 22, () => setCode(i, 0));
    for (let i = 0; i <= full.length; i++) at(1000 + i * 55, () => setCode(src1.length, i));
    at(3800, () => { chg.classList.add("marked"); hint.textContent = "Line 2 adds 1 to the sum. The sample (1 2 → 3) would catch it."; hint.classList.add("on"); });
    at(6000, () => press.classList.add("press")); at(6250, () => { press.classList.remove("press"); judging(1); });
    at(7600, showWA);
    at(10600, () => { chg.classList.add("struck"); hint.textContent = "Remove the extra + 1."; });
    at(11800, () => { chg.classList.remove("struck", "marked"); chg.classList.add("gone"); win.classList.remove("wa"); });
    at(13000, () => press.classList.add("press")); at(13250, () => { press.classList.remove("press"); hint.textContent = ""; hint.classList.remove("on"); judging(2); });
    at(14600, showAC);
    at(15900, () => { stand.querySelector(".v").textContent = `${run.board_after.solved} solved · penalty ${run.board_after.penalty}`; stand.classList.add("bump"); });
    at(17000, () => { bplay.hidden = false; bskip.hidden = true; });
  }
  bplay.addEventListener("click", () => { if (reducedMotion()) return; play(); });
  bskip.addEventListener("click", () => { clear(); finalState(); });
  // reduced motion: the same story as a static sequence (diff + both verdicts as text), nothing animates
  function staticStory() {
    win.classList.add("static");
    const diff = h("pre", { class: "diff", "aria-label": "The correction" }, h("span", { class: "dl ctx" }, "  ", src1), "\n", h("span", { class: "dl del" }, "- print(a + b + 1)"), "\n", h("span", { class: "dl add" }, "+ print(a + b)"));
    const row = (n, a, note) => h("li", {}, h("span", { class: "vs-n" }, `Attempt ${n}`), h("span", { class: `att-v verdict ${a.verdict}` }, a.verdict), h("span", { class: "att-t" }, a.verdict === "AC" ? "Accepted" : "Wrong answer"), h("span", { class: "vs-meta" }, meta(a)), h("span", { class: "vs-note" }, note));
    win.replaceChildren(win.querySelector(".bar"), h("p", { class: "hint on" }, "The extra + 1 on line 2 is the bug. The tests stay hidden: you see the verdict, not the cases."), diff,
      h("ol", { class: "static-verdicts" }, row(1, a1, ""), row(2, a2, `${run.board_after.solved} solved · penalty ${run.board_after.penalty}`)));
  }
  return { win, play, stop: clear, staticStory, finalState, reset };
}

// ------------------------------------------------------------------------------------------------ sections
function heroSection(chip, run, rep) {
  const hero = h("section", { class: "scene hero", id: "top", "aria-label": "Verdict" },
    h("picture", { class: "hero-art" }, h("source", { media: "(max-width: 767px)", srcset: "/img/hero-mobile.svg" }), h("img", { src: "/img/hero-desktop.svg", alt: "", width: "1600", height: "900", fetchpriority: "high", decoding: "async" })),      // TODO(ananya): replace with the original photo (docs/redesign/SHOT-LIST.md)
    h("div", { class: "hero-in" },
      h("div", { class: "hero-text" },
        h("h1", {}, "Solve a problem.", h("br"), "Climb the standings."),
        h("p", { class: "hero-sub" }, "Submit Python or C++. A sandboxed judge runs it against hidden tests, and the ICPC-style standings move."),
        h("p", { class: "status" }, h("span", { class: "chip" + (chip.live ? " live" : ""), "data-testid": "contest-chip" }, h("i", { "aria-hidden": "true" }), chip.text))),
      run ? h("div", { class: "hero-demo", id: "judge" }, rep.win) : ""));
  return hero;
}

function howSection() {
  const step = (n, t, d, ev) => h("li", {}, h("span", { class: "n mono", "aria-hidden": "true" }, String(n)), h("h3", {}, t), h("p", {}, d), h("code", { class: "ev" }, ev));
  const fact = (big, label, note, src) => h("li", {}, h("b", { class: "mono" }, big), h("span", { class: "fl" }, label), h("span", { class: "fn" }, note), h("span", { class: "src" }, src));
  return h("section", { class: "scene how", id: "how", "aria-labelledby": "how-h" },
    h("div", { class: "wrap" }, h("h2", { id: "how-h" }, "How judging works"),
      h("ol", { class: "route" },
        step(1, "Submit", "The API checks the size and the cooldown, stores your code with its timestamp, and queues it. Your code stays in the editor.", "POST /api/submissions → 202"),
        step(2, "Queued", "The attempt waits with the status PENDING. If the queue delivers the same message twice, it is judged once and scored once.", "status: PENDING"),
        step(3, "Judging", "A sandbox with no network runs your program against hidden tests, with CPU and memory limits, and compares the output.", "status: RUNNING"),
        step(4, "Verdict", "The verdict and the score are written together. The first Accepted counts; each earlier wrong try adds 20 penalty minutes.", "status: DONE · AC")),
      h("h3", { class: "sub" }, "Checked, locally"),
      h("ul", { class: "facts" },
        fact("13", "duplicate messages", "232 submissions, 232 judge calls: each judged exactly once.", "Local rehearsal, 60 simulated contestants (docs/REHEARSAL.md)"),
        fact("26.9 s → 0.44 s", "90th percentile to verdict", "59 ordinary contestants while one user floods the queue: without, then with the per-user limiter.", "Local load test, 4 workers, Docker judge (docs/measurements/burst_local.json)"),
        fact("0.13 s", "median, judge side", "60 submissions at once, real sandbox. Not yet measured on AWS.", "Local load test (docs/measurements/burst_local.json)"))));
}

const SHOTS = [["Write", "Pick a language and write the solution. Your draft survives a reload.", "shot-1.png"], ["Verdict", "Time, memory and a timeline built from the stored record.", "shot-2.png"], ["Keep editing", "A short cooldown separates submissions; you can edit while you wait.", "shot-3.png"], ["Accepted", "The first Accepted counts.", "shot-4.png"], ["Standings", "The public ICPC-style board and how fresh it is.", "shot-5.png"]];
function lifeSection() {
  return h("section", { class: "scene life", id: "life", "aria-labelledby": "life-h" },
    h("div", { class: "wrap" }, h("h2", { id: "life-h" }, "A submission, start to finish"), h("p", { class: "lead" }, "Screenshots of this app from one real run.")),
    h("div", { class: "strip", tabindex: "0", role: "region", "aria-label": "Screenshots, scroll sideways" }, SHOTS.map(([t, d, f], i) => h("figure", { class: "card" }, h("img", { src: `/img/${f}`, alt: `Verdict: ${t}`, loading: "lazy", width: "1280", height: "720" }), h("figcaption", {}, h("b", {}, `${i + 1}. ${t}`), h("span", {}, d))))));
}

function scoringSection(stand) {
  const c = state.contest;
  const col = (big, t, d) => h("div", { class: "col" }, h("b", { class: "mono" }, big), h("h3", {}, t), h("p", {}, d));
  return h("section", { class: "scene scoring", id: "scoring", "aria-labelledby": "sc-h" },
    h("div", { class: "wrap" }, h("h2", { id: "sc-h" }, "How scoring works"),
      h("div", { class: "cols" }, col("1st", "Solved first", "More problems solved ranks higher."), col("+20", "Penalty minutes", "Minute of your first Accepted plus 20 for each earlier wrong try. Lower is better."), col(`${c.freeze_min} min`, "Freeze", `The public board freezes ${c.freeze_min} minutes before the end.`)),
      h("div", { class: "standings", id: "standings" }, h("div", { class: "between" }, h("h3", {}, Date.now() / 1000 >= c.end ? "Final standings" : "Standings now"), stand.when), stand.box)));
}

function homeFooter() {
  return h("footer", { class: "foot" }, h("div", { class: "wrap row between" }, h("p", { class: "fine" }, `${state.contest.name}. Fonts: see docs/redesign/CREDITS.md. Interim artwork is original; a photo replaces it later.`), h("a", { class: "link", href: "#top" }, "Back to top ↑")));
}

async function viewHome(main) {
  document.title = "verdict: solve a problem, climb the standings";
  let run = null; try { const r = await fetch("/demo-run.json", { credentials: "same-origin" }); if (r.ok) run = await r.json(); } catch (_) { /* no recording: the demo is simply left out */ }
  const chip = contestChip(), rep = run ? replayWindow(run) : null, hdr = homeHeader();
  const stand = { box: h("div", { class: "rows", "aria-live": "polite" }, h("p", { class: "muted" }, "Loading…")), when: h("span", { class: "chip live", "data-testid": "home-board-fresh" }, h("i", { "aria-hidden": "true" }), "Loading…") };
  const home = h("div", { class: "home" }, hdr.bar, heroSection(chip, run, rep), howSection(), lifeSection(), scoringSection(stand), homeFooter());
  main.append(home);

  // the replay starts when the demo is on screen; reduced motion shows the static story instead
  if (rep) {
    if (reducedMotion()) rep.staticStory();
    else { rep.reset(); const io = new IntersectionObserver((es) => { if (es.some((e) => e.isIntersecting)) { io.disconnect(); setTimeout(rep.play, 300); } }, { threshold: 0.5 }); io.observe(rep.win); state.timers.push({ cancel: () => io.disconnect() }); }
  }
  // which section is showing: the matching header link gets aria-current
  const links = [...hdr.nav.querySelectorAll("a")], secs = ["judge", "how", "life", "scoring"].map((id) => document.getElementById(id)).filter(Boolean);
  const mark = () => { let cur = ""; for (const s of secs) if (s.getBoundingClientRect().top < innerHeight * 0.4) cur = s.id; const map = { judge: "#judge", how: "#how", life: "#how", scoring: "#how" }; links.forEach((a) => a.toggleAttribute("aria-current", !!cur && a.getAttribute("href") === map[cur])); };
  addEventListener("scroll", mark, { passive: true }); mark();
  home.querySelectorAll('a[href^="#"]').forEach((a) => a.addEventListener("click", (e) => {      // an eased jump for the in-page anchors; routes (#contest, #leaderboard) go through the router
    const id = a.getAttribute("href").slice(1), t = id && IN_PAGE.includes("#" + id) && document.getElementById(id); if (!t) return;
    e.preventDefault(); t.scrollIntoView({ behavior: reducedMotion() ? "auto" : "smooth", block: "start" }); history.replaceState(null, "", "#" + id);
  }));

  let lastOk = 0, failing = false;
  const paintWhen = () => { if (!lastOk) return; const n = Math.round((Date.now() - lastOk) / 1000); stand.when.replaceChildren(h("i", { "aria-hidden": "true" }), failing ? `Reconnecting… board from ${n} s ago` : `Updated ${n < 2 ? "just now" : n + " s ago"}`); stand.when.className = "chip " + (failing ? "warn" : "live"); };
  const loadBoard = async () => {
    const r = await api("GET", "/api/board"); if (!r.ok) { failing = true; if (!lastOk) stand.when.textContent = "Standings unavailable"; paintWhen(); return; }
    failing = false; lastOk = Date.now(); const rows = (r.data.rows || []).slice(0, 5), sig = JSON.stringify(rows);
    if (sig !== stand.box.dataset.sig) { stand.box.dataset.sig = sig; stand.box.replaceChildren(rows.length ? h("ol", { class: "toprows" }, rows.map((x) => h("li", { class: "toprow" }, h("span", { class: "rk mono" }, String(x.rank)), h("span", { class: "nm" }, x.name || x.user), h("span", { class: "mono" }, `${x.solved} solved`), h("span", { class: "mono" }, `${x.penalty} min`)))) : h("p", { class: "muted empty" }, "No submissions yet.")); }
    paintWhen();
  };
  await loadBoard(); every(3000, loadBoard); every(1000, paintWhen);
  state.timers.push({ cancel: () => { removeEventListener("scroll", mark); if (rep) rep.stop(); } });
}
