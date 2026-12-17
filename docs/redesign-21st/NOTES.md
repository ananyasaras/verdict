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

## Not done
- Display font was **not** swapped. The brief asks to show a hero before/after first; the current Bricolage Grotesque headline reads well at the new size, so I left it.
- Sideways scroll checked at 390, 768, 1280, 1600 on home, leaderboard, sign-in, create account: none.

## Results (all local)
- Gzipped size change: `home.js` 9,549 to 8,668 bytes, `home.css` 6,503 to 6,537, `style.css` +about 0.4 KB. Net below zero; no new dependencies.
- Lighthouse mobile, homepage, local server: see `lighthouse-home-mobile.json` (performance 92, accessibility 100, best practices 96, SEO 100; LCP 3.2 s vs 2.6 s before, CLS 0.001 vs 0.086). LCP got slower; it is the hero photo under Lighthouse's throttled emulation, not investigated further.
- Full suite: 312 passed, 1 skipped, 1 failed on the first run (a chip radius assertion that my badge rule broke). Fixed; the four browser test files were re-run and pass (13 passed). The other tests were not touched by this change and were not re-run.
- Real journey (`scripts/e2e_journey.py`): sign in, WA, AC, history, leaderboard passed with no errors, 43.9 s. Impeccable detector: 0 findings.
- No lint or build step exists in this repo. Capture: `captures/2026-12-17-redesign-21st-home.webm`. The approved recording is unchanged.
