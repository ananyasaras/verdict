# Redesign v2: results (all measured locally on 2026-12-17)

## Shipped weight (files served by the app, gzip -9)
| File | Raw | Gzipped |
|---|---|---|
| app.js | 41.8 KB | 13.4 KB |
| home.js | 26.7 KB | 9.0 KB |
| crystal.js | 6.1 KB | 2.6 KB |
| style.css | 23.8 KB | 6.2 KB |
| home.css | 22.4 KB | 6.1 KB |
| Fonts (6 woff2, already compressed) | 141 KB | 141 KB |
| 5 gallery screenshots (PNG, lazy-loaded) | 335 KB | 313 KB |
| macro.svg | 31.9 KB | 5.4 KB |

JavaScript before interaction is about 25 KB gzipped (target in the brief: 180 KB). There is no framework, no GSAP, no three.js and no smooth-scroll library.

## Tests
- Homepage browser tests (real Chromium): 5 passed. They cover the scrubbed replay (WA then AC with the crystal states), nav hide/return, rail progress, reduced motion and a 390 px phone (no sideways scroll), the standings freshness label and the entry flow.
- Other browser tests: 9 passed. The full default suite result is in JOURNAL.md.
- Impeccable detector: 0 findings.

## Not measured (and why)
- Lighthouse scores, LCP and CLS: Lighthouse is not installed here and I did not fabricate numbers.
- 60 fps: headless Chromium here renders in software, so a frame-rate figure would not describe a real laptop.
- Firefox and Safari (WebKit): only Chromium is installed in this environment. The pinned scenes use plain `position: sticky`, which both support, but I have not seen them run.
