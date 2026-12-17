# Polish pass: decisions

## Type (audition screenshots in `type-audition/`)
Pairing A: Instrument Serif + Geist + Geist Mono. Pairing B: Bricolage Grotesque + Inter Tight + JetBrains Mono. Both were run in the real homepage behind a temporary `?type=` switch (since removed).
1. B's headline is a heavy grotesque, which is exactly what the feedback called out ("wordmark and headline in the same heavy face"). A's condensed serif looks like a different voice from the UI, so the hero reads as headline first and interface second.
2. A's serif is light, so the code window is the heaviest object near the hero and draws the eye to it. In B the headline outweighs the demo.
3. Geist Mono keeps `+ 1 ( ) : ;` apart at 13 px and in the 32 px key line. JetBrains Mono was the runner-up; the difference in the captures is small, so I kept one fewer family. IBM Plex Mono was only compared as a glyph sample. Commit Mono was not tried.
4. Instrument Serif has one weight, so there is no faux bold anywhere. h1 is `clamp(2.8rem, 5vw, 4.8rem)` at line-height 1, tracking -0.012em, `text-wrap: balance` (no orphan on the 1280 and 390 captures). UI text is 14 px (buttons) to 15 px (body); the code window steps 13 to 32 px.
5. The giant hero wordmark is dropped: the header already shows the brand once. The wordmark is Instrument Serif with a violet colon, a normal glyph, not two squares.
The Impeccable detector lists "overused font" as a warning for Instrument Serif and Geist. I kept them on purpose; this is a taste call and you can veto it.

## Recorded run: beats (ms from when the window is at least half visible; measured in `captures/2026-12-17-homepage-polish.webm`)
0.3 s type line 1, 1.0 s type line 2 (done about 2.2 s) · 3.8 s highlight `+ 1` with a one-line hint (held to 6.0 s so it can be read) · 6.0 s Submit pressed, "Judging…" · 7.6 s Wrong answer, calm colour change, no shake, "The tests stay hidden" · 10.6 s `+ 1` struck through · 11.8 s removed · 13.0 s Submit again · 14.6 s Accepted · 15.9 s standing goes 0 solved → 1 solved, penalty 20 · 17.0 s Replay and Skip return.
The run is about 17 s, typed at human speed, and it never moves keyboard focus (tested).
**Not possible: showing the failing test.** Contestants are never shown which hidden test failed (`services/verdict_svc/views.py:7-8`), so the replay says so instead.
Reduced motion shows the same story as text: a `- print(a + b + 1)` / `+ print(a + b)` diff and both verdicts as a list.

## Removed, and why
- Giant wordmark, second "Open contest", "Leaderboard" repeated in sections, hero CTA: the header holds the one of each (tested).
- Scene counter, dot rail, corner captions, eyebrow labels, footer wordmark fill, macro interlude, edge glow, crystal: they carried no information.
- Pinned scenes and scroll-scrubbing: a normal page now; the recorded run plays on its own once.
- The empty full-height standings section: now a compact panel with a one-line empty state.
- All pill and oval controls, arrow-in-circle button, bordered status chips: one 6 px-radius button system in `style.css`; chips are a dot plus text and carry no border.
- Fonts: Clash Display, Satoshi, JetBrains Mono, Bricolage Grotesque, Inter Tight, IBM Plex Mono, and unused Geist weights.
- One tokens file: `web/tokens.css` (fonts, colours, radii, spacing, type scale).
