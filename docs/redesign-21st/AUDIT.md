# Audit (before), 2026-12-17
Before screenshots: `before/` (homepage, sign-in, create account, workspace, history, leaderboard at 1280x720 and 390x844; no phone create-account shot exists).

Weakest visual areas, ranked by impact:
1. **Mid-page pacing.** Nine scenes; "submit.", "Hidden tests. No peeking." (circuit art) and "fair." each carry one sentence, plus "03/09" counters, corner captions and a dot rail. Lots of scrolling for little learning.
2. **Hero hierarchy.** A giant wordmark, then a small headline and a small paragraph, then a floating polyhedron: the eye has no single entry point, and the headline is the weakest thing on the screen.
3. **"Numbers we measured".** Three identical outlined boxes with thin diagrams; the figures are strong, but the source lines and body text are small and crowd the cards.
4. **The finish.** A pale "fair." band, then a dark standings section that is mostly empty when nobody has submitted, then an outline-only footer wordmark. Three different moods in a row.
5. **App pages.** Workspace, history and leaderboard are correct and calm but flat: small verdict badges, a plain table, and a right-hand pane that is empty until the first submission.

## 21st research (browse only; the MCP tools did not load in this session)
All of its components are React + Tailwind (shadcn registry); Verdict is plain JS and CSS with no build step. Installing them would add React, Tailwind and a build, against the earlier "no-build" decision and the 80 KB budget. Reference candidates, each re-creatable in plain CSS: Spotlight Reveal Hero (radial-mask reveal on pointer), Liquid Glass Sign-in (translucent gradient + backdrop blur), Status Badge (variant per status).
