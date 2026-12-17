# Polish pass: results (measured locally on 2026-12-17, Chromium only)

## What changed
Pairing A (Instrument Serif, Geist, Geist Mono) from one `tokens.css`; a calm, unpinned homepage with a 60 px sticky header (the only "Open contest" and "Leaderboard"), a hero with the recorded run beside the headline, "How judging works", a screenshot strip, and a compact scoring and standings section; one 6 px-radius button system with real disabled, aria-disabled and loading states; quiet status chips; every app view has one (visually hidden) h1. Reasons and removals: `DECISIONS.md`. Claims with file:line proof: `CLAIMS.md`.

## Measured
| Check | Result |
|---|---|
| Full default suite | 311 passed, 1 skipped, exit 0 (11 m 35 s) |
| Homepage browser tests (rewritten) | 6 passed: story beats, focus never stolen, one Open contest / Leaderboard, anchors land below the sticky header, phone menu (aria-expanded, Escape, focus return, tap closes), 44 px targets, reduced-motion story, standings freshness |
| Real journey (Docker judge): sign in, submit, WA then AC, history, leaderboard | passed, 54 s, no console errors, no sideways scroll at 390 px |
| In-repo accessibility audit (`JOURNEY_A11Y=1`) on 7 pages | no findings: one h1, main, skip link, alt text, control and field names, text contrast of at least 4.5:1 (3:1 large) against the nearest opaque background |
| Hero text over the image (rendered pixels, brightest pixel behind the text) | h1 15.5 to 18.0:1, sentence 11.7 to 12.6:1, status 7.7 to 8.3:1 at 1280, 1440 and 390 px |
| Shipped weight, gzip | app.js 13.5 KB, home.js 6.6 KB, style.css 5.7 KB, home.css 3.6 KB, tokens.css 1.3 KB; fonts 70 KB; hero SVGs 15 KB + 8 KB (raw) |
| Impeccable detector | 3 warnings, 0 errors: "overused font" for Instrument Serif and Geist (a deliberate choice) |
| Approved recording | sha256 unchanged (`af50a9a953be80b6…`) |

## Not run
- **Lighthouse and axe-core**: not installed, no node or npm here, and downloading axe-core was not allowed in this session. The in-repo audit above is not a substitute; it checks fewer things. No Lighthouse numbers are claimed.
- Type-check, lint, build: not applicable (plain JS and CSS, no build step).
- Firefox and Safari: only Chromium is installed.
- The feedback screenshots A, B, C were not available to me, so they are not in `feedback/`.
- Manual run by a person: not done; the Playwright journey is the end-to-end flow.

## Known limits
- The hero is an original SVG illustration, not a photo. `TODO(ananya)`: shoot it from `SHOT-LIST.md`. AVIF/WebP do not apply to SVG.
- The "failing test is shown" beat is not possible: hidden tests stay hidden by design (`views.py:7-8`).
- "Sandboxed" is true for the local Docker judge; the AWS judge is not deployed.
- The gallery PNGs are from the pre-final run's styling (workspace pages).

## Files
Before/after: `before/polish/`, `after/compare-*.png` (11 pairs; no phone registration shot exists), `after/states-1280.png` and `states-390.png`, `type-audition/`. Motion capture: `captures/2026-12-17-homepage-polish.webm` (not committed, 3.4 MB).
