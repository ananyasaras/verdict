# Targeted fixes: results (measured locally on 2026-12-17, Chromium only)

Design, layout, fonts, copy, sections, polyhedron and animations are unchanged. Only the six requested changes were made.

## What changed
1. **Photos.** `hero` behind the hero (full-bleed, `object-position: 62% 40%`, `hero-m` on 700 px and narrower, `fetchpriority=high`, absolutely placed so it cannot shift the layout, dark overlay strongest left and bottom). `clouds` behind "How it works", `summit` behind the standings (both lazy, dark overlay), `peak` as a side panel on the sign-in and create-account pages (hidden at 900 px and narrower, lazy). A credit link by each photo and all four in the footer. WebP with a JPG fallback.
2. **Buttons.** One system for every button and `a.hbtn`: 6 px radius, 40 px high (44 px on touch and at 900 px and narrower), 16 px padding, 15 px semibold. Primary filled, secondary outlined, text links underline on hover, 2 px focus ring with offset, disabled dimmed with a not-allowed cursor, loading with an inline spinner and the label kept (so the width holds). The circle-with-arrow is gone. The contest chip is plain text with a dot. States sheet: `after/button-states-1280.png`, `-390.png`.
3. **One place for the actions.** "Open contest" and "Leaderboard" appear only in the header (tested on the rendered page). The hero has one action, "Watch it judge ↓". Removed: the hero pair, "Full leaderboard" and "Open contest" under the standings, the footer action row. The header is sticky, 64 px, no longer hides on scroll. Phone menu button with `aria-expanded`, Escape and link tap close it and Escape returns focus to the button.
4. **Freshness.** A 22 px ring that drains over the refresh interval, then "Updated N s ago"; the text ticks every second; the ring resets on every refresh; click it to refresh now (`aria-label="Refresh now"`, focus ring). Used on the homepage standings and the leaderboard page.
5. **Sign-in and create account.** Two pages with one layout (`#contest`, `#register`), each linking to the other under the form ("Don't have an account? Create one" / "Already have an account? Sign in"), the `peak` photo on the right on desktop, a Show/Hide password toggle, inline messages under the field. Auth logic and API calls are unchanged.
6. **Colour.** Green `#5fd3c4` (live, Accepted), coral `#ff7a59` (Wrong answer), amber `#f6c15b` (time limit), ice blue `#8cc4ff` (queued, judging, links). Brand violet, wordmark and primary buttons unchanged.

## Measured
| Check | Result |
|---|---|
| Full default suite | 313 passed, 1 skipped, exit 0 (11 min) |
| Homepage browser tests (8) | pass: single Open contest and Leaderboard in the header, header sticky at 0 px and 64 px high, anchors land with the heading below the header (`#life`, `#judge`), phone menu (aria-expanded, Escape, tap closes, 44 px targets), photo priorities and credits, quiet chip, ring and Refresh now, the two auth pages link to each other |
| Real journey (Docker judge): sign in, submit, WA then AC, history, leaderboard | passed, 43 s, no console errors, no sideways scroll at 390 px |
| Lighthouse 13.9.0, mobile, homepage, local server | Performance 94, Accessibility 100, Best Practices 96, SEO 100. FCP 1.8 s, LCP 2.6 s, CLS 0.086, TBT 30 ms, Speed Index 2.4 s. Summary: `lighthouse-home-mobile.json` |
| Text over the photos, worst-case contrast from rendered pixels (1280, 1440 and 390 px) | hero h1 14.2 to 15.7:1, hero sentence 5.9 to 7.9:1, status 8.1:1, credits 10.0 to 11.8:1, small captions 5.8 to 7.6:1, "How it works" text 6.8 to 16.2:1, standings text 6.3 to 12.9:1. All at or above 4.5:1 |
| New accent colours on the page backgrounds (`#07060c`, `#171422`) | all above 7:1 by calculation |
| Impeccable detector | 0 findings |
| Approved recording | unchanged |

## Not done, and why
- **Name, handle and email fields.** The backend takes a username, a password and an optional invite code only. Adding fields the server cannot store would be fake, so the forms keep username and password. Say if you want the API extended.
- **"Go to the page the person was trying to reach".** The only gated destination is the contest (the leaderboard is public), so signing in goes to the contest, as before.
- **Photo credits removed on request** (the Unsplash License does not require them); the attributions stay in `docs/redesign/CREDITS.md`.
- **GitHub link in the footer.** This repo has no remote, so there is nothing to link; the footer holds the photo credits and the font note.
- **Run button.** The workspace has one Submit button; there is no separate Run.
- **Lint and build.** There is no linter and no build step. A JavaScript syntax check (`node --check`, Playwright's bundled node) passes on `app.js` and `home.js`.
- **A phone screenshot of the create-account page for before.** The old journey never captured one.
- Lighthouse numbers come from the local server, so cache headers and CDN effects are not reflected. Firefox and Safari were not run.
