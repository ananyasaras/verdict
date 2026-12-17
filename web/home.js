"use strict";
// The public homepage: a short film you scroll through. Plain JS, plain CSS, no library, native scrolling (nothing here moves the page for you).
// Pinned scenes are `position: sticky` stages inside tall wrappers; one scroll loop turns "how far through this scene" (0..1) into the scene's state.
// Below 768 px, or with prefers-reduced-motion, nothing is pinned or scrubbed: every scene shows its finished state and the page reads top to bottom.
// Every number on this page comes from a file or the API (demo-run.json, the contest record, /api/board) or from a saved measurement named in its caption.
// Server text goes through textContent (the h() helper), never innerHTML. innerHTML is used only for the fixed SVG drawings below.

const reducedMotion = () => matchMedia("(prefers-reduced-motion: reduce)").matches;
const clamp01 = (x) => Math.max(0, Math.min(1, x));
const seg = (p, a, b) => clamp01((p - a) / (b - a));                              // progress of p inside the window [a, b]
const mb = (kbytes) => (kbytes / 1024).toFixed(1);
const svg = (markup, cls) => { const t = document.createElement("template"); t.innerHTML = `<svg xmlns="http://www.w3.org/2000/svg" class="${cls || ""}" aria-hidden="true" focusable="false">${markup}</svg>`; return t.content.firstChild; };

// The contest chip is computed from the contest's real start and end times.
function contestChip() {
  const c = state.contest, now = Date.now() / 1000, span = (s) => { const d = Math.floor(s / 86400), hh = Math.floor((s % 86400) / 3600), m = Math.floor((s % 3600) / 60); return d ? `${d}d ${hh}h` : hh ? `${hh}h ${m}m` : `${Math.max(1, m)}m`; };
  if (now < c.start) return { live: false, text: `Opens in ${span(c.start - now)}` };
  if (now >= c.end) return { live: false, text: "Contest ended" };
  return { live: true, text: `Contest live · ${span(c.end - now)} left` };
}

const wordmark = (cls) => h("span", { class: cls, translate: "no" }, "verdict", h("span", { class: "colon" }, ":"));
const cap = (pos, text) => h("p", { class: `cap ${pos}` }, text);

const NAV_LINKS = [["#judge", "Watch it judge"], ["#life", "How it works"], ["#leaderboard", "Leaderboard"]];
function homeNav() {
  const panel = h("nav", { class: "menu", id: "home-menu", "aria-label": "Homepage menu", hidden: true }, NAV_LINKS.map(([href, t]) => h("a", { href }, t)));
  const btn = h("button", { type: "button", class: "menu-btn", "aria-expanded": "false", "aria-controls": "home-menu", "aria-label": "Menu" }, h("span", { class: "bars", "aria-hidden": "true" }));
  const set = (open, back) => { btn.setAttribute("aria-expanded", String(open)); panel.hidden = !open; if (!open && back) btn.focus(); };
  btn.addEventListener("click", () => set(btn.getAttribute("aria-expanded") !== "true", false));
  panel.addEventListener("click", (e) => { if (e.target.closest("a")) set(false, false); });                 // tapping a link closes the menu
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && btn.getAttribute("aria-expanded") === "true" && btn.isConnected) { set(false, true); } });
  return h("header", { class: "hnav" },
    h("a", { class: "hbrand", href: "#top", "aria-label": "verdict: back to the top" }, wordmark("wm")),
    h("nav", { "aria-label": "Homepage" }, NAV_LINKS.map(([href, t]) => h("a", { class: "hlink", href }, t))),
    h("div", { class: "hactions" }, h("a", { class: "hbtn", href: "#contest" }, "Open contest"), btn), panel);
}

// the recording is requested as soon as this file runs, so it travels alongside the contest and session reads
const RUN_PROMISE = fetch("/demo-run.json", { credentials: "same-origin" }).then((r) => (r.ok ? r.json() : null)).catch(() => null);      // no recording: the scene is simply left out

// ------------------------------------------------------------------------------------------------ scene 0: the intro (about 1.2 s, once per session, never blocks)
function intro() {
  let seen = false; try { seen = sessionStorage.getItem("verdict-intro") === "1"; sessionStorage.setItem("verdict-intro", "1"); } catch (_) { /* storage blocked: show it once per load */ }
  if (seen || reducedMotion()) return null;
  const el = h("div", { class: "intro", "aria-hidden": "true" });
  const s = svg('<g class="guides"><line x1="40" y1="150" x2="760" y2="150"/><line x1="40" y1="60" x2="760" y2="60"/><circle cx="118" cy="105" r="46"/><circle cx="398" cy="105" r="46"/><circle cx="660" cy="105" r="9"/></g>' +
    '<text class="draw" x="40" y="150">verdict<tspan class="colon">:</tspan></text><g class="anchors"><circle cx="40" cy="150" r="4"/><circle cx="760" cy="150" r="4"/><circle cx="398" cy="60" r="4"/></g>', "intro-svg");
  s.setAttribute("viewBox", "0 0 800 200"); el.append(s);
  addEventListener("pointerdown", () => el.remove(), { once: true }); addEventListener("keydown", () => el.remove(), { once: true });
  setTimeout(() => el.remove(), 1500);
  return el;
}

// ------------------------------------------------------------------------------------------------ scene 3: watch it judge (the recorded run, scrubbed by scroll)
function judgeScene(run, crystal, flash) {
  const [a1, a2] = run.attempts, src1 = a1.source.split("\n");
  const head = "print(a + b", wrongTail = " + 1", close = ")", full = head + wrongTail + close;
  const l1 = h("span", { class: "tx" }), pre = h("span", {}), chg = h("span", { class: "chg" }), post = h("span", {}), l2 = h("span", { class: "tx" }, pre, chg, post);
  const code = h("pre", { class: "code", "aria-label": "The submitted code" }, h("span", { class: "ln ctx" }, h("i", {}, "1"), l1), h("span", { class: "ln key" }, h("i", {}, "2"), l2));
  const press = h("span", { class: "sbtn" }, "Submit");
  const picker = h("div", { class: "pills", role: "group", "aria-label": "Language of the recorded run" },
    h("span", { class: "pill on", "aria-current": "true" }, LANG_NAME[a1.lang] || "Python 3"), h("span", { class: "pill off", title: "This recording is Python" }, LANG_NAME.cpp));
  const vN = h("span", { class: "vs-n" }, "Attempt 1"), vBody = h("div", { class: "vs-body", "aria-live": "polite" }), vNote = h("p", { class: "vs-note" }), vMeta = h("p", { class: "vs-meta" });
  const win = h("div", { class: "window" }, h("div", { class: "bar" }, h("span", { class: "tag" }, run.problem.label), h("span", {}, run.problem.title), h("span", { class: "grow" }), picker, press), code, h("div", { class: "vpanel" }, vN, vBody, vMeta, vNote));
  let last = "", chromaDone = false, glowDone = false;
  const verdict = (a) => [h("span", { class: `att-v verdict ${a.verdict}` }, a.verdict), h("span", { class: "att-t" }, a.verdict === "AC" ? "Accepted" : "Wrong answer")];
  const meta = (a) => `${a.time_ms} ms · ${mb(a.mem_kb)} MB`;
  function render(p) {
    const t1 = seg(p, 0.02, 0.12), t2 = seg(p, 0.12, 0.3), fix = seg(p, 0.6, 0.72);
    l1.textContent = src1[0].slice(0, Math.round(src1[0].length * t1));
    const typed = full.slice(0, Math.round(full.length * t2));      // the second line is typed with the mistake in it
    pre.textContent = typed.slice(0, head.length); chg.textContent = typed.slice(head.length, head.length + wrongTail.length); post.textContent = typed.slice(head.length + wrongTail.length);
    chg.classList.toggle("marked", p >= 0.46 && fix === 0); chg.classList.toggle("gone", fix > 0.5);
    press.classList.toggle("press", (p > 0.31 && p < 0.35) || (p > 0.745 && p < 0.785));
    const st = p < 0.31 ? "idle" : p < 0.46 ? "judging1" : p < 0.74 ? "wa" : p < 0.82 ? "judging2" : "ac";
    if (st === last) return; last = st;
    vN.textContent = st === "judging2" || st === "ac" ? "Attempt 2" : "Attempt 1"; vNote.textContent = ""; vMeta.textContent = "";
    win.classList.toggle("wa", st === "wa"); win.classList.toggle("ac", st === "ac");
    if (st === "idle") { vBody.replaceChildren(h("span", { class: "vs-j" }, "Not submitted yet")); crystal.setState("build"); }
    else if (st.startsWith("judging")) { vBody.replaceChildren(h("span", { class: "vs-j judging" }, "Judging…")); vNote.textContent = "Running against hidden tests."; crystal.setState("judging"); }
    else if (st === "wa") {
      vBody.replaceChildren(...verdict(a1)); vMeta.textContent = meta(a1); vNote.textContent = "The tests stay private. You see the verdict, not the cases.";
      crystal.setState("wrong"); if (!chromaDone && !reducedMotion()) { chromaDone = true; win.classList.add("glitch"); setTimeout(() => win.classList.remove("glitch"), 320); }
    } else {
      vBody.replaceChildren(...verdict(a2)); vMeta.textContent = meta(a2);
      vNote.replaceChildren(`${run.board_after.solved} solved · penalty `, h("b", {}, String(run.board_after.penalty)), " (minute 0, plus 20 for the earlier wrong try)");
      crystal.setState("accepted"); if (!glowDone) { glowDone = true; flash(); }
    }
  }
  render(0);
  return { win, render };
}

// ------------------------------------------------------------------------------------------------ photos (Unsplash License; credited next to each one and in the footer)
const PHOTOS = {
  hero: { who: "Sirisvisual", url: "https://unsplash.com/photos/JVqJU4PyRoA", w: 2400, h: 1600 },
  clouds: { who: "Aydin Hassan", url: "https://unsplash.com/photos/1eW9dq_3yBk", w: 1600, h: 900 },
  summit: { who: "Simon Infanger", url: "https://unsplash.com/photos/C8JCb3rYZiQ", w: 2000, h: 811 },
  peak: { who: "Pascal Debrunner", url: "https://unsplash.com/photos/xsbLx28ewOw", w: 1400, h: 933 },
};
function photo(k) {              // a full-bleed <picture> (WebP with a JPG fallback); the hero one is the largest paint, so it loads first
  const P = PHOTOS[k], eager = k === "hero", mob = eager ? [h("source", { media: "(max-width: 700px)", srcset: "/img/hero-m.webp", type: "image/webp" }), h("source", { media: "(max-width: 700px)", srcset: "/img/hero-m.jpg" })] : [];
  const img = h("img", { src: `/img/${k}.jpg`, alt: "", width: String(P.w), height: String(P.h), decoding: "async" });
  if (eager) img.setAttribute("fetchpriority", "high"); else img.setAttribute("loading", "lazy");
  return h("picture", { class: eager ? "hero-photo" : `bgp ${k}`, "aria-hidden": "true" }, ...mob, h("source", { srcset: `/img/${k}.webp`, type: "image/webp" }), img);
}

// ------------------------------------------------------------------------------------------------ variable-weight headline
// The letters of `el` get heavier the closer the cursor is (a port of the "variable font cursor proximity" component to plain JS: no React, no build step).
// from/to are the font weights far from / right under the cursor; the effect reaches `radiusEm` font-sizes. Mouse-like pointers only, and not under reduced motion:
// elsewhere the headline is just text. Letters are aria-hidden copies; the heading keeps its real text as its accessible name.
function proximityText(el, { from = 400, to = 800, radiusEm = 2.4 } = {}) {
  const fine = matchMedia("(hover: hover) and (pointer: fine)").matches, calm = matchMedia("(prefers-reduced-motion: reduce)").matches;
  if (!fine || calm) return el;
  el.setAttribute("aria-label", [...el.querySelectorAll(".hl")].map((l) => l.textContent).join(" "));
  const letters = [];
  for (const line of el.querySelectorAll(".hl > span")) {
    const words = line.textContent.split(" ");
    line.textContent = "";
    words.forEach((w, i) => {
      const word = h("span", { class: "pw", "aria-hidden": "true" });
      for (const ch of w) { const l = h("span", { class: "pl" }, ch); word.append(l); letters.push({ el: l, w: from, to: from }); }
      line.append(word);
      if (i < words.length - 1) line.append(" ");
    });
  }
  let x = -1e4, y = -1e4, raf = 0;
  const frame = () => {
    raf = 0;
    if (!el.isConnected) { removeEventListener("pointermove", move); return; }
    const r = parseFloat(getComputedStyle(el).fontSize) * radiusEm;
    let moving = false;
    for (const L of letters) {
      const b = L.el.getBoundingClientRect(), d = Math.hypot(x - (b.left + b.width / 2), y - (b.top + b.height / 2));
      L.to = from + (to - from) * Math.pow(Math.max(0, 1 - d / r), 1.4);
      const next = L.w + (L.to - L.w) * 0.28;
      L.w = Math.abs(L.to - next) < 0.5 ? L.to : next;
      if (L.w !== L.to) moving = true;
      L.el.style.fontVariationSettings = `"wght" ${L.w.toFixed(0)}`;
    }
    if (moving) raf = requestAnimationFrame(frame);
  };
  const move = (e) => { x = e.clientX; y = e.clientY; if (!raf) raf = requestAnimationFrame(frame); };
  addEventListener("pointermove", move, { passive: true });
  document.addEventListener("pointerleave", () => { x = y = -1e4; if (!raf) raf = requestAnimationFrame(frame); });
  return el;
}

// ------------------------------------------------------------------------------------------------ the scenes
function heroScene(chip, crystalHost) {
  return h("section", { class: "scene hero", id: "top", "aria-label": "Verdict" },
    photo("hero"), h("div", { class: "hero-light", "aria-hidden": "true" }),
    h("div", { class: "stage" },
      homeNav(), crystalHost,
      h("p", { class: "hero-chip" }, h("span", { class: "chip" + (chip.live ? " live" : ""), "data-testid": "contest-chip" }, h("i", { "aria-hidden": "true" }), chip.text)),
      proximityText(h("h1", { class: "prox" }, h("span", { class: "hl" }, h("span", {}, "Solve a problem.")), h("span", { class: "hl" }, h("span", {}, "Climb the standings.")))),
      h("p", { class: "hero-sub" }, "Submit Python or C++, watch a sandboxed judge run it against hidden tests, and see the ICPC-style standings move."),
      h("div", { class: "hero-cta" }, h("a", { class: "hbtn", href: "#judge" }, "Watch it judge ", h("span", { "aria-hidden": "true" }, "↓"))),
      h("p", { class: "bigmark", "aria-hidden": "true", translate: "no" }, "verdict", h("span", { class: "colon" }, ":"))));
}

function judgeSection(run, scn, crystalHost) {
  return h("section", { class: "scene pin len-260", id: "judge", "data-glow": "c", "aria-labelledby": "judge-h" },
    h("div", { class: "stage" }, crystalHost,
      h("div", { class: "judge-copy" }, h("h2", { id: "judge-h", class: "mid" }, "judged."),
        h("p", { class: "line" }, `A real run through Verdict's own judge (${run.where}, ${run.captured}). The first attempt printed a + b + 1 and got Wrong answer. Removing the + 1 got Accepted.`),
        h("p", { class: "tiny" }, h("b", { class: "recbadge" }, `Recorded run · ${run.captured}`), " A replay of a stored recording, not live judging.", h("span", { class: "live-only" }, " Scroll to play it."))),
      scn.win));
}

const SHOTS = [
  ["Write", "Pick a language and write the solution. Your draft survives a reload.", "shot-1.png"],
  ["Verdict", "The verdict arrives with time and memory, and a timeline built from the stored record.", "shot-2.png"],
  ["Keep editing", "A short cooldown separates submissions. You can edit while you wait.", "shot-3.png"],
  ["Accepted", "The first Accepted counts. Each earlier wrong try adds 20 penalty minutes.", "shot-4.png"],
  ["Standings", "The public ICPC-style board, with how long ago it was updated.", "shot-5.png"],
];
function lifeScene() {
  const cards = SHOTS.map(([t, d, f], i) => h("article", { class: "card", "data-i": String(i) },
    h("img", { src: `/img/${f}`, alt: `Screenshot of Verdict: ${t}`, loading: "lazy", width: "1280", height: "720" }),
    h("div", { class: "card-t" }, h("span", { class: "mono" }, String(i + 1).padStart(2, "0")), h("h3", {}, t)), h("p", {}, d)));
  const box = h("div", { class: "selbox", "aria-hidden": "true" }, ...["tl", "tr", "bl", "br"].map((c) => h("i", { class: `h ${c}` })));
  const track = h("div", { class: "track" }, cards, box);
  return h("section", { class: "scene pin len-300", id: "life", "data-glow": "a", "aria-labelledby": "life-h" },
    h("div", { class: "stage" }, photo("clouds"), h("h2", { id: "life-h", class: "mid" }, "Life of a submission."),
      h("p", { class: "lead-sm" }, "Screenshots of this app, from a real run."), h("div", { class: "gallery" }, track)));
}

function claimsScene() {
  const fig = (title, big, unit, note, src, art) => h("article", { class: "bp" }, art, h("h3", {}, title), h("p", { class: "bignum" }, h("b", { class: "mono" }, big), h("span", {}, unit)), h("p", {}, note), h("p", { class: "src" }, src));
  const circle = svg('<g class="bl"><circle cx="100" cy="70" r="50"/><circle cx="100" cy="70" r="30"/><line x1="10" y1="70" x2="190" y2="70"/><line x1="100" y1="5" x2="100" y2="135"/><line x1="52" y1="22" x2="148" y2="118"/></g><g class="an"><circle cx="150" cy="70" r="3.5"/><circle cx="100" cy="20" r="3.5"/><circle cx="64" cy="105" r="3.5"/></g>', "art");
  const bars = svg('<g class="bl"><line x1="10" y1="125" x2="190" y2="125"/><rect x="30" y="10" width="46" height="115"/><rect x="120" y="118" width="46" height="7"/></g><g class="an"><circle cx="53" cy="10" r="3.5"/><circle cx="143" cy="118" r="3.5"/></g>', "art");
  const clock = svg('<g class="bl"><circle cx="100" cy="70" r="52"/><line x1="100" y1="70" x2="100" y2="28"/><line x1="100" y1="70" x2="128" y2="82"/><line x1="10" y1="70" x2="40" y2="70"/><line x1="160" y1="70" x2="190" y2="70"/></g><g class="an"><circle cx="100" cy="70" r="3.5"/><circle cx="100" cy="28" r="3.5"/></g>', "art");
  [circle, bars, clock].forEach((s) => s.setAttribute("viewBox", "0 0 200 140"));
  return h("section", { class: "scene claims", id: "claims", "data-glow": "a", "aria-labelledby": "claims-h" },
    h("div", { class: "stage flow" }, h("h2", { id: "claims-h", class: "mid" }, "Numbers we measured."), h("p", { class: "lead-sm" }, "From local load tests and a rehearsal with 60 simulated contestants. Not yet measured on AWS."),
      h("div", { class: "bps" },
        fig("Delivered twice. Scored once.", "13", "duplicate messages", "In the rehearsal the judge ran exactly once per submission: 232 submissions, 232 judge calls.", "Source: local rehearsal, 60 simulated contestants (docs/REHEARSAL.md)", circle),
        fig("One flooder cannot starve the rest.", "26.9 s → 0.44 s", "90th percentile, time to verdict", "59 ordinary contestants while one user floods the queue: first without the per-user limiter, then with it.", "Source: local load test, 4 workers, Docker judge (docs/measurements/burst_local.json)", bars),
        fig("From queue to verdict.", "0.13 s", "median, judge side", "60 submissions at once, real sandbox. Your browser shows the result on its next poll (every 2 s). Not yet measured on AWS: that is reported after the first deployed contest.", "Source: local load test, 4 workers, Docker judge (docs/measurements/burst_local.json)", clock))));
}

function standingsScene() {
  const c = state.contest, ended = Date.now() / 1000 >= c.end;
  const box = h("div", { class: "rows", "aria-live": "polite" }, h("p", { class: "muted" }, "Loading the standings…")), fresh = freshness({ testid: "home-board-fresh", interval: 3000, refresh: () => stand.refresh && stand.refresh() });
  const rule = (big, t, d) => h("li", {}, h("b", { class: "mono" }, big), h("div", {}, h("h3", {}, t), h("p", {}, d)));
  const stand = { box, fresh, refresh: null, el: null }; stand.el = h("section", { class: "scene stand", id: "standings", "data-glow": "a", "aria-labelledby": "stand-h" },
    h("div", { class: "stage flow" }, photo("summit"),
      h("div", { class: "split" },
        h("div", { class: "rules" }, h("h2", { id: "stand-h", class: "mid" }, ended ? "How it ended." : "Where it stands."),
          h("p", { class: "lead-sm" }, "ICPC rules: the most problems solved ranks first, and a lower penalty breaks ties."),
          h("ul", { class: "rule-list" },
            rule("1st", "Solved first", "More problems solved ranks higher."),
            rule("+20", "Penalty minutes", "The minute of your first Accepted, plus 20 for each earlier wrong try."),
            rule(`${c.freeze_min} min`, "Freeze", `The public board freezes ${c.freeze_min} minutes before the end.`))),
        h("div", { class: "board glass" }, h("div", { class: "between" }, h("h3", {}, "Standings"), fresh.el), box))));
  return stand;
}

function footScene() {
  return h("footer", { class: "scene foot", id: "end" },
    h("div", { class: "foot-in" }, wordmark("foot-wm"), h("p", { class: "fine" }, `${state.contest.name}. Fonts: Bricolage Grotesque, Schibsted Grotesk and IBM Plex Mono (SIL OFL).`), h("a", { class: "link", href: "#top" }, "Back to top ↑")));
}

// ------------------------------------------------------------------------------------------------ the engine
function engine(film, scenes) {
  const mq = matchMedia("(max-width: 767px), (prefers-reduced-motion: reduce)");
  const rail = film.querySelector(".rail"), dots = [...rail.querySelectorAll("a")], prog = rail.querySelector(".bar-fill");
  let ticking = false, lastY = scrollY, active = null;
  const pinned = [...film.querySelectorAll(".scene.pin")], all = [...film.querySelectorAll(".scene")];
  function tick() {
    ticking = false;
    const vh = innerHeight, y = scrollY, doc = document.documentElement.scrollHeight - vh, st = film.classList.contains("static");
    prog.style.setProperty("--p", String(doc > 0 ? y / doc : 0));
    lastY = y;
    let cur = null;
    for (const s of all) { const r = s.getBoundingClientRect(); if (r.top < vh * 0.5 && r.bottom > vh * 0.5) cur = s; }
    if (cur !== active) { active = cur; dots.forEach((d) => d.toggleAttribute("aria-current", !!cur && d.getAttribute("href") === "#" + cur.id)); film.dataset.glow = (cur && cur.dataset.glow) || "a"; }
    for (const s of pinned) {
      const fn = scenes[s.id]; if (!fn) continue;
      if (st) { fn(1, true); continue; }
      const r = s.getBoundingClientRect(), span = r.height - vh; if (r.bottom < -vh || r.top > vh * 2) continue;
      fn(clamp01(span > 0 ? -r.top / span : 0), false);
    }
    const f = film.querySelector(".foot"); if (f) { const r = f.getBoundingClientRect(); f.style.setProperty("--fill", String(st ? 1 : clamp01(1 - (r.top - vh * 0.1) / (vh * 0.9)))); }
  }
  const req = () => { if (!ticking) { ticking = true; requestAnimationFrame(tick); } };
  const setMode = () => { film.classList.toggle("static", mq.matches); req(); };
  addEventListener("scroll", req, { passive: true }); addEventListener("resize", req); mq.addEventListener("change", setMode);
  const io = new IntersectionObserver((es) => es.forEach((e) => e.isIntersecting && e.target.classList.add("in")), { threshold: 0.12 });
  film.querySelectorAll(".scene:not(.hero) :is(.line,.bps,.rows,.mid,.src,.tiny,.rule-list,.board,.lead-sm)").forEach((el) => io.observe(el));
  film.querySelectorAll('a[href^="#"]').forEach((a) => a.addEventListener("click", (e) => {      // an eased jump to a scene; native scrolling is untouched
    const id = a.getAttribute("href").slice(1), t = id && film.querySelector("#" + CSS.escape(id)); if (!t) return;
    e.preventDefault(); const top = t.getBoundingClientRect().top + scrollY;
    scrollTo({ top: t.classList.contains("pin") && !film.classList.contains("static") ? top + 2 : top, behavior: reducedMotion() ? "auto" : "smooth" }); history.replaceState(null, "", "#" + id);
  }));
  setMode();
  return { stop() { removeEventListener("scroll", req); removeEventListener("resize", req); mq.removeEventListener("change", setMode); io.disconnect(); } };
}

async function viewHome(main) {
  document.title = "verdict: solve a problem, climb the standings";
  const run = await RUN_PROMISE;
  const chip = contestChip(), heroHost = h("div", { class: "crystal", "aria-hidden": "true" }), judgeHost = h("div", { class: "crystal crystal-judge", "aria-hidden": "true" });
  const hero = makeCrystal(heroHost, { state: "build" }), jc = makeCrystal(judgeHost, { state: "build" });
  const edge = h("div", { class: "edge-glow", "aria-hidden": "true" });
  const flash = () => { if (reducedMotion()) return; edge.classList.remove("go"); void edge.offsetWidth; edge.classList.add("go"); };
  const scn = run ? judgeScene(run, jc, flash) : null, stand = standingsScene(), life = lifeScene();
  const rail = h("nav", { class: "rail", "aria-label": "Sections" }, ...[["top", "Top"], ["judge", "Judged"], ["life", "How it works"], ["claims", "Numbers"], ["standings", "Scoring and standings"]].map(([id, t]) => h("a", { href: "#" + id, title: t, "aria-label": t })), h("span", { class: "railbar", "aria-hidden": "true" }, h("i", { class: "bar-fill" })));
  const film = h("div", { class: "film", "data-glow": "a" }, h("div", { class: "glow", "aria-hidden": "true" }), h("div", { class: "grain", "aria-hidden": "true" }), edge, rail,
    heroScene(chip, heroHost), run ? judgeSection(run, scn, judgeHost) : "", life, claimsScene(), stand.el, footScene());
  main.append(film); const i = intro(); if (i) film.append(i);

  const scenes = {
    judge: (p, st) => { if (scn) scn.render(st ? 1 : p); },
    life: (p, st) => {
      const track = film.querySelector("#life .track"), g = film.querySelector("#life .gallery"), cards = [...track.querySelectorAll(".card")], box = track.querySelector(".selbox");
      const max = Math.max(0, track.scrollWidth - g.clientWidth), k = st ? 0 : seg(p, 0.05, 0.95); track.style.setProperty("--tx", `${-max * k}px`);
      const idx = st ? 0 : Math.min(cards.length - 1, Math.floor(k * cards.length * 0.999)), c = cards[idx];
      cards.forEach((el, ix) => el.classList.toggle("on", ix === idx));
      box.style.setProperty("--l", `${c.offsetLeft - 8}px`); box.style.setProperty("--t", `${c.offsetTop - 8}px`); box.style.setProperty("--w", `${c.offsetWidth + 16}px`); box.style.setProperty("--h", `${c.offsetHeight + 16}px`);
    },
  };
  const heroEl = film.querySelector(".hero"), light = film.querySelector(".hero-light");
  if (heroEl && light && matchMedia("(pointer: fine)").matches && !reducedMotion()) {                 // a soft light follows the pointer over the photo; one cheap property update per frame
    let raf = 0, px = 0, py = 0;
    heroEl.addEventListener("pointermove", (e) => { const r = heroEl.getBoundingClientRect(); px = e.clientX - r.left; py = e.clientY - r.top; if (!raf) raf = requestAnimationFrame(() => { raf = 0; light.style.setProperty("--mx", px + "px"); light.style.setProperty("--my", py + "px"); light.classList.add("on"); }); }, { passive: true });
    heroEl.addEventListener("pointerleave", () => light.classList.remove("on"));
  }
  const eng = engine(film, scenes);

  const loadBoard = async () => {
    const r = await api("GET", "/api/board"); if (!r.ok) { stand.fresh.fail(); return; }
    stand.fresh.ok(); const rows = (r.data.rows || []).slice(0, 5), sig = JSON.stringify(rows);
    if (sig !== stand.box.dataset.sig) {
      stand.box.dataset.sig = sig;
      stand.box.replaceChildren(rows.length ? h("ol", { class: "toprows" }, rows.map((x, ix) => { const li = h("li", { class: "toprow" }, h("span", { class: "rk mono" }, String(x.rank)), h("span", { class: "nm" }, x.name || x.user), h("span", { class: "mono" }, `${x.solved} solved`), h("span", { class: "mono" }, `${x.penalty} min`)); li.style.setProperty("--d", `${ix * 70}ms`); return li; })) : h("p", { class: "muted" }, "No submissions yet. Be the first on the board."));
    }
  };
  stand.refresh = loadBoard;
  await loadBoard(); every(3000, loadBoard); every(1000, stand.fresh.paint);
  state.timers.push({ cancel: () => { eng.stop(); hero.stop(); jc.stop(); } });
}
