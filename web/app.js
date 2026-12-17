"use strict";
// No framework, no build step. Every piece of server-supplied text goes through textContent, never innerHTML: names and compiler
// output are attacker-controlled. The page's CSP also forbids inline script.
const $ = (s) => document.querySelector(s);
const state = { me: null, contest: null, tab: "problem", timers: [], pending: null, attempt: null, lastSubmission: null, demo: false };
const HOME_ANCHORS = ["#home", "#top", "#submit", "#judge", "#life", "#safe", "#claims", "#tests", "#fair", "#standings", "#end"], IN_PAGE = HOME_ANCHORS.slice(1);   // in-page anchors of the homepage: the browser scrolls, nothing re-renders
const LANG_NAME = { python: "Python 3", cpp: "C++17" };
const clockS = (epoch) => new Date(epoch * 1000).toISOString().slice(11, 19);
const short = (id) => String(id).slice(0, 8);
// The editor draft survives tab switches and page reloads (sessionStorage, this browser tab only), and is dropped on sign-out.
const draftKey = () => `verdict-draft:${state.me ? state.me.user : ""}`;
const loadDraft = () => { try { return Object.assign({ lang: "python", source: "" }, JSON.parse(sessionStorage.getItem(draftKey()) || "{}")); } catch (_) { return { lang: "python", source: "" }; } };
const saveDraft = (d) => { try { sessionStorage.setItem(draftKey(), JSON.stringify(d)); } catch (_) { /* storage full or blocked: the in-memory editor still works */ } };

function h(tag, attrs, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (k === "class") el.className = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (v === true) el.setAttribute(k, "");
    else if (v !== false && v != null) el.setAttribute(k, v);
  }
  for (const kid of kids.flat()) if (kid != null) el.append(kid.nodeType ? kid : document.createTextNode(String(kid)));
  return el;
}

const NO_ANSWER = "No answer from the server. Your submission may or may not have arrived. Press Submit again: it will not be counted twice. Your code is still in the box.";
async function api(method, path, body) {
  const opts = { method, headers: { "X-Verdict": "1" }, credentials: "same-origin", signal: AbortSignal.timeout(20000) };   // never hang forever
  if (body !== undefined) { opts.headers["Content-Type"] = "application/json"; opts.body = JSON.stringify(body); }
  try {
    const r = await fetch(path, opts);
    let data = null;
    try { data = await r.json(); } catch (_) { /* non-JSON error */ }
    return { ok: r.ok, status: r.status, data };
  } catch (_) {                                                      // connection dropped, response lost, or timed out
    return { ok: false, status: 0, data: { error: "no_answer", message: NO_ANSWER } };
  }
}

const VERDICT_TEXT = {
  AC: "Accepted", WA: "Wrong answer", TLE: "Time limit exceeded", MLE: "Memory limit exceeded", RE: "Runtime error", CE: "Compilation error",
  IE: "Internal error. Your submission was not scored and does not count as a wrong try. Tell an organizer.",
};
const clearTimers = () => { state.timers.forEach((t) => (t && t.cancel ? t.cancel() : clearInterval(t))); state.timers = []; };
const every = (ms, fn) => { state.timers.push(setInterval(fn, ms)); };
const kb = (n) => (n / 1024).toFixed(1);
const clock = (epoch) => { const d = new Date(epoch * 1000); return d.toISOString().slice(11, 16); };

// "Updated N s ago", with a ring that drains over the refresh interval. Clicking the ring refreshes now. Used by the homepage standings and the leaderboard page.
function freshness({ testid, interval, refresh, title }) {
  let lastOk = 0, failing = false;
  const tpl = document.createElement("template"); tpl.innerHTML = '<svg viewBox="0 0 22 22" aria-hidden="true" focusable="false"><circle class="trk" cx="11" cy="11" r="9"/><circle class="drain" cx="11" cy="11" r="9" pathLength="100"/></svg>';
  const ring = h("button", { type: "button", class: "ring", "aria-label": "Refresh now", title: "Refresh now", onclick: () => refresh() }, tpl.content.firstChild);
  const text = h("span", { "data-testid": testid, role: "status" }, "Loading…"); if (title) text.title = title;
  const el = h("span", { class: "fresh" }, ring, text);
  el.style.setProperty("--dur", `${interval}ms`);
  const restart = () => { ring.classList.remove("run"); void ring.offsetWidth; ring.classList.add("run"); };
  const paint = () => { if (!lastOk) return; const n = Math.round((Date.now() - lastOk) / 1000), ago = n < 2 ? "just now" : `${n} s ago`; el.classList.toggle("bad", failing); text.textContent = failing ? `Reconnecting… board from ${ago}` : `Updated ${ago}`; };
  return { el, paint, ok() { failing = false; lastOk = Date.now(); restart(); paint(); }, fail() { failing = true; if (!lastOk) text.textContent = "Standings unavailable"; restart(); paint(); } };
}

// ---------------------------------------------------------------------------------------------------- shell
function renderShell() {
  const nav = $("#nav"); nav.replaceChildren();
  const tabs = state.me ? (state.me.entered === false ? [["enter", "Enter contest"], ["board", "Leaderboard"]] : [["problem", "Problem"], ["mine", "My submissions"], ["board", "Leaderboard"]]) : (state.tab === "login" ? [["board", "Leaderboard"]] : [["login", "Open contest"], ["board", "Leaderboard"]]);
  if (state.me && state.me.role === "organizer") { tabs.length = 0; tabs.push(["board", "Public leaderboard"], ["admin", "Organizer"]); }
  for (const [id, label] of tabs) {
    nav.append(h("button", { "data-tab": id, "aria-current": state.tab === id ? "page" : null, onclick: () => go(id) }, label));
  }
  const cc = $("#contest-chip"); if (cc && state.contest) { const c = contestChip(); cc.className = "chip" + (c.live ? " live" : ""); cc.replaceChildren(h("i", { "aria-hidden": "true" }), c.text); }
  const who = $("#who"); who.replaceChildren();
  if (state.me) {
    who.append(h("span", { "data-testid": "who" }, state.me.name, h("span", { class: "who-role" }, ` (${state.me.role})`)), h("button", { id: "logout", onclick: logout }, "Sign out"));
  } else {
    if (state.tab !== "login") who.append(h("button", { id: "to-login", onclick: () => go("login") }, "Sign in"));
  }
}

async function go(tab, arg) {
  clearTimers(); state.tab = tab; renderShell(); document.body.classList.toggle("home", tab === "home"); document.body.dataset.tab = tab;
  const main = $("#main"); main.replaceChildren(); main.classList.remove("workspace");
  const done = ({ home: viewHome, login: viewLogin, enter: viewEnter, problem: viewProblem, mine: viewMine, code: viewCode, board: viewBoard, admin: viewAdmin }[tab] || viewBoard)(main, arg);
  if (tab !== "home" && tab !== "login" && tab !== "enter") Promise.resolve(done).then(() => { if (document.activeElement === document.body) main.focus({ preventScroll: true }); });   // a new view starts at its top for keyboard and screen-reader users; login and enter place focus on their own field/button
  return done;
}

async function logout() {
  clearTimers();
  await api("POST", "/api/logout", {});                              // the server deletes the session; the cookie is dead even if someone copied it
  try { sessionStorage.removeItem(draftKey()); } catch (_) { /* nothing to remove */ }
  state.me = null; state.pending = null; state.attempt = null; state.attemptNo = 0; state.lastSubmission = null; state.tab = "login";
  history.replaceState(null, "", "#contest");                         // after signing out you land on the sign-in form, not the homepage
  await boot();
}

// ---------------------------------------------------------------------------------------------------- landing: create account / sign in
function authForm(kind, onDone) {
  const isReg = kind === "register";
  const user = h("input", { type: "text", id: `${isReg ? "reg" : "login"}-user`, name: "username", autocomplete: "username", autocapitalize: "none", spellcheck: "false", required: true, maxlength: 20 });
  const pass = h("input", { type: "password", id: `${isReg ? "reg" : "login"}-pass`, name: "password", autocomplete: isReg ? "new-password" : "current-password", required: true, maxlength: 128 });
  const reveal = h("button", { type: "button", class: "reveal", "aria-controls": pass.id, "aria-pressed": "false", onclick: () => { const show = pass.type === "password"; pass.type = show ? "text" : "password"; reveal.textContent = show ? "Hide" : "Show"; reveal.setAttribute("aria-pressed", String(show)); } }, "Show");
  const passBox = h("div", { class: "pw" }, pass, reveal);
  const invite = isReg && state.contest.invite_required ? h("input", { type: "text", id: "reg-invite", name: "invite", autocomplete: "off", autocapitalize: "none", spellcheck: "false", required: true, maxlength: 200 }) : null;
  const errBox = h("div", { role: "alert", class: "field-err", "data-testid": `${kind}-error` });
  const btn = h("button", { type: "submit", class: "primary", id: `${isReg ? "reg" : "login"}-submit` }, isReg ? "Create account" : "Sign in");
  // An error sits directly under the field it is about (and that field takes focus); only errors about the whole form stay above the button.
  const fields = [user, pass, ...(invite ? [invite] : [])];
  const clearError = () => { errBox.replaceChildren(); fields.forEach((f) => { f.removeAttribute("aria-invalid"); f.removeAttribute("aria-describedby"); }); };
  const showError = (message, code) => {
    const target = /invite/i.test(message) && invite ? invite : /^choose a username|^enter your username|username is taken/i.test(message) ? user : code === "username_taken" ? user : /password/i.test(message) || code === "bad_credentials" || code === "locked" ? pass : null;
    errBox.id = `${kind}-err`; errBox.replaceChildren(h("div", { class: "msg error" }, message));
    if (target) { target.setAttribute("aria-invalid", "true"); target.setAttribute("aria-describedby", errBox.id); (target.closest(".pw") || target).after(errBox); target.focus(); } else btn.closest(".row").before(errBox);
  };
  const form = h("form", { class: "panel", "data-testid": `${kind}-form`, novalidate: true, oninput: () => { if (errBox.firstChild) clearError(); }, onsubmit: async (e) => {
    e.preventDefault(); clearError();
    if (!user.value.trim()) return showError("Enter your username.");
    if (!pass.value) return showError("Enter your password.");
    btn.disabled = true; btn.setAttribute("aria-busy", "true");
    const r = await api("POST", isReg ? "/api/register" : "/api/login", { username: user.value, password: pass.value, ...(invite ? { invite: invite.value } : {}) });
    btn.disabled = false; btn.removeAttribute("aria-busy");
    if (!r.ok) { showError((r.data && r.data.message) || "Could not do that. Try again.", r.data && r.data.error); return; }
    try { localStorage.setItem("verdict-last-user", user.value.trim().toLowerCase()); } catch (_) { /* private mode */ }
    pass.type = "password"; pass.value = ""; if (invite) invite.value = ""; state.pending = null; state.attempt = null; state.attemptNo = 0; state.lastSubmission = null;
    onDone();
  } },
    h("h2", {}, isReg ? "Create account" : "Sign in"),
    h("label", { for: user.id }, "Username"), user,
    isReg ? h("div", { class: "hint" }, "3 to 20 characters: lowercase letters, digits, underscore.") : "",
    h("label", { for: pass.id }, "Password"), passBox,
    isReg ? h("div", { class: "hint" }, "At least 8 characters. Use something you do not use anywhere else.") : "",
    invite ? [h("label", { for: "reg-invite" }, "Invite code"), invite, h("div", { class: "hint" }, "This contest is invite-only. The organizer gives you the code.")] : "",
    errBox, h("div", { class: "row" }, btn));
  return form;
}

async function viewLogin(main, which) {                       // two pages with one layout: #contest signs in, #register creates an account; each links to the other
  const kind = which === "register" ? "register" : "login", isReg = kind === "register";
  const form = authForm(kind, () => { history.replaceState(null, "", "#contest"); return boot(); });
  let last = ""; try { last = localStorage.getItem("verdict-last-user") || ""; } catch (_) { /* none */ }
  if (!isReg) form.querySelector("input[name=username]").value = last;          // a returning contestant only types the password
  form.querySelector("h2").className = "sr";
  form.append(h("p", { class: "switch" }, isReg ? "Already have an account? " : "Don't have an account? ", h("a", { class: "link", href: isReg ? "#contest" : "#register", "data-auth": isReg ? "login" : "register" }, isReg ? "Sign in" : "Create one")));
  document.title = isReg ? "Create account · verdict" : "Sign in · verdict";
  const entry = h("div", { class: "entry" }, h("h1", {}, isReg ? "Create your account" : "Open the contest"),
    h("p", { class: "lead" }, isReg ? `${state.contest.name}. One account for the contest; the leaderboard stays public.` : `${state.contest.name}. Sign in to pick up where you left off. The leaderboard is public.`), form);
  const pic = h("picture", {}, h("source", { srcset: "/img/peak.webp", type: "image/webp" }), h("img", { src: "/img/peak.jpg", alt: "", width: "1400", height: "933", loading: "lazy", decoding: "async" }));
  const fact = (t, d) => h("li", {}, h("b", {}, t), h("span", {}, d));
  const aside = h("aside", { class: "auth-photo", "aria-label": "About the contest" }, pic, h("div", { class: "auth-copy" }, h("p", { class: "auth-big" }, "Solve a problem. Climb the standings."),
    h("ul", { class: "auth-facts" }, fact("Python 3 or C++17", "Pick a language for each submission."), fact("Hidden tests", "You see the verdict, the time and the memory. The test cases stay on the judge."), fact("ICPC scoring", "Most problems solved ranks first; a lower penalty breaks ties. The leaderboard is public."))));
  const wrap = h("div", { class: "auth-split" }, entry, aside);
  main.append(wrap);
  (!isReg && last ? form.querySelector("input[type=password]") : form.querySelector("input")).focus();
  if (!state.contest.demo) return;                                  // identities exist only when the server was started in DEMO/TEST mode
  const r = await api("GET", "/api/dev/identities");
  if (!r.ok) return;
  state.demo = true;
  const box = h("div", { class: "panel mt", "data-testid": "demo-identities" }, h("h2", {}, "Demo identities"),
    h("p", { class: "msg warn" }, "DEMO MODE. No passwords here and nothing is real: pick who you want to be. A normal server does not offer this."));
  for (const i of r.data.identities) box.append(h("button", { class: "ident", "data-user": i.user, onclick: () => demoLogin(i.user) }, `${i.name} · ${i.role}`));
  entry.append(box);
}
async function demoLogin(user) {
  const r = await api("POST", "/api/dev/login", { user });
  if (r.ok) { state.pending = null; state.attempt = null; state.attemptNo = 0; state.lastSubmission = null; await boot(); }
}

async function viewEnter(main) {
  if (!state.me) return go("login");
  const err = h("div", { role: "alert" });
  main.append(h("div", { class: "auth-wrap narrow" }, h("h1", {}, `Welcome, ${state.me.name}`),
    h("div", { class: "panel mt" }, h("p", { class: "flush" }, `You are signed in. To submit solutions, enter ${state.contest.name}. You can read the leaderboard without entering.`),
      err, h("div", { class: "row" }, h("button", { id: "enter", class: "primary", onclick: async () => {
        const r = await api("POST", "/api/enter", {});
        if (!r.ok) { err.replaceChildren(h("div", { class: "msg error" }, (r.data && r.data.message) || "Could not enter. Try again.")); return; }
        await boot();
      } }, "Enter contest")))));
  $("#enter").focus({ preventScroll: true });                          // the one thing to do on this screen
}

// ---------------------------------------------------------------------------------------------------- problem + submit
// The statement file is plain text with "## Example" and "## Limits" sections; anything else is shown as paragraphs.
function parseStatement(text) {
  const out = { intro: [], examples: [], limits: [] }; let sec = "intro", cur = null, para = [];
  const flush = () => { if (para.length) out.intro.push(para.join(" ")); para = []; };
  for (const raw of String(text).split("\n")) {
    const line = raw.trimEnd(), m = line.match(/^##\s+(.*)$/);
    if (m) { flush(); const t = m[1].toLowerCase(); sec = t.startsWith("example") ? "example" : t.startsWith("limit") ? "limits" : "intro"; if (sec === "example") { cur = { input: [], output: [], mode: null }; out.examples.push(cur); } continue; }
    if (!line.trim()) { if (sec === "intro") flush(); continue; }
    if (sec === "intro") para.push(line.trim());
    else if (sec === "limits") out.limits.push(line.trim());
    else { const io = line.match(/^(input|output):\s*(.*)$/i); if (io) { cur.mode = io[1].toLowerCase(); cur[cur.mode].push(io[2]); } else if (cur.mode) cur[cur.mode].push(line); }
  }
  flush(); return out;
}
function statementView(text) {
  const st = parseStatement(text), box = h("div", { class: "statement", "data-testid": "statement" });
  for (const para of st.intro) box.append(h("p", {}, para));
  st.examples.forEach((e, i) => box.append(h("h3", {}, st.examples.length > 1 ? `Example ${i + 1}` : "Example"),
    h("div", { class: "sample" }, h("b", {}, "input"), h("span", {}, e.input.join("\n")), h("b", {}, "output"), h("span", {}, e.output.join("\n")))));
  if (st.limits.length) box.append(h("h3", {}, "Limits"), h("ul", { class: "limits" }, st.limits.map((l) => h("li", {}, l))));
  return box;
}

function mobileExample(text) {
  const e = parseStatement(text).examples[0]; if (!e) return "";
  return h("details", { class: "m-example", "data-testid": "m-example" }, h("summary", {}, "Example"), h("div", { class: "sample" }, h("b", {}, "input"), h("span", {}, e.input.join("\n")), h("b", {}, "output"), h("span", {}, e.output.join("\n"))));
}

async function viewProblem(main) {
  if (!state.me) return go("login");
  if (state.me.entered === false) return go("enter");
  const label = state.contest.problems[0].label;
  const r = await api("GET", `/api/problems/${encodeURIComponent(label)}`);
  const limit = r.ok ? r.data.source_limit_bytes : 65536;
  const readPane = h("section", { class: "pane", id: "read-pane", "aria-label": "Problem" },
    h("div", { class: "pane-head" }, h("span", { class: "tag" }, label), h("h2", {}, r.ok ? r.data.title : "")),
    r.ok ? statementView(r.data.statement) : h("div", { class: "statement", "data-testid": "statement" }, "Could not load the statement."));

  const draft = loadDraft();
  const lang = h("select", { id: "lang", "aria-label": "Language" }, h("option", { value: "python" }, "Python 3"), h("option", { value: "cpp" }, "C++17"));
  const src = h("textarea", { id: "source", spellcheck: "false", "aria-label": "Your code", placeholder: "Paste or write your solution here…" });
  lang.value = draft.lang; src.value = draft.source;
  const count = h("span", { id: "count", class: "count", "data-testid": "count" });
  const cool = h("span", { class: "cool", id: "cooldown", role: "status", "data-testid": "cooldown" });
  const note = h("div", { id: "form-msg", role: "status" });          // live byte-count warning (rewritten on every keystroke)
  const srv = h("div", { id: "server-msg", role: "alert" });          // what the SERVER said about the last submit (kept until the next edit or submit)
  const btn = h("button", { id: "submit", class: "primary", onclick: () => { if (coolLeft() <= 0) submit(); } }, "Submit");
  const bytes = () => new TextEncoder().encode(src.value).length;
  const result = h("div", { id: "result", class: "result", "aria-live": "polite" });
  const startCooldown = (s) => { state.cooldownUntil = Date.now() + s * 1000; tickCool(); };
  const coolLeft = () => Math.ceil(((state.cooldownUntil || 0) - Date.now()) / 1000);
  function tickCool() { const left = coolLeft(); cool.textContent = left > 0 ? `Next submission in ${left} s` : ""; btn.setAttribute("aria-disabled", String(left > 0)); btn.textContent = left > 0 ? `Submit in ${left} s` : "Submit"; }
  const iv = setInterval(() => { if (!cool.isConnected) clearInterval(iv); else tickCool(); }, 500);
  function update() {
    const n = bytes(), over = n > limit;
    count.textContent = `${kb(n)} / ${kb(limit)} KB`;
    count.classList.toggle("over", over);
    btn.disabled = over || n === 0;
    note.replaceChildren(over ? h("div", { class: "msg error", "data-testid": "too-large" }, `Your code is ${kb(n)} KB; the limit is ${kb(limit)} KB. Shorten it to submit.`) : "");
    syncChanged();
  }
  // The verdict below belongs to the code that was SUBMITTED, not to whatever is in the editor now. Say so as soon as they differ.
  function syncChanged() {
    const box = result.querySelector("[data-slot=changed]"); if (!box) return;
    const a = state.attempt;
    const differs = a && (src.value !== a.source || lang.value !== a.lang);
    const n = a && a.no ? `attempt ${a.no}` : `attempt ${short(a.id)}`;
    box.replaceChildren(differs ? h("p", { class: "stale", "data-testid": "editor-changed" }, `This verdict is for ${n} (${short(a.id)}) as submitted, not for the code in the editor now. `,
      h("button", { class: "linklike", onclick: () => go("code", a.id) }, `View ${n}`)) : "");
  }
  const onEdit = () => { saveDraft({ lang: lang.value, source: src.value }); srv.replaceChildren(); update(); };
  src.addEventListener("input", onEdit); lang.addEventListener("change", onEdit);
  src.addEventListener("keydown", (e) => { if ((e.ctrlKey || e.metaKey) && e.key === "Enter" && !btn.disabled) { e.preventDefault(); if (coolLeft() <= 0) submit(); } });
  const codePane = h("section", { class: "pane editor-pane", id: "code-pane", "aria-label": "Solution" },
    h("div", { class: "toolbar" }, lang, count, cool, h("span", { id: "attempt-chip", class: "chip", "aria-hidden": "true" }), h("span", { class: "spacer" }), h("span", { class: "muted small kbdhint" }, h("kbd", {}, "Ctrl"), " + ", h("kbd", {}, "Enter")), btn),
    r.ok ? mobileExample(r.data.statement) : "", src, note, srv, result);
  const ws = h("div", { class: "ws", "data-view": state.view || "read" }, 
    h("div", { class: "tabs-m", role: "group", "aria-label": "Switch between problem and code" },
      ["read", "code"].map((v) => h("button", { "data-view": v, "aria-pressed": String((state.view || "read") === v), onclick: () => { state.view = v; ws.dataset.view = v; ws.querySelectorAll(".tabs-m button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.view === v))); if (v === "code") src.focus(); } }, v === "read" ? "Problem" : "Code"))),
    readPane, codePane);
  main.classList.add("workspace"); main.append(ws);
  const paint = () => { showResult(result, state.attempt, state.lastSubmission && state.lastSubmission.id === (state.attempt || {}).id ? state.lastSubmission : null); syncChanged(); };
  const resume = () => { if (!state.attempt) paint(); else { paint(); if (!state.lastSubmission || state.lastSubmission.status !== "DONE" || state.lastSubmission.id !== state.attempt.id) poll(result, state.attempt, syncChanged); } };
  update(); resume(); tickCool();

  async function submit() {
    btn.disabled = true; btn.setAttribute("aria-busy", "true"); srv.replaceChildren();
    const snap = { lang: lang.value, source: src.value };
    // A retry of the SAME code reuses the id, so a lost confirmation is recovered (the server returns the same submission). Edited code is a NEW attempt.
    if (!state.pending || state.pending.lang !== snap.lang || state.pending.source !== snap.source) state.pending = { id: crypto.randomUUID(), ...snap };
    const r = await api("POST", "/api/submissions", { label, lang: snap.lang, source: snap.source, client_id: state.pending.id });
    btn.removeAttribute("aria-busy");
    if (!r.ok) {
      if (r.data && r.data.error === "too_soon" && r.data.retry_after_s) startCooldown(r.data.retry_after_s);
      srv.replaceChildren(h("div", { class: "msg error", "data-testid": "form-error" }, (r.data && r.data.message) || "Could not submit. Try again."));
      update(); return;
    }
    state.attemptNo = (state.attemptNo || 0) + 1;
    state.attempt = { id: r.data.id, no: state.attemptNo, lang: snap.lang, source: snap.source };   // the editor is NOT touched: the code and the cursor stay where they are
    state.lastSubmission = null; state.pending = null;
    if (state.contest.min_interval_s) startCooldown(state.contest.min_interval_s);
    update(); paint();
    poll(result, state.attempt, syncChanged);
  }
}

function poll(result, attempt, after) {
  // Read budget: poll every 2 s for the first 10 s (verdicts normally arrive well inside that), then every 5 s.
  clearTimers();
  const t0 = Date.now();
  let timer = null;
  const tick = async () => {
    const r = await api("GET", `/api/submissions/${attempt.id}`);
    if (r.ok && state.attempt && state.attempt.id === attempt.id) {
      state.lastSubmission = r.data;
      showResult(result, attempt, r.data); if (after) after();
      if (r.data.status === "DONE") { revealResult(result); return; }
    }
    timer = setTimeout(tick, Date.now() - t0 < 10000 ? 2000 : 5000);
    state.timers.push({ cancel: () => clearTimeout(timer) });
  };
  tick();
}

// When a verdict lands: if the strip is (partly) off-screen, as on a phone where it sits under the editor, bring it into view without moving focus, and flash it once.
function revealResult(result) {
  const calm = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const r = result.getBoundingClientRect();
  if (r.height && (r.bottom > innerHeight || r.top < 0)) result.scrollIntoView({ block: "nearest", behavior: calm ? "auto" : "smooth" });
  if (!calm) { result.classList.remove("fresh"); void result.offsetWidth; result.classList.add("fresh"); }
}
function chip(attempt, s) {                                          // the verdict again, next to Submit, where the eyes already are (the full strip stays below the editor)
  const c = document.getElementById("attempt-chip"); if (!c) return;
  c.className = attempt && s && s.status === "DONE" ? `chip verdict ${s.verdict}` : "chip";
  c.textContent = !attempt ? "" : s && s.status === "DONE" ? `Attempt ${attempt.no || short(attempt.id)}: ${s.verdict}` : `Attempt ${attempt.no || short(attempt.id)}: judging…`;
}
// The contestant's timeline. Only what the stored record backs: Received (submitted_at), PENDING, RUNNING, DONE (judged_at). There is no queue position in the API, so none is shown.
function timeline(s) {
  const st = s ? s.status : "PENDING", done = st === "DONE";
  const step = (cls, label, when) => h("li", { class: `tl-${cls}` }, h("span", { class: "dot", "aria-hidden": "true" }), h("span", { class: "tl-t" }, label), when ? h("span", { class: "tl-when mono" }, when) : "");
  const took = done && s.judged_at && s.submitted_at ? Math.max(0, s.judged_at - s.submitted_at) : null;
  return h("div", { class: "tl-wrap" },
    h("ol", { class: "tl", "data-testid": "timeline" },
      step("done", "Received", s && s.submitted_at ? clockS(s.submitted_at) : ""),
      step(done ? "done" : "now", done ? "Judged" : st === "RUNNING" ? "Judging" : "Waiting for a judge", ""),
      step(done ? "done" : "next", "Verdict", done && s.judged_at ? clockS(s.judged_at) : "")),
    took !== null ? h("p", { class: "tl-total mono", "data-testid": "took" }, `${took} s from submit to verdict`) : "");
}
function showResult(result, attempt, s) {
  chip(attempt, s);
  if (!attempt) { result.replaceChildren(h("p", { class: "empty" }, "Submit (or press Ctrl+Enter) to see your verdict here. Your code stays in the editor.")); return; }
  const when = s && s.submitted_at ? ` · submitted ${clockS(s.submitted_at)}` : "";
  const head = h("div", { class: "attempt-head", "data-testid": "attempt-head" }, `Attempt ${attempt.no ? attempt.no + " · " : ""}${short(attempt.id)} · ${LANG_NAME[attempt.lang] || attempt.lang}${when}`,
    h("button", { class: "linklike", "data-testid": "view-attempt", onclick: () => go("code", attempt.id) }, "View code"));
  const slot = h("div", { "data-slot": "changed" });
  if (!s || s.status !== "DONE") { result.replaceChildren(h("div", { "data-testid": "pending-box" }, head, h("div", { class: "judging", "data-testid": "pending" }, s && s.status === "RUNNING" ? "Judging…" : "Waiting for a judge…"), timeline(s), slot)); return; }
  const kids = [head, h("div", { class: "verdict-line" }, h("span", { class: `verdict big ${s.verdict}`, "data-testid": "verdict" }, s.verdict), h("span", {}, VERDICT_TEXT[s.verdict] || s.verdict))];
  if (s.verdict !== "IE") kids.push(h("div", { class: "muted mono small" }, `${s.time_ms} ms · ${kb(s.mem_kb)} MB`));
  kids.push(timeline(s));
  if (s.detail) kids.push(h("pre", { class: "detail", "data-testid": "detail" }, s.detail));
  result.replaceChildren(h("div", { "data-id": s.id }, kids, slot));
}

async function viewMine(main) {
  if (!state.me) return go("login");
  // Read cost matters (25 RCU shared by everyone): load the list ONCE, then poll only the rows still judging, one small read each.
  main.append(h("div", { class: "row between" }, h("h2", {}, "My submissions"), h("button", { id: "refresh-mine", onclick: () => load() }, "Refresh")), h("p", { class: "lead-sm" }, "Every attempt, newest first. Open View code to see exactly what you submitted, including the wrong ones."));
  const box = h("div", { "data-testid": "mine" });
  main.append(box);
  const attemptNo = {};                                              // "Attempt 2" = the second try at this problem, counted oldest first
  const row = (s) => h("tr", { "data-id": s.id },
    h("td", { class: "c-a" }, `Attempt ${attemptNo[s.id] || ""} · ${s.problem}`.replace("Attempt  ", "Problem ")),
    h("td", { class: "c-v vc" }, s.status === "DONE" ? h("span", { class: `verdict badge ${s.verdict}` }, s.verdict) : h("span", { class: "muted" }, "judging…")),
    h("td", { class: "c-l" }, LANG_NAME[s.lang] || s.lang),
    h("td", { class: "num c-t" }, s.status === "DONE" && s.verdict !== "IE" ? `${s.time_ms} ms` : ""), h("td", { class: "num c-s" }, clockS(s.submitted_at)),
    h("td", { class: "c-x" }, h("button", { class: "view", "data-testid": "view-code", "aria-label": `View code of ${`attempt ${attemptNo[s.id] || ""}`.trim()}, ${s.status === "DONE" ? s.verdict : "judging"}`, onclick: () => go("code", s.id) }, "View code")));
  async function load() {
    clearTimers();
    const r = await api("GET", "/api/submissions");
    if (!r.ok) return;
    const subs = r.data.submissions.slice().sort((x, y) => y.submitted_at - x.submitted_at || (x.id < y.id ? 1 : -1));   // newest first
    const seen = {}; for (const s of subs.slice().reverse()) { seen[s.problem] = (seen[s.problem] || 0) + 1; attemptNo[s.id] = seen[s.problem]; }
    const rows = subs.map(row);
    box.replaceChildren(rows.length ? h("div", { class: "table-wrap" }, h("table", { class: "hist" }, h("thead", {}, h("tr", {}, [["Attempt"], ["Verdict"], ["Language"], ["Time", "num"], ["Submitted", "num"], [""]].map(([t, c]) => h("th", { class: c || "" }, t)))), h("tbody", {}, rows)))
      : h("div", { class: "empty-box" }, h("p", {}, "No submissions yet. Open the problem and submit your first solution."), h("button", { class: "primary", onclick: () => go("problem") }, "Go to problem")));
    const pending = r.data.submissions.filter((x) => x.status !== "DONE").map((x) => x.id);
    if (pending.length) every(3000, async () => {
      for (const id of pending.slice()) {
        const one = await api("GET", `/api/submissions/${id}`);
        if (one.ok && one.data.status === "DONE") { pending.splice(pending.indexOf(id), 1); const old = box.querySelector(`tr[data-id="${id}"]`); if (old) old.replaceWith(row(one.data)); }
      }
      if (!pending.length) clearTimers();
    });
  }
  await load();
}

async function viewCode(main, id) {
  if (!state.me) return go("login");
  main.append(h("div", { class: "row" }, h("button", { id: "back", onclick: () => go("mine") }, "← My submissions"), h("button", { onclick: () => go("problem") }, "Back to the editor")));
  const r = await api("GET", `/api/submissions/${encodeURIComponent(id)}/source`);
  if (!r.ok) { main.append(h("div", { class: "msg error", "data-testid": "code-error" }, r.status === 404 ? "That submission was not found." : ((r.data && r.data.message) || "Could not load it."))); return; }
  const v = r.data;
  main.append(h("div", { class: "pane wide" },
    h("div", { class: "pane-head" }, h("h2", {}, `Attempt ${short(v.id)}`),
      v.status === "DONE" ? h("span", { class: `verdict ${v.verdict}`, "data-testid": "code-verdict" }, v.verdict) : h("span", { class: "muted" }, "Still judging…")),
    h("p", { class: "muted mono pad", "data-testid": "code-meta" }, `Problem ${v.problem} · ${LANG_NAME[v.lang] || v.lang} · submitted ${clockS(v.submitted_at)}`),
    h("div", { class: "pad" }, timeline(v)),
    h("textarea", { readonly: true, "data-testid": "snapshot", "aria-label": "Submitted code (read only)", class: "snapshot" }),
    h("p", { class: "muted pad" }, "Read-only snapshot of exactly what you submitted. Editing the editor does not change it.")));
  $("[data-testid=snapshot]").value = v.source;                      // set as a property: the text is never parsed as markup
}

// ---------------------------------------------------------------------------------------------------- boards
function noteCell(c) {
  const wrong = c.solved ? c.tries - 1 : c.tries;
  const text = c.solved ? `+${wrong || ""} (${c.minute})` : `−${c.tries}`;
  const tip = c.solved
    ? `Solved at minute ${c.minute} of the contest after ${wrong} wrong ${wrong === 1 ? "try" : "tries"}. Penalty: ${c.minute} + 20 × ${wrong} = ${c.minute + 20 * wrong} minutes.`
    : `${c.tries} wrong ${c.tries === 1 ? "try" : "tries"}, not solved yet. Wrong tries cost 20 penalty minutes each once the problem is solved.`;
  const t = h("span", { class: "tip", role: "tooltip" }, tip);
  const b = h("button", { class: "note", type: "button", "aria-label": `${text}. ${tip}`, onclick: (e) => { e.stopPropagation(); const open = !b.classList.contains("open"); closeTips(); b.classList.toggle("open", open); placeTip(b); },
    onmouseenter: () => placeTip(b), onfocus: () => placeTip(b) }, text, t);
  return b;
}
function placeTip(b) {                                              // position:fixed so the table's horizontal scroll box cannot clip it
  const t = b.querySelector(".tip"); if (!t) return;
  const r = b.getBoundingClientRect(), w = Math.min(240, innerWidth - 16);
  t.style.maxWidth = `${w}px`; t.style.top = `${Math.round(r.bottom + 6)}px`; t.style.left = `${Math.round(Math.max(8, Math.min(innerWidth - w - 8, r.right - w)))}px`;
}
const closeTips = () => document.querySelectorAll("button.note.open").forEach((x) => x.classList.remove("open"));
document.addEventListener("click", closeTips);
document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeTips(); });

function boardTable(b) {
  const labels = state.contest.problems.map((p) => p.label);
  const head = h("tr", {}, h("th", { class: "num" }, "Rank"), h("th", {}, "Contestant"), h("th", { class: "num" }, "Solved"), h("th", { class: "num" }, "Penalty (min)"), labels.map((l) => h("th", { class: "num" }, l)));
  const mine = state.me && state.me.role === "contestant" ? state.me.user : null;
  const rows = b.rows.map((r) => h("tr", { "data-user": r.user, class: r.user === mine ? "me" : "", "aria-current": r.user === mine ? "true" : null },
    h("td", { class: "num" }, r.rank), h("td", {}, r.name, r.user === mine ? h("span", { class: "you" }, "you") : ""),
    h("td", { class: "num", "data-col": "solved" }, r.solved), h("td", { class: "num", "data-col": "penalty" }, r.penalty),
    labels.map((l) => { const c = r.problems[l]; return h("td", { class: `num ${c ? (c.solved ? "cell-ok" : "cell-bad") : ""}` }, c ? noteCell(c) : ""); })));
  if (!rows.length) return h("div", { class: "empty-box", "data-testid": "board-empty" }, h("p", {}, "No one has solved a problem yet. Be the first."));
  return h("div", { class: "table-wrap" }, h("table", { class: "board", "data-testid": "board" }, h("thead", {}, head), h("tbody", {}, rows)));
}

async function viewBoard(main) {
  const fresh = freshness({ testid: "refreshed", interval: 2000, refresh: () => load(), title: "Measured by this browser: time since the last successful refresh. The browser asks every 2 s; the server may serve a board a few seconds old." });
  main.append(h("div", { class: "row between flush" }, h("h2", {}, "Leaderboard"), fresh.el), h("p", { class: "lead-sm" }, "Ranked by problems solved, then by lower penalty (minutes)."));
  const box = h("div", {}); main.append(box);
  const load = async () => {
    const r = await api("GET", "/api/board");
    if (!r.ok) { fresh.fail(); return; }           // keep the last good board on screen
    fresh.ok();
    const sig = JSON.stringify([r.data.frozen, r.data.rows]);
    if (sig === box.dataset.sig && box.firstChild) return;
    box.dataset.sig = sig;
    const active = document.activeElement && document.activeElement.classList && document.activeElement.classList.contains("note") ? document.activeElement.closest("tr").dataset.user + "|" + document.activeElement.closest("td").cellIndex : null;
    const open = box.querySelector("button.note.open");                 // a refresh must not close a tip the reader is looking at
    const openKey = open ? open.closest("tr").dataset.user + "|" + open.closest("td").cellIndex : null;
    const tops = new Map([...box.querySelectorAll("tbody tr[data-user]")].map((tr) => [tr.dataset.user, tr.getBoundingClientRect().top]));
    box.replaceChildren(
      r.data.frozen ? h("div", { class: "msg warn", "data-testid": "frozen-banner" }, `Scoreboard frozen. Submissions made after ${clock(state.contest.end - state.contest.freeze_min * 60)} are not shown until the organizers unfreeze it. You still see your own verdicts.`) : "",
      h("div", { class: "sheet-dark" }, boardTable(r.data)),
      h("p", { class: "legend" }, h("code", {}, "+1 (60)"), " = solved at minute 60 after 1 wrong try. ", h("code", {}, "+ (12)"), " = solved at minute 12 first time. ", h("code", {}, "−2"), " = 2 wrong tries, unsolved. Penalty = solve minute + 20 per wrong try, summed over solved problems. Focus or tap a cell for its meaning."));
    if (tops.size && !matchMedia("(prefers-reduced-motion: reduce)").matches)          // rows that changed position slide to their new place (300 ms)
      box.querySelectorAll("tbody tr[data-user]").forEach((tr) => { const was = tops.get(tr.dataset.user); if (was === undefined) return; const d = was - tr.getBoundingClientRect().top; if (d) tr.animate([{ transform: `translateY(${d}px)` }, { transform: "none" }], { duration: 300, easing: "cubic-bezier(.22,1,.36,1)" }); });
    if (openKey) { const [u, ci] = openKey.split("|"); const tr = box.querySelector(`tr[data-user="${CSS.escape(u)}"]`); const b = tr && tr.cells[+ci] && tr.cells[+ci].querySelector("button.note"); if (b) { b.classList.add("open"); placeTip(b); } }
    if (active) { const [u, ci] = active.split("|"); const tr = box.querySelector(`tr[data-user="${CSS.escape(u)}"]`); const b = tr && tr.cells[+ci] && tr.cells[+ci].querySelector("button.note"); if (b) b.focus(); }
  };
  await load(); every(2000, load); every(1000, fresh.paint);
}

async function viewAdmin(main) {
  if (!state.me || state.me.role !== "organizer") return go("board");
  main.append(h("h2", {}, "Organizer"));
  const box = h("div", {}); main.append(box);
  const load = async () => {
    const r = await api("GET", "/api/admin/board");
    if (!r.ok) { box.replaceChildren(h("div", { class: "msg error" }, (r.data && r.data.message) || "Not available.")); return; }
    const st = r.data.public_state;
    const ack = h("input", { type: "checkbox", id: "ack" });
    const btn = h("button", { id: "unfreeze", class: "danger", disabled: true, onclick: unfreeze }, "Unfreeze public scoreboard");
    ack.addEventListener("change", () => { btn.disabled = !ack.checked; });
    const status = st.unfrozen_at ? "The public scoreboard is unfrozen." : st.public_frozen ? "The public scoreboard is FROZEN." : "The public scoreboard is live (not frozen yet).";
    const controls = (st.unfrozen_at || !st.ended) ? h("p", { class: "muted" }, st.unfrozen_at ? "" : "You can unfreeze once the contest has ended.") :
      h("div", { class: "card" }, h("label", {}, ack, " I understand this publishes the final standings and cannot be undone."), h("div", { class: "row" }, btn));
    // keep an in-progress confirmation ticked across refreshes
    const wasTicked = box.querySelector("#ack") && box.querySelector("#ack").checked;
    box.replaceChildren(h("div", { class: "msg info", "data-testid": "public-state" }, status), controls,
      h("h3", {}, "Full standings (organizers only)"), boardTable(r.data.board));
    if (wasTicked && box.querySelector("#ack")) { box.querySelector("#ack").checked = true; box.querySelector("#unfreeze").disabled = false; }
  };
  async function unfreeze() {
    const r = await api("POST", "/api/admin/unfreeze", { confirm: "unfreeze" });
    if (!r.ok) box.prepend(h("div", { class: "msg error" }, r.data.message));
    await load();
  }
  await load(); every(3000, load);
}

// ---------------------------------------------------------------------------------------------------- dev panel (only if the server is in dev mode)
async function devPanel() {
  const p = $("#devpanel");
  if (!state.contest.demo) { p.hidden = true; return; }
  const r = await api("GET", "/api/dev/identities");
  if (!r.ok) { p.hidden = true; return; }
  p.hidden = false; p.replaceChildren(h("div", {}, "DEV: simulated contest clock"), h("div", { "data-testid": "devclock" }, ""));
  const c = state.contest;
  const jump = (label, t) => h("button", { "data-clock": label, onclick: async () => { await api("POST", "/api/dev/clock", { t }); await refreshMe(); } }, label);
  p.append(jump("10:00", c.start + 3600), jump("11:29", c.end - 31 * 60), jump("11:31", c.end - 29 * 60), jump("12:05", c.end + 5 * 60));
  await refreshMe();
}
async function refreshMe() {
  const r = await api("GET", "/api/me");
  const d = $("[data-testid=devclock]");
  if (r.ok && d) d.textContent = `contest time ${clock(r.data.now)}`;
}

async function boot() {
  clearTimers();
  const c = await api("GET", "/api/contest");
  if (!c.ok) { $("#main").replaceChildren(h("p", { class: "msg error" }, "Contest not found.")); return; }
  state.contest = c.data; $("#contest-name").textContent = c.data.name;
  const me = await api("GET", "/api/me");
  state.me = me.ok ? me.data : null;
  await devPanel();
  const hash = location.hash;                                        // #home, #how, #demo: the public homepage. #contest: sign in / the contest. #leaderboard: the public board.
  if (HOME_ANCHORS.includes(hash) || (!state.me && hash !== "#contest" && hash !== "#leaderboard" && hash !== "#register")) { await go("home"); if (hash !== "#home" && HOME_ANCHORS.includes(hash)) document.getElementById(hash.slice(1)).scrollIntoView(); return; }
  if (hash === "#leaderboard") return go("board");
  if (!state.me) return go("login", hash === "#register" ? "register" : "");
  go(state.me.role === "organizer" ? "admin" : state.me.entered ? "problem" : "enter");
}
window.addEventListener("hashchange", () => { if (!IN_PAGE.includes(location.hash)) boot(); });   // #how and #demo are in-page anchors: the browser scrolls, nothing re-renders
boot();
