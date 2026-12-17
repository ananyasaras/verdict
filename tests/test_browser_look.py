"""The hero's time-of-day look in real headless Chromium: morning 05:00-11:00, midday 11:00-18:30, night otherwise (the original look), ?time= to pin one."""
import os
from datetime import datetime

import pytest
from test_browser import LIBS
from test_browser_home import page_for
from verdict_svc.devstack import Stack

pw = pytest.importorskip("playwright.sync_api")
pytestmark = [pytest.mark.local_aws, pytest.mark.browser]


@pytest.fixture
def stack(emulators):
    s = Stack(emulators["ddb"], emulators["sqs"], judge="fake", ttl_s=0.3, config_ttl_s=5.0, reject_ttl_s=2.0).start()
    yield s
    s.close()


def launch(p):
    return p.chromium.launch(env={**os.environ, **({"LD_LIBRARY_PATH": LIBS} if os.path.isdir(LIBS) else {})})


def look_of(pg):
    return pg.evaluate("(() => { const h = document.querySelector('.hero'), i = document.querySelector('.hero-photo img'); return [h.dataset.look, i.currentSrc.split('/img/')[1], getComputedStyle(i).filter, document.querySelectorAll('.hero-photo').length]; })()")


def test_pinned_looks_use_their_own_photo_and_only_one_hero_image_is_downloaded(stack):
    want = {"morning": "hero-morning.webp", "midday": "hero-midday.webp", "night": "hero.webp"}
    with pw.sync_playwright() as p:
        b = launch(p)
        try:
            for look, name in want.items():
                ctx = b.new_context(viewport={"width": 1280, "height": 720}); pg = ctx.new_page(); got = []
                pg.on("request", lambda r: got.append(r.url.split("/img/")[1]) if "/img/hero" in r.url else None)
                pg.goto(stack.url + f"/?time={look}"); pg.wait_for_selector(".hero-photo img"); pg.wait_for_load_state("networkidle")
                l, src, flt, n = look_of(pg)
                assert (l, src, n) == (look, name, 1) and got == [name], (look, got)
                assert ("duotone" in flt) == (look == "night") and (flt == "none") == (look != "night")       # the violet duotone only at night
                ctx.close()
            ctx = b.new_context(viewport={"width": 390, "height": 844}); pg = ctx.new_page(); got = []
            pg.on("request", lambda r: got.append(r.url.split("/img/")[1]) if "/img/hero" in r.url else None)
            pg.goto(stack.url + "/?time=midday"); pg.wait_for_load_state("networkidle")
            assert got == ["hero-midday-m.webp"]                                                               # phones get the small file of the same look
        finally:
            b.close()


def test_the_visitors_clock_picks_the_look_at_the_boundaries(stack):
    cases = {"2026-12-17T04:59:00": "night", "2026-12-17T05:00:00": "morning", "2026-12-17T10:59:00": "morning", "2026-12-17T11:00:00": "midday",
             "2026-12-17T18:29:00": "midday", "2026-12-17T18:30:00": "night", "2026-12-17T23:30:00": "night"}
    with pw.sync_playwright() as p:
        b = launch(p)
        try:
            for t, look in cases.items():
                ctx = b.new_context(viewport={"width": 1280, "height": 720}); pg = ctx.new_page()
                pg.clock.install(time=datetime.fromisoformat(t)); pg.goto(stack.url + "/"); pg.wait_for_selector(".hero-photo img")
                assert look_of(pg)[0] == look, (t, look_of(pg))
                ctx.close()
        finally:
            b.close()


def test_polyhedron_is_violet_at_night_amber_in_the_morning_and_light_blue_at_midday(stack):
    with pw.sync_playwright() as p:
        b = launch(p)
        try:
            for look, rgb in {"night": "rgb(124, 92, 255)", "morning": "rgb(240, 166, 74)", "midday": "rgb(191, 224, 255)"}.items():
                ctx, pg, _ = page_for(b, stack.url + f"/?time={look}"); pg.wait_for_timeout(900)
                assert pg.evaluate("getComputedStyle(document.querySelector('.hero .crystal:not(.crystal-judge) .cl')).stroke") == rgb, look
                ctx.close()
        finally:
            b.close()


def test_look_changes_with_a_cross_fade_when_the_clock_passes_a_boundary_and_instantly_with_reduced_motion(stack):
    with pw.sync_playwright() as p:
        b = launch(p)
        try:
            for reduced in ("no-preference", "reduce"):
                ctx = b.new_context(viewport={"width": 1280, "height": 720}, reduced_motion=reduced); pg = ctx.new_page()
                pg.clock.install(time=datetime.fromisoformat("2026-12-17T10:59:55")); pg.goto(stack.url + "/"); pg.wait_for_selector(".hero-photo img")
                assert look_of(pg)[0] == "morning"
                pg.clock.run_for(5_100); pg.wait_for_function("() => document.querySelector('.hero').dataset.look === 'midday'")
                if reduced == "reduce":
                    pg.wait_for_function("() => document.querySelectorAll('.hero-photo').length === 1")                # replaced at once, no overlap
                else:
                    pg.wait_for_selector(".hero-photo.xf.in", state="attached")
                    assert pg.evaluate("document.querySelectorAll('.hero-photo').length") == 2 and pg.evaluate("getComputedStyle(document.querySelector('.hero-photo.xf.in')).transitionDuration") == "1.2s"
                    pg.clock.run_for(1500); pg.wait_for_function("() => document.querySelectorAll('.hero-photo').length === 1")
                assert look_of(pg)[1] == "hero-midday.webp"
                ctx.close()
        finally:
            b.close()
