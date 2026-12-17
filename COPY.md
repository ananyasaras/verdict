> 2026-12-17: homepage headline is now "Solve a problem. Climb the standings." (chosen over "Competitive programming, in practice." after rendering both: it says what a contestant does and what the page ranks). Earlier: it was "Competitive programming, in practice." with one supporting sentence; sections Contest, Recorded run, How it works. Older lines below about "Submit a solution. See how it scores." are superseded.

# COPY

The visible words. Sentence case. Active voice. Errors say what to do. One name per action: **Open contest** leads to **Enter contest** leads to **Submit**. Wording that already worked is kept; changes are marked (new).

## Homepage (`/`, signed out)
- Nav: Verdict (home) · How judging works · Leaderboard · **Open contest**
- Headline: Submit a solution. See how it scores.
- Under it: **Open contest** · Watch a submission
- One line: Verdict judges Python and C++ against hidden tests in a locked-down sandbox and ranks contestants ICPC-style.
- (new) Entry hint under the buttons: Sign in or create an account to enter. The leaderboard is public.
- Scene caption: Recorded local demo of one real run on Verdict's own judge (local Docker sandbox judge, 2026-12-16).
- Scene controls (new): Replay · Pause / Play · Skip to result. Reduced motion: Replay without animation.
- Scene status lines: Attempt 1 is ready to submit. / Submitted. Judging attempt 1… / Wrong answer. The mistake is the extra + 1. / Removed + 1. The cooldown lets you keep editing. / Submitted. Judging attempt 2… / Accepted. Penalty 20: minute 0 plus 20 for one wrong try.
- How judging works: Submit · Queue · Judge · Score (see `web/home.js`; each step shows a real figure from the recording). Closing: Open contest · See the leaderboard.

## Open contest (sign in or create an account) (`/#contest`)
- (new) Heading: Open the contest. Subhead: {contest name}. Sign in to pick up where you left off, or create an account to take part.
- (new) Two tabs, one task each: **Sign in** | **Create account**
- Sign in: Username · Password · button **Sign in** · text link: New here? Create an account
- Create account: Username (hint: 3 to 20 characters: lowercase letters, digits, underscore.) · Password (hint: At least 8 characters. Use something you do not use anywhere else.) · Invite code, only when required (hint: This contest is invite-only. The organizer gives you the code.) · button **Create account** · text link: Already have an account? Sign in
- Errors (server wording kept): Could not do that. Try again. / That username is taken. Choose another. / password and invite messages from the server.
- Demo mode only: Demo identities. DEMO MODE. No passwords here and nothing is real: pick who you want to be.
- After signing in: Welcome, {name}. You are signed in. To submit solutions, enter {contest}. You can read the leaderboard without entering. · **Enter contest**

## Workspace
- Header: Problem · My submissions · Leaderboard · {name} ({role}) · Sign out
- Problem pane: A  A + B · statement · Example (input / output) · Limits (1 second of CPU time, 256 MB of memory, Source code up to 64 KB)
- Editor toolbar: language (Python 3 / C++17) · 0.1 / 64.0 KB · Next submission in {n} s · Attempt {n}: {verdict} · **Submit** (during cooldown: Submit in {n} s)
- Placeholder: Paste or write your solution here…
- Empty verdict panel: Submit (or press Ctrl+Enter) to see your verdict here. Your code stays in the editor.
- Judging: Judging…
- Verdict panel: Attempt {n} · {id} · Python 3 · submitted {time} · View code / {glyph} WA Wrong answer / {ms} ms · {mb} MB
- Edited since: This verdict is for attempt {n} ({id}) as submitted, not for the code in the editor now. View attempt {n}
- Too large: Your code is {x} KB; the limit is {y} KB. Shorten it to submit.
- Busy / lost answer (kept): The system is busy and did not accept that yet. Press Submit again in a few seconds: it will not be counted twice. Your code is still in the box.
- Verdict names: AC Accepted · WA Wrong answer · TLE Time limit exceeded · MLE Memory limit exceeded · RE Runtime error · CE Compilation error · IE Internal error. Your submission was not scored and does not count as a wrong try. Tell an organizer.
- Phone: tabs **Problem** | **Code**; Example (collapsible) above the editor.

## My submissions
- Heading: My submissions · button Refresh
- Columns: Attempt (time) · Problem · Language · Verdict · Time · (action) **View code**
- (new) Failed attempts show the action as **View code** with the verdict beside it; the newest first. Phone: each submission is a stacked row: verdict and time on top, language and View code below.
- (new) Empty: No submissions yet. Open the problem and submit your first solution. · **Go to problem**
- View code page: Submission {id}: {verdict} · Problem A · Python 3 · submitted {time} · Read-only snapshot of exactly what you submitted. Editing the editor does not change it. · (new) Back to my submissions

## Leaderboard
- Heading: Leaderboard · Columns: Rank · Contestant · Solved · Penalty · A
- (new) One-line meaning under the heading: Ranked by problems solved, then by lower penalty (minutes).
- Legend (kept): +1 (60) = solved at minute 60 after 1 wrong try. + (12) = solved at minute 12 first time. −2 = 2 wrong tries, unsolved. Penalty = solve minute + 20 per wrong try, summed over solved problems.
- Row marker: you
- Empty (new): No one has solved a problem yet. Be the first.
- Frozen: The scoreboard is frozen. Submissions made after {time} are not shown until the organizers unfreeze it. You still see your own verdicts.
- Footer: Refreshed {time} (your clock). May lag the judges by several seconds.
