# Redesign pass, 2026-12-17

Before/after screenshots: `before/` and `after/` (homepage, sign-in, create account, workspace, history, leaderboard at 1280x720, plus phone shots; `after/home-{390,768,1280,1600}.png`). Audit and ranking: `AUDIT.md`.

## 21st
- **Installed from 21st: nothing.** The 21st MCP tools did not load in this session, so no component was copied or installed, and no install limit was used.
- Browsed public 21st listings only (metadata pages, no source). Every component there is React + Tailwind; Verdict is plain JS/CSS with no build. The ideas were re-created by hand:
  - Spotlight Reveal Hero: the soft pointer light over the hero photo (`.hero-light`, pointer: fine only, off under reduced motion).
  - Status Badge: one class per verdict, restyled onto the shared 6px radius and verdict colours.
  - Liquid Glass Sign-in: already covered by the glass sign-in from the previous pass.
- Nothing was copied from 21st; all code here was written for this repo.

## What changed and why
- **Homepage 9 scenes to 5** (hero, judge replay, how it works, numbers, scoring + standings). Removed three single-sentence scenes ("submit.", hidden tests, "fair.") and the macro image, the "03/09" counters and corner captions. The facts they carried are kept: hidden tests and the 20-minute penalty now appear in the scoring rules and the replay.
- **Hero:** the headline is the entry point; one action ("Watch it judge"); the wordmark is a quiet outline along the bottom; one entrance (photo settles, two headline lines rise from a mask, rest fades in, about 1.4 s, off on phones and under reduced motion); a pointer light on desktop.
- **Scoring and standings merged** into one section: rules as a list on the left, live board in a glass card on the right.
- **Claims cards:** diagram moved to a corner, figure first, source as a footnote; consistent card radius.
- **Footer:** one quiet line plus "Back to top", no outline mark.
- **Tablet header:** the menu now starts at 900px (at 768px the old layout wrapped the nav under the header).
- **App pages:** verdict badges use the 6px control radius and a visible edge; calmer table hover; the empty result pane explains what will appear. No decorative motion was added to the workspace.
- Tests updated to the five-scene page (`tests/test_browser_home.py`).

## Second pass: the full engineering checklist
- **Performance (measured, Lighthouse mobile, homepage, local, 3 runs):** performance 98/98/98, LCP 1.8-1.9 s (was 2.6 s), CLS 0.001 (was 0.086), TBT 20 ms. Causes fixed: (1) the first view jumped because the app header and the sheet around `<main>` were visible until JS ran (`body.boot`); (2) the contest, session and recording requests ran one after another, now in parallel; (3) the 700 headline font was not preloaded. `docs/redesign-21st/lighthouse-home-mobile.json`. Best practices stays 96: Lighthouse reports a console error, the 401 that `/api/me` returns to a signed-out visitor (expected, not changed).
- **Contrast over photos:** pixel-sampled every text element on every homepage section and the auth pages at 1280 and 390. Fixed: secondary text on photos and glass (now #cfcade), the standings card (darker plate), `--faint` (#6f6a82 to #8f89a6). The remaining flags were measurement artefacts (the status dot and borders inside a text box); checked by direct calculation (white on the button purple is 5.5:1) and by eye.
- **Real bug found and fixed:** page text drew over the sticky header because `.stage > *{z-index:1}` also caught the header (it existed in the film version too).
- **Touch targets and focus:** new `scripts/audit_ui.py` (throw-away stack, real judge) checks every interactive element, Tab focus visibility and computed text contrast on solid backgrounds, on home, sign-in, create account, enter, workspace (with a verdict), history and leaderboard at 1280 and 390 (touch). First run found 20+ small targets (rail dots 20px, brand link 22px, refresh ring 28px, Show 36px, language select 38px, inline links, "View code", footnote buttons); all fixed (24px minimum, 44px on touch). Final run: 0 findings. Keyboard focus was already visible on every stop.
- **Typography:** before/after of the hero headline: `hero-headline-before-500.png` and `hero-headline-after-700.png`. Chose Bricolage Grotesque 700 with tighter tracking for the hero and section titles (same font file, no new download); a different display font was not needed. Licences unchanged in `web/fonts/licenses/`.
- **Motion:** frame times while scrolling the whole homepage: median 16.7 ms, p95 33 ms at normal CPU and at 4x CPU throttle; one long task of 104 ms at 4x (initial render). Headless software rendering, so a real device will differ. Reduced motion is covered by a test.
- **Consistency:** select, segmented control, badges and buttons share the 6px control radius; cards 8-12px.

## Not done / limits
- **21st tools:** still not loaded in this session after another check. Nothing installed. A fresh Claude Code session is probably needed; if you want a specific 21st component used for real, that needs React and a build.
- **Browsers:** only Chromium was tested (Firefox and Safari are not installed here). `backdrop-filter`, `:has`-free CSS and `mask`-free code were used, but cross-browser rendering is unverified.
- **Real devices:** none; touch was emulated.

## Results (all local)
- Gzipped size: `home.js` 9,549 to about 8.7 KB, CSS up under 1 KB; no new dependencies, far under the 80 KB budget.
- Full suite: 313 passed, 1 skipped, exit 0 (11 min 49 s). Real journey (sign in, wrong answer, accepted, history, leaderboard): no errors, 44.7 s. Impeccable detector: 0 findings. No sideways scroll at 390/768/1280/1600 on home, leaderboard, sign-in, create account.
- No lint or build step exists in this repo. Capture: `captures/2026-12-17-redesign-21st-home.webm`. The approved recording is unchanged (sha256 af50a9a953be80b6...).
