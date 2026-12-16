# Recording walkthrough (45-60 s) — http://127.0.0.1:8080

Start fresh: `scripts/dev_up.sh` (normal mode, 10 s cooldown). Use a new username each take, or `scripts/reset_local_data.sh app` between takes (app stopped). Window about 1440x900, browser zoom 100%.
Timings are a plan (the pauses are the real cooldown); I did not time a human take. The real-browser run of this exact flow passes (tests/test_browser_accounts.py, scripts/capture_screens.py).

| ~Time | Do exactly | Show |
|---|---|---|
| 0:00 | Landing page. In **Create account** type username `ananya_demo`, password `a long passphrase 42`, click **Create account** | the Verdict sign-in page |
| 0:08 | Click **Enter contest** | the workspace: problem, example, limits beside the editor |
| 0:12 | Click in the editor, paste (two lines):<br>`a, b = map(int, input().split())`<br>`print(a + b + 1)` | code and language visible |
| 0:18 | Press **Ctrl+Enter** (or click **Submit**) | "Judging…", then **WA Wrong answer**, attempt id; amber "Next submission in N s" starts counting (the 10 s cooldown) |
| 0:24 | Click at the end of line 2, press **Left** once (cursor before `)`), then **Backspace** 4 times (removes ` + 1`) | cursor stays where it is; note "editor changed since attempt" appears |
| 0:28 | Wait until the countdown disappears (about 10 s after the first submit), then **Ctrl+Enter** | **AC Accepted**, new attempt id |
| 0:38 | Click **My submissions**, then **View code** on the older (WA) row | read-only snapshot still shows `print(a + b + 1)` |
| 0:46 | Click **Leaderboard**; press **Tab** until the `+1 (…)` cell is outlined | your row highlighted ("you"), tip: solved at minute … after 1 wrong try, penalty 20 |
| 0:55 | Stop | |

If a take is too slow, the cooldown is the only forced wait (10 s). Screenshots of every step: `docs/screenshots/` (desktop 1440x900, laptop 1280x720, mobile 390x844; taken on a throw-away account).
