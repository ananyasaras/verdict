# Redesign v2 plan: "a product film you scroll through" (local only)

You said "just redesign and send the local site", so this plan is written alongside the build instead of before it.

## Inventory (before)
Stack: plain JS and CSS, no build step, no node/npm on this machine. Python API serves the files. Before screenshots: `docs/redesign/before/` (1440, 768, 390).
Fonts were Geist / Geist Mono. Palette: grey canvas, lavender sheets.

## Deviations from the brief (and why)
| Brief | What I did | Why |
|---|---|---|
| React, R3F/three.js, GSAP + plugins, Lenis, sharp, Lighthouse | Vanilla JS, an SVG crystal, CSS sticky scenes driven by one scroll loop | No node/npm here, and you chose no-build earlier. Native scrolling is never replaced. |
| Unsplash/Pexels macro photos | A procedural circuit-trace macro I drew as SVG | Photo licences cannot be verified offline; no third-party image is shipped. |
| Lighthouse numbers | Not run (no Lighthouse available). I report measured page weight instead | Nothing is claimed that was not measured. |
| Testimonials, contest-floor photos, GitHub/write-up links | Omitted | No real quotes, no photos, no public repo yet. |

## Claim check (every claim on the old site vs. the code)
| Claim | Verdict |
|---|---|
| Python or C++ | True (both judged in the Docker sandbox) |
| Sandboxed judge, no network | True locally. On AWS: not run |
| Hidden tests; contestants see a verdict only | True (`failed_test` is internal) |
| ICPC-style: solved, then penalty = minute + 20 per earlier wrong try | True (ledger tests) |
| Board freeze N minutes before end | True, N comes from the contest record |
| "200 scripted submissions, 60 duplicate messages" | I could not find that exact run again, so the new page uses the numbers I can open: `docs/REHEARSAL.md` (232 submissions, 232 judge calls, 13 duplicate messages ignored, 12 lost confirmations recovered) |
| Timings | Only from `docs/measurements/burst_local.json` (local Docker judge) |

Removed from the brief because the product cannot back it: per-test tick marks (contestants never see per-test results), a "judge offline" state and queue counter (no health or queue endpoint), p95 submit-to-verdict on AWS (not deployed), testimonials.

## Scenes
Intro, Hero, submit., Watch it judge (pinned, scrubbed), Life of a submission (pinned horizontal gallery of real screenshots), Retries are safe, Engineering claims (blueprints, real figures with sources), Macro, fair. (the one light scene), Standings (live API), Footer. Progress rail, scene numbers, corner captions, hide-on-scroll nav. Below 768 px and under reduced motion nothing is pinned.

## Risks
Scroll-scrubbed scenes are the main one; they are plain `position: sticky`, so a failure degrades to a normal page.
