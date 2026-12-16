"use strict";
// No framework, no build step. Every piece of server-supplied text goes through textContent, never innerHTML: names and compiler
// output are attacker-controlled. The page's CSP also forbids inline script.
const $ = (s) => document.querySelector(s);
const state = { me: null, contest: null, tab: "problem", timers: [], submitId: null, lastSubmission: null };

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
  const tabs = state.me ? [["problem", "Problem"], ["mine", "My submissions"], ["board", "Leaderboard"]] : [["board", "Leaderboard"]];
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

async function go(tab) {
  clearTimers(); state.tab = tab; renderShell();
  const main = $("#main"); main.replaceChildren();
  ({ login: viewLogin, problem: viewProblem, mine: viewMine, board: viewBoard, admin: viewAdmin }[tab] || viewBoard)(main);
}

async function logout() { await api("POST", "/api/logout", {}); state.me = null; state.tab = "login"; await boot(); }

// ---------------------------------------------------------------------------------------------------- login (local test identities only)
async function viewLogin(main) {
  const r = await api("GET", "/api/dev/identities");
  main.append(h("h2", {}, "Sign in"));
  if (!r.ok) { main.append(h("p", { class: "msg info" }, "Sign-in is not available in this build.")); return; }
  main.append(h("p", { class: "msg warn" }, "Local test identities. There are no passwords here and nothing is real: pick who you want to be."));
  const box = h("div", {});
  for (const i of r.data.identities) {
    box.append(h("button", { class: "ident", "data-user": i.user, onclick: () => login(i.user) }, `${i.name} · ${i.role}`));
  }
  main.append(box);
}
async function login(user) {
  const r = await api("POST", "/api/dev/login", { user });
  if (r.ok) { state.submitId = null; await boot(); }
}

// ---------------------------------------------------------------------------------------------------- problem + submit
async function viewProblem(main) {
  if (!state.me) return go("login");
  const label = state.contest.problems[0].label;
  const r = await api("GET", `/api/problems/${encodeURIComponent(label)}`);
  const limit = r.ok ? r.data.source_limit_bytes : 65536;
  main.append(h("h2", {}, `Problem ${label}: ${r.ok ? r.data.title : ""}`),
              h("div", { class: "card" }, h("pre", { class: "statement", "data-testid": "statement" }, r.ok ? r.data.statement : "Could not load the statement.")));

  const lang = h("select", { id: "lang", "aria-label": "Language" }, h("option", { value: "python" }, "Python 3"), h("option", { value: "cpp" }, "C++17"));
  const src = h("textarea", { id: "source", spellcheck: "false", "aria-label": "Your code", placeholder: "Paste your solution here" });
  const count = h("span", { id: "count", class: "count", "data-testid": "count" });
  const note = h("div", { id: "form-msg", role: "status" });          // live byte-count warning (rewritten on every keystroke)
  const srv = h("div", { id: "server-msg", role: "alert" });          // what the SERVER said about the last submit (kept until the next edit or submit)
  const btn = h("button", { id: "submit", class: "primary", onclick: submit }, "Submit");
  const bytes = () => new TextEncoder().encode(src.value).length;
  function update() {
    const n = bytes(), over = n > limit;
    count.textContent = `${kb(n)} KB of ${kb(limit)} KB`;
    count.classList.toggle("over", over);
    btn.disabled = over || n === 0;
    note.replaceChildren(over ? h("div", { class: "msg error", "data-testid": "too-large" }, `Your code is ${kb(n)} KB; the limit is ${kb(limit)} KB. Shorten it to submit.`) : "");
  }
  src.addEventListener("input", () => { srv.replaceChildren(); update(); }); update();
  const result = h("div", { id: "result", "aria-live": "polite" });
  main.append(h("div", { class: "card" }, h("div", { class: "row" }, lang, count), src, note, srv, h("div", { class: "row" }, btn), result));
  if (state.lastSubmission) showResult(result, state.lastSubmission);

  async function submit() {
    btn.disabled = true; srv.replaceChildren();
    if (!state.submitId) state.submitId = crypto.randomUUID();       // one id per attempt: a double click or retry cannot create two submissions
    const r = await api("POST", "/api/submissions", { label, lang: lang.value, source: src.value, client_id: state.submitId });
    if (!r.ok) {
      srv.replaceChildren(h("div", { class: "msg error", "data-testid": "form-error" }, (r.data && r.data.message) || "Could not submit. Try again."));
      update(); return;
    }
    const id = r.data.id; state.submitId = null; src.value = ""; update();
    result.replaceChildren(h("div", { class: "msg info", "data-testid": "pending" }, "Submitted. Judging…"));
    poll(result, id);
  }
}

function poll(result, id) {
  // Read budget: poll every 2 s for the first 10 s (verdicts normally arrive well inside that), then every 5 s.
  clearTimers();
  const t0 = Date.now();
  let timer = null;
  const tick = async () => {
    const r = await api("GET", `/api/submissions/${id}`);
    if (r.ok) {
      state.lastSubmission = r.data;
      showResult(result, r.data);
      if (r.data.status === "DONE") return;
    }
    timer = setTimeout(tick, Date.now() - t0 < 10000 ? 2000 : 5000);
    state.timers.push({ cancel: () => clearTimeout(timer) });
  };
  tick();
}

function showResult(result, s) {
  if (s.status !== "DONE") { result.replaceChildren(h("div", { class: "msg info", "data-testid": "pending" }, "Judging…")); return; }
  const kids = [h("div", { class: `verdict ${s.verdict}`, "data-testid": "verdict" }, s.verdict),
                h("div", {}, VERDICT_TEXT[s.verdict] || s.verdict)];
  if (s.verdict !== "IE") kids.push(h("div", { class: "muted" }, `${s.time_ms} ms · ${kb(s.mem_kb)} MB`));
  if (s.detail) kids.push(h("pre", { class: "detail", "data-testid": "detail" }, s.detail));
  result.replaceChildren(h("div", { class: "card", "data-id": s.id }, kids));
}

async function viewMine(main) {
  if (!state.me) return go("login");
  // Read cost matters (25 RCU shared by everyone): load the list ONCE, then poll only the rows still judging, one small read each.
  main.append(h("h2", {}, "My submissions"));
  const box = h("div", { "data-testid": "mine" });
  main.append(h("div", { class: "row" }, h("button", { id: "refresh-mine", onclick: () => load() }, "Refresh")), box);
  const row = (s) => h("tr", { "data-id": s.id }, h("td", {}, s.problem), h("td", {}, s.lang),
    h("td", {}, s.status === "DONE" ? h("span", { class: `verdict ${s.verdict}` }, s.verdict) : "judging…"),
    h("td", { class: "num" }, s.status === "DONE" ? `${s.time_ms} ms` : ""), h("td", {}, clock(s.submitted_at)));
  async function load() {
    clearTimers();
    const r = await api("GET", "/api/submissions");
    if (!r.ok) return;
    const rows = r.data.submissions.map(row);
    box.replaceChildren(rows.length ? h("table", {}, h("thead", {}, h("tr", {}, ["Problem", "Language", "Verdict", "Time", "Submitted"].map((t) => h("th", {}, t)))), h("tbody", {}, rows)) : h("p", { class: "muted" }, "Nothing submitted yet."));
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
  const r = await api("GET", "/api/dev/identities");
  const p = $("#devpanel");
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
  const c = await api("GET", "/api/contest");
  if (!c.ok) { $("#main").replaceChildren(h("p", { class: "msg error" }, "Contest not found.")); return; }
  state.contest = c.data; $("#contest-name").textContent = c.data.name;
  const me = await api("GET", "/api/me");
  state.me = me.ok ? me.data : null;
  await devPanel();
  go(state.me ? (state.me.role === "organizer" ? "admin" : "problem") : "login");
}
boot();
