# Recording walkthrough (45-60 s, real judge, real 10 s cooldown)

An automated version of exactly this run exists: `scripts/e2e_journey.py` (real browser, throw-away database, real Docker judge) wrote `build/journey/verdict-journey.webm` (about 48 s, 1280x720) and the screenshots `docs/screenshots/final-*.png`. To record it yourself on your own site:

**Before you start**: open http://127.0.0.1:8080/ in a window about 1280x720, signed out (use a private window, or Sign out). Use a NEW username so the board shows one clean row. Start your screen recorder.

| Time | Do | What the viewer sees |
|---|---|---|
| 0-10 s | Do nothing; let the scene on the homepage play | `print(a + b + 1)` gets WA, the `+ 1` is marked and removed, AC, the board row goes to 1 solved, penalty 20 |
| 10 s | Click **Open contest** | The sign-in screen |
| 12 s | Click **Create account**, type a username and a password (8+ characters), click **Create account** | Welcome screen |
| 17 s | Click **Enter contest** | The workspace: example, editor, language, Submit |
| 19 s | Click in the editor and type the two lines below, then press **Ctrl+Enter** | Cursor stays in the editor; the verdict chip says judging |
| 24 s | WA appears (about 2 s). Do not touch it for a moment | Wrong answer, attempt 1, and "Submit in N s" counting down |
| 26-34 s | Click at the end of line 2 and delete ` + 1` (4 backspaces) while the cooldown runs | You can type during the cooldown; the note says the verdict is for attempt 1, not the code now |
| 36 s | When the button says **Submit**, press **Ctrl+Enter** | Accepted, attempt 2 |
| 39 s | Click **My submissions** | Attempt 2 AC, Attempt 1 WA |
| 41 s | Click **View code** on Attempt 1 | The original source with `a + b + 1` |
| 45 s | Click **Leaderboard**, hold 6 s | Rank 1, solved 1, penalty 20 (0 minutes + 20 for one wrong try) |

Code to type (two lines; the first Enter is a newline in the editor):
```
a, b = map(int, input().split())
print(a + b + 1)
```
The second attempt is the same code with ` + 1` removed. The cooldown is the real `min_interval_s` of 10 s: if Submit still says "Submit in N s" wait for it; do not cut the video.
