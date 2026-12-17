> **Polish pass 2026-12-17.** Headline "Solve a problem. Climb the standings."; the hero replay is paced 0 / 1.8 / 3.1 / 5.5 / 6.8 / 8.0 / 8.9 s (read the line, hold Wrong answer 2.4 s, remove + 1, Accepted, then the score counts up); one slow wash drift on entry (8 s, transform and opacity only) and a single rise of the heading and scene (nav and Open contest are not animated); the controls sit under the scene and the standings left the hero; sign-in carries a short pastel wash behind the heading only; errors sit under their field and take focus; a verdict that lands off-screen is scrolled into view without moving focus. Motion note: I could not play the Dribbble shot's motion (only still images were retrievable), so the entrance and drift are my interpretation of a soft, one-time settle.

> **Update 2026-12-16 (supersedes the dark "judge's console" direction below, and the earlier FlowForge and no-gradient instructions).** Primary reference: Cogni:wave by Phenomenon Studio (Dribbble shot 22786757; I opened the real images: the laptop mockup, the dark/white section cards and the overview). What was borrowed, and why: a light full-width canvas with a soft wash (here ice blue, peach, lavender as CSS gradients, hero only); a plain black wordmark top-left, quiet centred links, one compact dark button at the right; a light-weight grotesk headline (Geist 300, self-hosted, SIL OFL, replacing IBM Plex); one distinct image in the hero (a close-up of `print(a + b + 1)` losing its `+ 1`, WA to AC, from the real recorded run); a tilted chip and an offset hairline frame echoing the reference's glass frame and "Ready to help" chip; white content area below. Not copied: the 3D hand/flower imagery, the studio's colours or wordmark. The app screens use the same type, pill controls and spacing on white, with the editor kept near-black for contrast and the verdict beside the code at 1181 px and wider. Details below that still mention orange, IBM Plex or a dark page are historical.

# DESIGN

Direction: **a judge's console.** Verdict is a tool people use under a clock, so it is quiet, dense where they work, and loud only where the outcome changes. The homepage is the one expressive place: the replay of `print(a + b + 1)` going from Wrong Answer to Accepted is the memorable thing; everything around it stays disciplined. No decorative cards, no stock hero copy, no motion while someone is typing.

## Colour (CSS variables in `web/style.css`)
| Role | Name | Value | Used for |
|---|---|---|---|
| Canvas | `--bg` | #101215 | page, editor well |
| Surface | `--panel` | #171a1e | panes, table, forms |
| Raised | `--raised` | #20242a | buttons, select, tooltips |
| Hairline | `--line` | #2b3037 | every border (1px; borders, not shadows, separate surfaces) |
| Text / muted | `--fg` / `--muted` | #eceef0 / #9ba4ae | body / labels (both pass 4.5:1 on the surfaces) |
| Accent | `--accent` | #f28c4e (ink #17130f) | the ONE primary action per view and "you are here" |
| Verdict | `--ok` `--bad` `--warn` | #5fd38d `#ff7b72` #e6b84a | verdicts only, always with a glyph and the letters (check AC, cross WA, hourglass TLE/MLE); never colour alone |
| Info / focus | `--info` | #8cb4ff | links, focus ring, "judging" |

## Type (self-hosted IBM Plex, SIL OFL: `web/fonts/`)
- **IBM Plex Sans** 400/600 for interface and headings; **IBM Plex Mono** 400/600 for code, verdict codes, ids, numbers in tables (tabular).
- Scale: homepage headline clamp(2.4rem, 5.8vw, 5.4rem) at 600, tracking -0.035em, line-height 1.03; section heading 1.9-3rem; app h1 1.6rem, h2 1.15rem; body 15px/1.55; code 14px/1.55 in the editor, up to 27px in the homepage scene; labels 0.85rem. Line length under 70ch.

## Layout and spacing
- 4px base: 4 / 8 / 12 / 16 / 24 / 32. Radii: 6px controls, 8px panes, 14px for the homepage product frame and floating nav.
- Homepage: a floating centered nav (mark, two links, one orange button), a left-aligned headline, the two actions with the one-line product description beside them, then the replay across the lower half of the first screen. It fits above the fold at 1280x720 and 1440x900. Below: one section, How judging works, four steps with real figures.
- Workspace: two panes filling the window on a laptop (problem 4fr, editor 8fr). The editor takes all remaining height; the verdict strip has a fixed height so a verdict never moves the editor. Example, language, Submit, cooldown and the latest verdict are visible together at 1280x720.
- Entry (sign in / create account): one centered column, max 440px, with a two-tab switch; one form visible at a time, one primary button.
- Tables (history, leaderboard): hairline rows, numbers right-aligned in Plex Mono, my row tinted and labelled "you". On phones history becomes stacked rows (verdict and time on top, language and View code below); the leaderboard keeps its columns and scrolls inside its own container only if it must.

## Components
- Buttons: primary (accent fill), default (raised fill + hairline), text link (info colour, underlined). Heights 34px (36px inputs). Hover brightens, press scales to .97, disabled looks disabled AND says why ("Submit in 8 s").
- Tabs: real `role=tablist` with arrow-key movement, segmented look (component.gallery Tabs and Segmented control).
- Inputs: raised fill, hairline border, focus = 2px info ring; label above, hint below, error below with `role=alert`.
- Verdict badge: glyph + code + words, soft fill (15% tint of its colour) in tables, large and plain in the verdict strip.
- Scene (homepage): editor pane with the code, verdict ladder (Attempt 1, Attempt 2), a one-row leaderboard.
- Leaderboard cell notation with an accessible tooltip (hover, keyboard focus, tap), positioned with `position:fixed` so no table clips it.

## Responsive behaviour
- 900px and below: one pane at a time in the workspace (Problem | Code tabs; the draft and cursor are kept; the example collapses above the editor). Homepage scene stacks: code, then verdicts, then the board row. Header becomes brand + account with the nav on its own row. Tap targets at least 34px.
- 560px and below: homepage nav keeps only the orange Open contest button.

## Motion
- Only two places move: (1) the homepage replay (about 6.3 s, once on load, then Replay / Pause / Skip to result); (2) press feedback on buttons and the 0.5 s collapse of the removed `+ 1`. Numbers in the scene row count up (0 to 20) over 0.6 s.
- `prefers-reduced-motion`: no autoplay and no transitions; the scene shows the finished story with `+ 1` struck through and every verdict visible; Replay becomes "Replay without animation".
- Nothing animates in the workspace while typing. The only moving element there is the "Judging…" spinner, which stops under reduced motion.

## References that informed choices (opened and read on 2026-12-16 unless marked)
- Surface ladder, hairline borders, soft-fill status badges, input height and radius, comparison table collapsing to stacked cards on mobile: [DESIGN.md catalogue, Raycast file](https://getdesign.md/raycast/design-md); file structure (tokens, Overview, Colors, Typography, Layout, Components, Do's and Don'ts, Responsive, Known gaps) used for this file.
- One accent per view, product screenshot in a framed container with hairline border, mono reserved for ids: [Refero, Linear](https://styles.refero.design/style/90ce5883-bb24-4466-93f7-801cd617b0d1) and [Refero, Raycast](https://styles.refero.design/style/3b6a17f0-3bdf-418c-a95e-0b89e5a8b2f8).
- Tabs anatomy and ARIA (`tablist`, `tab`, `tabpanel`, `aria-selected`, visible focus): [Component Gallery: Tabs](https://component.gallery/components/tabs/); the sign-in/create-account switch as a segmented control: [Segmented control](https://component.gallery/components/segmented-control/); tables: [Table](https://component.gallery/components/table/).
- Form anatomy (label, control, hint, error right after the control, `aria-invalid`, vertical orientation): [shadcn/ui Field](https://ui.shadcn.com/docs/components/base/field); right-aligned numeric column: [shadcn/ui Table](https://ui.shadcn.com/docs/components/base/table).
- Replay pacing: steps about 800 ms apart and about 60 ms per typed character from [Magic UI Terminal](https://magicui.design/docs/components/terminal); count-up from a start value: [Magic UI Number Ticker](https://magicui.design/docs/components/number-ticker); label-based timeline with play, pause, restart, seek: [Anime.js timeline](https://animejs.com/documentation/timeline) (the idea, not the library: the scene is about 60 lines of plain JS and the library would add 14 KB for nothing).
- Per-word fade-in as a possible headline reveal: [Aceternity Text Generate Effect](https://ui.aceternity.com/components/text-generate-effect). Not used: the headline must be readable instantly.
- Sign-in structure (one email-style field, one button, centred column): [21st.dev Magic Link Sign In](https://21st.dev/@shadcn/components/auth-6); table structure: [21st.dev paginated table (MIT)](https://21st.dev/@originui/components/table/paginated-table-made-with-tan-stack-table).
- Dark developer-tool landing pages worth studying (names read from the gallery, thumbnails not viewable as text): [Minimal Gallery: Warp](https://minimal.gallery/warp-dev/).
- Fonts: [IBM Plex](https://github.com/IBM/plex) (SIL OFL 1.1), self-hosted from the fontsource build.

## Resources I could not inspect or did not use
- **Could not open**: Motion Primitives (HTTP 403) and Uiverse (HTTP 403); Kage, Jiro, VibePrompt, AppShot Gallery, mapcn, Liquid Glass, Kitbitz, 3dicons, Kinetics and MicroKit UI (I had no verified URL and did not guess one).
- **Out of scope by role**: mapcn (maps), Kitbitz (illustration) and 3dicons (3D icons) add nothing to a code-and-verdict product; Liquid Glass is a translucency effect that lowers text contrast, which is the wrong trade on a code editor; none is used.
- Magic UI, Aceternity UI, 21st.dev and shadcn/ui components are React/Tailwind; I took their decisions, not their code, because this app has no framework or build step.

## Direction 3: "verdict:" sheets (2026-12-17)
Source: the user's design brief, used for style only (not its stack, brand, hosting or judge).
- Grey canvas (#e9e9eb); large rounded sheets (28-32 px). Light sheets: cream / white / lavender gradient. Dark sheets: #161616 with #222 inner cards.
- One accent, lavender #a78bda (fills, dark ink on it); #6b49b8 for text on light, #8e6fd0 for the big wordmark. Verdict colours are a separate muted set and always carry an icon and letters.
- Geist and Geist Mono (self-hosted). Wordmark `verdict:` with the colon in the accent colour; hairline circuit-trace dividers; small uppercase eyebrows.
- Hero: huge wordmark, the headline, an original SVG icosahedron (crystal.js; drifts and leans toward the pointer; static on phones and under reduced motion).
- Inside the app: flat and calm. Statement on a light sheet, editor on a dark sheet with the verdict BESIDE the code, standings on a dark sheet.
- Honest data only: the timeline shows Received / Judging / Judged from stored records (`submitted_at`, `judged_at`); the board shows "Updated N s ago" measured in the browser, and "Reconnecting..." while keeping the last good board. No queue position, no "By the numbers", no placeholders. Unsupported ideas live in a private, uncommitted backlog.

## Direction 4: "a product film you scroll through" (2026-12-17)
Ultraviolet ink (#07060c / #0e0c16 / #171422), one violet accent, Clash Display + Satoshi + JetBrains Mono, film grain, a signature glow that shifts per scene. Landing page = 9 scenes with sticky stages scrubbed by scroll (plain JS, native scrolling), a progress rail, corner captions, one light scene ("fair."), and one recurring object, the crystal, with five states (build, judging, accepted, wrong, asleep). App pages use the same tokens with small radii and no effects. Deviations from the brief (no React/GSAP/three.js, no stock photos, no Lighthouse numbers) and the claim check are in docs/redesign/PLAN.md; measured figures are in docs/redesign/RESULTS.md.
