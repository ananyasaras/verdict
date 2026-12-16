# Verdict, M5: try it locally

Everything here runs on your machine. No AWS account, no credentials, no cost. Sign-in uses **local test identities** (no passwords): pick a name and you are that person. That mode exists only when the server is started by `scripts/dev_up.sh` and it refuses to bind to anything but loopback.

## Launch
```
cd ~/verdict
scripts/dev_up.sh          # needs Docker; first run builds the judge image. Ctrl-C stops it and removes its containers.
# open http://127.0.0.1:8080     (PORT=9000 scripts/dev_up.sh to change the port)
```
Identities: **alice, bob, carol, dave** (contestants; dave's display name is deliberately hostile HTML to prove it renders as text) and **olga** (organizer).
Contest time is **simulated**: the small DEV box (bottom right) jumps it to 10:00, 11:29, 11:31 or 12:05. It never moves by itself. The contest runs 09:00-12:00; the public board freezes at 11:30.

> The local server uses the college-contest configuration (`contest_config.py`): at most 2 submissions waiting and **at least 10 s between one person's submissions**, so a second quick submit shows "Please wait N more seconds..." (your code stays in the box). The browser tests use a configuration without the interval.

## Five-minute walkthrough (the 11:29 / 11:31 scenario)
Use separate browser profiles or a private window per person (cookies are per browser, so two tabs in one window share one login).
1. **Alice** (10:00): open the problem, paste `print(0)`, Submit -> **WA**. Paste `import sys` ... a real solution (`a,b=map(int,input().split());print(a+b)`) -> after you set the clock to 11:29 it counts as submitted at 11:29.
2. Set the clock to **11:29** in the DEV box, **Alice** submits the correct solution. Then set the clock to **11:31** (if you click fast enough this is "judged at 11:31"; the automated test holds judging to make it exact).
3. **Anyone** on **Leaderboard** (no login needed): Alice is counted (solved 1, penalty 169 = 149 minutes + 20 for the WA). A yellow banner says the board is frozen.
4. At **11:31** **Bob** submits a correct solution. Bob sees **AC** at once and finds it in *My submissions*.
5. The public board still shows Bob with 0 solved, for as long as you watch it.
6. **Carol** cannot see Bob's verdict (the API answers 404, same as a nonexistent id) and has no organizer tab. **Olga** sees the full standings (Bob solved, 151) and "public scoreboard is FROZEN"; the Unfreeze button is not offered until the clock passes 12:00.
7. Set the clock to **12:05**. Olga ticks the acknowledgement and presses **Unfreeze public scoreboard**. Within a few seconds the public board shows Bob.

## What is enforced where (all in the HTTP handlers, tested)
| Rule | Where |
|---|---|
| no cookie -> 401; wrong role -> 403 | `http_api.py`, per route |
| someone else's submission -> 404, byte-identical to "does not exist" | `GET /api/submissions/<id>` |
| organizer data and personal verdicts are `Cache-Control: private, no-store` + `Vary: Cookie`; every response without an explicit public header defaults to private | `App.handle` |
| public board/contest/problem: `public, max-age=2`, ignores cookies, never sets one | `/api/board` etc. |
| 64 KB source limit | API (413 with a message); the form counts BYTES and disables Submit |
| CSRF: custom header + same-origin check on every POST, cookie is HttpOnly + SameSite=Strict | `_csrf`, `_cookie` |
| CSP `default-src 'self'` (no inline script), all server text rendered with `textContent` | headers + `web/app.js` |
| internal request-size overflow (hidden tests too big) stays **IE**, not scored, no penalty, no detail shown | worker, unchanged |

## Decisions I made that you may want to change
1. **Frontend is plain JavaScript, not React.** There is no Node on this machine, and a build step adds nothing to this flow. The original plan said React; switching later means rewriting `web/app.js` only.
2. **Unfreeze is allowed only after the contest end (12:00), needs `{"confirm":"unfreeze"}` (a checkbox in the UI) and cannot be undone.** You asked for explicit; the "after the end" rule is mine.
3. **Organizers see the failing test number and bundle id** on a submission; contestants never do (decision 2 from M4, unchanged).
4. **Burst fairness**: at most 2 submissions waiting per contestant, optional minimum interval between submissions (off). See docs/BURST_FAIRNESS.md.
4b. **"My submissions" shows the newest 10** and polls only rows still judging (read-cost reasons, see COSTS.md).
5. **No rate limit on submissions yet.** Burst fairness is deferred as you asked; until it exists one contestant can enqueue as fast as the API accepts.
6. **Sessions cannot be revoked** before they expire (8 h): they are signed cookies, not database rows.

## Not real yet
Real sign-in (Cognito needs your approval), CloudFront, anything on Lambda. `lambda_api.py` translates a function-URL event to the same handler, but it has only been run against hand-made events, never on Lambda.

## Running it (updated 2026-12-16)
`scripts/dev_up.sh` starts the normal app on http://127.0.0.1:8080: Create account / Sign in, data kept in `~/.verdict-local/app`. `scripts/dev_up.sh --demo` starts the old preset-identity version (alice, bob, olga; data in `~/.verdict-local/demo`). Organizer: while the app runs, `.venv/bin/python scripts/create_organizer.py <name>` (hidden password prompt). `scripts/reset_local_data.sh app|demo` deletes the data only after you type RESET and only if the app is stopped. Normal mode enforces the 10 s minimum between submissions.
