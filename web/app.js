"use strict";
// No framework, no build step. Every piece of server-supplied text goes through textContent, never innerHTML: names and compiler
// output are attacker-controlled. The page's CSP also forbids inline script.
const $ = (s) => document.querySelector(s);
const state = { me: null, contest: null, tab: "problem", timers: [], pending: null, attempt: null, lastSubmission: null, demo: false };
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

// ---------------------------------------------------------------------------------------------------- shell
function renderShell() {
  const nav = $("#nav"); nav.replaceChildren();
  const tabs = state.me ? (state.me.entered === false ? [["enter", "Enter contest"], ["board", "Leaderboard"]] : [["problem", "Problem"], ["mine", "My submissions"], ["board", "Leaderboard"]]) : [["login", "Sign in / Create account"], ["board", "Leaderboard"]];
  if (state.me && state.me.role === "organizer") { tabs.length = 0; tabs.push(["board", "Public leaderboard"], ["admin", "Organizer"]); }
  for (const [id, label] of tabs) {
    nav.append(h("button", { "data-tab": id, "aria-current": state.tab === id ? "page" : null, onclick: () => go(id) }, label));
  }
  const who = $("#who"); who.replaceChildren();
  if (state.me) {
    who.append(h("span", { "data-testid": "who" }, `${state.me.name} (${state.me.role}) `), h("button", { id: "logout", onclick: logout }, "Sign out"));
  } else {
    who.append(h("button", { id: "to-login", onclick: () => go("login") }, "Sign in"));
  }
}

async function go(tab, arg) {
  clearTimers(); state.tab = tab; renderShell();
  const main = $("#main"); main.replaceChildren();
  ({ login: viewLogin, enter: viewEnter, problem: viewProblem, mine: viewMine, code: viewCode, board: viewBoard, admin: viewAdmin }[tab] || viewBoard)(main, arg);
}

async function logout() {
  clearTimers();
  await api("POST", "/api/logout", {});                              // the server deletes the session; the cookie is dead even if someone copied it
  try { sessionStorage.removeItem(draftKey()); } catch (_) { /* nothing to remove */ }
  state.me = null; state.pending = null; state.attempt = null; state.lastSubmission = null; state.tab = "login";
  await boot();
}

// ---------------------------------------------------------------------------------------------------- landing: create account / sign in
function authForm(kind, onDone) {
  const isReg = kind === "register";
  const user = h("input", { type: "text", id: `${isReg ? "reg" : "login"}-user`, name: "username", autocomplete: "username", autocapitalize: "none", spellcheck: "false", required: true, maxlength: 20 });
  const pass = h("input", { type: "password", id: `${isReg ? "reg" : "login"}-pass`, name: "password", autocomplete: isReg ? "new-password" : "current-password", required: true, maxlength: 128 });
  const errBox = h("div", { role: "alert", "data-testid": `${kind}-error` });
  const btn = h("button", { type: "submit", class: "primary", id: `${isReg ? "reg" : "login"}-submit` }, isReg ? "Create account" : "Sign in");
  const form = h("form", { class: "card", "data-testid": `${kind}-form`, novalidate: true, onsubmit: async (e) => {
    e.preventDefault(); errBox.replaceChildren(); btn.disabled = true;
    const r = await api("POST", isReg ? "/api/register" : "/api/login", { username: user.value, password: pass.value });
    btn.disabled = false;
    if (!r.ok) { errBox.replaceChildren(h("div", { class: "msg error" }, (r.data && r.data.message) || "Could not do that. Try again.")); return; }
    pass.value = ""; state.pending = null; state.attempt = null; state.lastSubmission = null;
    onDone();
  } },
    h("h2", {}, isReg ? "Create account" : "Sign in"),
    h("label", { for: user.id }, "Username"), user,
    isReg ? h("div", { class: "muted" }, "3 to 20 characters: lowercase letters, digits, underscore.") : "",
    h("label", { for: pass.id }, "Password"), pass,
    isReg ? h("div", { class: "muted" }, "At least 8 characters. Use something you do not use anywhere else.") : "",
    errBox, h("div", { class: "row" }, btn));
  return form;
}

async function viewLogin(main) {
  main.append(h("h1", { class: "hero" }, state.contest.name),
              h("p", {}, "Sign in, or create an account, to take part. Your submissions and your standing are kept, so you can come back later. The leaderboard is public."),
              h("div", { class: "auth" }, authForm("login", boot), authForm("register", boot)));
  if (!state.contest.demo) return;                                  // identities exist only when the server was started in DEMO/TEST mode
  const r = await api("GET", "/api/dev/identities");
  if (!r.ok) return;
  state.demo = true;
  const box = h("div", { class: "card", "data-testid": "demo-identities" }, h("h2", {}, "Demo / test identities"),
    h("p", { class: "msg warn" }, "DEMO MODE. No passwords here and nothing is real: pick who you want to be. A normal server does not offer this."));
  for (const i of r.data.identities) box.append(h("button", { class: "ident", "data-user": i.user, onclick: () => demoLogin(i.user) }, `${i.name} · ${i.role}`));
  main.append(box);
}
async function demoLogin(user) {
  const r = await api("POST", "/api/dev/login", { user });
  if (r.ok) { state.pending = null; state.attempt = null; state.lastSubmission = null; await boot(); }
}

async function viewEnter(main) {
  if (!state.me) return go("login");
  const err = h("div", { role: "alert" });
  main.append(h("h2", {}, `Welcome, ${state.me.name}`),
    h("div", { class: "card" }, h("p", {}, `You are signed in. To submit solutions, enter ${state.contest.name}. You can read the leaderboard without entering.`),
      err, h("div", { class: "row" }, h("button", { id: "enter", class: "primary", onclick: async () => {
        const r = await api("POST", "/api/enter", {});
        if (!r.ok) { err.replaceChildren(h("div", { class: "msg error" }, (r.data && r.data.message) || "Could not enter. Try again.")); return; }
        await boot();
      } }, "Enter contest"))));
}

// ---------------------------------------------------------------------------------------------------- problem + submit
async function viewProblem(main) {
  if (!state.me) return go("login");
  if (state.me.entered === false) return go("enter");
  const label = state.contest.problems[0].label;
  const r = await api("GET", `/api/problems/${encodeURIComponent(label)}`);
  const limit = r.ok ? r.data.source_limit_bytes : 65536;
  main.append(h("h2", {}, `Problem ${label}: ${r.ok ? r.data.title : ""}`),
              h("div", { class: "card" }, h("pre", { class: "statement", "data-testid": "statement" }, r.ok ? r.data.statement : "Could not load the statement.")));

  const draft = loadDraft();
  const lang = h("select", { id: "lang", "aria-label": "Language" }, h("option", { value: "python" }, "Python 3"), h("option", { value: "cpp" }, "C++17"));
  const src = h("textarea", { id: "source", spellcheck: "false", "aria-label": "Your code", placeholder: "Paste your solution here" });
  lang.value = draft.lang; src.value = draft.source;
  const count = h("span", { id: "count", class: "count", "data-testid": "count" });
  const note = h("div", { id: "form-msg", role: "status" });          // live byte-count warning (rewritten on every keystroke)
  const srv = h("div", { id: "server-msg", role: "alert" });          // what the SERVER said about the last submit (kept until the next edit or submit)
  const btn = h("button", { id: "submit", class: "primary", onclick: submit }, "Submit");
  const bytes = () => new TextEncoder().encode(src.value).length;
  const result = h("div", { id: "result", "aria-live": "polite" });
  function update() {
    const n = bytes(), over = n > limit;
    count.textContent = `${kb(n)} KB of ${kb(limit)} KB`;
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
    box.replaceChildren(differs ? h("div", { class: "msg info", "data-testid": "editor-changed" }, `Your editor has changed since this attempt was submitted. The verdict above is for attempt ${short(a.id)}, the code you submitted, not for the code in the editor now. `,
      h("button", { class: "linklike", onclick: () => go("code", a.id) }, "View that code")) : "");
  }
  const onEdit = () => { saveDraft({ lang: lang.value, source: src.value }); srv.replaceChildren(); update(); };
  src.addEventListener("input", onEdit); lang.addEventListener("change", onEdit);
  main.append(h("div", { class: "card" }, h("div", { class: "row" }, lang, count), src, note, srv, h("div", { class: "row" }, btn), result));
  const paint = () => { showResult(result, state.attempt, state.lastSubmission && state.lastSubmission.id === (state.attempt || {}).id ? state.lastSubmission : null); syncChanged(); };
  const resume = () => { if (state.attempt) { paint(); if (!state.lastSubmission || state.lastSubmission.status !== "DONE" || state.lastSubmission.id !== state.attempt.id) poll(result, state.attempt, syncChanged); } };
  update(); resume();

  async function submit() {
    btn.disabled = true; srv.replaceChildren();
    const snap = { lang: lang.value, source: src.value };
    // A retry of the SAME code reuses the id, so a lost confirmation is recovered (the server returns the same submission). Edited code is a NEW attempt.
    if (!state.pending || state.pending.lang !== snap.lang || state.pending.source !== snap.source) state.pending = { id: crypto.randomUUID(), ...snap };
    const r = await api("POST", "/api/submissions", { label, lang: snap.lang, source: snap.source, client_id: state.pending.id });
    if (!r.ok) {
      srv.replaceChildren(h("div", { class: "msg error", "data-testid": "form-error" }, (r.data && r.data.message) || "Could not submit. Try again."));
      update(); return;
    }
    state.attempt = { id: r.data.id, lang: snap.lang, source: snap.source };   // the editor is NOT touched: the code stays where it is
    state.lastSubmission = null; state.pending = null;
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
      if (r.data.status === "DONE") return;
    }
    timer = setTimeout(tick, Date.now() - t0 < 10000 ? 2000 : 5000);
    state.timers.push({ cancel: () => clearTimeout(timer) });
  };
  tick();
}

function showResult(result, attempt, s) {
  if (!attempt) { result.replaceChildren(); return; }
  const when = s && s.submitted_at ? ` · submitted ${clockS(s.submitted_at)}` : "";
  const head = h("div", { class: "attempt-head", "data-testid": "attempt-head" }, `Attempt ${short(attempt.id)} · ${LANG_NAME[attempt.lang] || attempt.lang}${when} `,
    h("button", { class: "linklike", "data-testid": "view-attempt", onclick: () => go("code", attempt.id) }, "View code"));
  const slot = h("div", { "data-slot": "changed" });
  if (!s || s.status !== "DONE") { result.replaceChildren(h("div", { class: "card" }, head, h("div", { class: "msg info", "data-testid": "pending" }, "Submitted. Judging…"), slot)); return; }
  const kids = [head, h("div", { class: `verdict ${s.verdict}`, "data-testid": "verdict" }, s.verdict), h("div", {}, VERDICT_TEXT[s.verdict] || s.verdict)];
  if (s.verdict !== "IE") kids.push(h("div", { class: "muted" }, `${s.time_ms} ms · ${kb(s.mem_kb)} MB`));
  if (s.detail) kids.push(h("pre", { class: "detail", "data-testid": "detail" }, s.detail));
  result.replaceChildren(h("div", { class: "card", "data-id": s.id }, kids, slot));
}

async function viewMine(main) {
  if (!state.me) return go("login");
  // Read cost matters (25 RCU shared by everyone): load the list ONCE, then poll only the rows still judging, one small read each.
  main.append(h("h2", {}, "My submissions"));
  const box = h("div", { "data-testid": "mine" });
  main.append(h("div", { class: "row" }, h("button", { id: "refresh-mine", onclick: () => load() }, "Refresh")), box);
  const row = (s) => h("tr", { "data-id": s.id }, h("td", {}, s.problem), h("td", {}, s.lang),
    h("td", {}, s.status === "DONE" ? h("span", { class: `verdict ${s.verdict}` }, s.verdict) : "judging…"),
    h("td", { class: "num" }, s.status === "DONE" ? `${s.time_ms} ms` : ""), h("td", {}, clockS(s.submitted_at)),
    h("td", {}, h("button", { class: "linklike", "data-testid": "view-code", onclick: () => go("code", s.id) }, "View code")));
  async function load() {
    clearTimers();
    const r = await api("GET", "/api/submissions");
    if (!r.ok) return;
    const rows = r.data.submissions.map(row);
    box.replaceChildren(rows.length ? h("table", {}, h("thead", {}, h("tr", {}, ["Problem", "Language", "Verdict", "Time", "Submitted", ""].map((t) => h("th", {}, t)))), h("tbody", {}, rows)) : h("p", { class: "muted" }, "Nothing submitted yet."));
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
  main.append(h("h2", {}, `Attempt ${short(v.id)}`),
    h("p", { class: "muted", "data-testid": "code-meta" }, `Problem ${v.problem} · ${LANG_NAME[v.lang] || v.lang} · submitted ${clockS(v.submitted_at)}`),
    h("div", { class: "row" }, v.status === "DONE" ? h("span", { class: `verdict ${v.verdict}`, "data-testid": "code-verdict" }, v.verdict) : h("span", { class: "msg info" }, "Still judging…")),
    h("p", { class: "muted" }, "Read-only snapshot of exactly what you submitted. Editing the editor does not change it."),
    h("textarea", { readonly: true, "data-testid": "snapshot", "aria-label": "Submitted code (read only)", class: "snapshot" }));
  $("[data-testid=snapshot]").value = v.source;                      // set as a property: the text is never parsed as markup
}

// ---------------------------------------------------------------------------------------------------- boards
function boardTable(b) {
  const labels = state.contest.problems.map((p) => p.label);
  const head = h("tr", {}, h("th", { class: "num" }, "#"), h("th", {}, "Name"), h("th", { class: "num" }, "Solved"), h("th", { class: "num" }, "Penalty"), labels.map((l) => h("th", {}, l)));
  const rows = b.rows.map((r) => h("tr", { "data-user": r.user }, h("td", { class: "num" }, r.rank), h("td", {}, r.name), h("td", { class: "num", "data-col": "solved" }, r.solved), h("td", { class: "num", "data-col": "penalty" }, r.penalty),
    labels.map((l) => { const c = r.problems[l]; return h("td", { class: c ? (c.solved ? "cell-ok" : "cell-bad") : "" }, c ? (c.solved ? `+${c.tries - 1 || ""} (${c.minute})` : `−${c.tries}`) : ""); })));
  return h("table", { "data-testid": "board" }, h("thead", {}, head), h("tbody", {}, rows));
}

async function viewBoard(main) {
  main.append(h("h2", {}, "Leaderboard"));
  const box = h("div", {}); main.append(box);
  const load = async () => {
    const r = await api("GET", "/api/board");
    if (!r.ok) return;
    box.replaceChildren(
      r.data.frozen ? h("div", { class: "msg warn", "data-testid": "frozen-banner" }, `The scoreboard is frozen. Submissions made after ${clock(state.contest.end - state.contest.freeze_min * 60)} are not shown until the organizers unfreeze it. You still see your own verdicts.`) : "",
      boardTable(r.data),
      h("p", { class: "muted", "data-testid": "refreshed" }, `Refreshed ${new Date().toLocaleTimeString()} (your clock). May lag the judges by several seconds.`));
  };
  await load(); every(2000, load);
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
  go(!state.me ? "login" : state.me.role === "organizer" ? "admin" : state.me.entered ? "problem" : "enter");
}
boot();
