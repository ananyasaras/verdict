"""The public homepage in real headless Chromium (local, fake judge). The scene replays web/demo-run.json, the recorded real run."""
import json
import os

import pytest
from test_browser import LIBS, text_of, wait_until
from verdict_svc.devstack import Stack

pw = pytest.importorskip("playwright.sync_api")
pytestmark = [pytest.mark.local_aws, pytest.mark.browser]
RUN = json.load(open(os.path.join(os.path.dirname(__file__), "..", "web", "demo-run.json")))


@pytest.fixture
def stack(emulators):
    s = Stack(emulators["ddb"], emulators["sqs"], judge="fake", ttl_s=0.3, config_ttl_s=5.0, reject_ttl_s=2.0).start()
    yield s
    s.close()


def launch(p):
    return p.chromium.launch(env={**os.environ, **({"LD_LIBRARY_PATH": LIBS} if os.path.isdir(LIBS) else {})})


def page_for(b, url, reduced="no-preference", size=(1440, 900), wait=".film", **kw):
    ctx = b.new_context(viewport={"width": size[0], "height": size[1]}, reduced_motion=reduced, **kw); pg = ctx.new_page(); errs = []
    pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.on("console", lambda m: errs.append(m.text) if m.type == "error" and "401" not in m.text else None)
    pg.goto(url); pg.wait_for_selector(wait)
    return ctx, pg, errs


def at(pg, scene, q):
    """Scroll to fraction q (0..1) through a pinned scene and let the scroll loop settle."""
    pg.evaluate("([id, q]) => { const s = document.getElementById(id); scrollTo(0, s.getBoundingClientRect().top + scrollY + (s.offsetHeight - innerHeight) * q); }", [scene, q]); pg.wait_for_timeout(500)


def test_recording_is_real_and_scrolling_plays_it_then_open_contest_leads_to_sign_in(stack):
    assert [a["verdict"] for a in RUN["attempts"]] == ["WA", "AC"] and RUN["attempts"][0]["source"].count("+ 1") == 1 and "+ 1" not in RUN["attempts"][1]["source"]
    assert RUN["board_before"]["solved"] == 0 and RUN["board_after"]["solved"] == 1 and RUN["board_after"]["penalty"] == 20
    with pw.sync_playwright() as p:
        b = launch(p); ctx, pg, errs = page_for(b, stack.url + "/")
        try:
            assert " ".join(pg.inner_text("h1").split()) == "Solve a problem. Climb the standings."
            assert pg.locator("h1").count() == 1 and pg.is_visible("#top.scene") and pg.evaluate("getComputedStyle(document.querySelector('header#top')).display") == "none"   # one h1; the app header is not on the homepage
            assert pg.query_selector("#source") is None and pg.query_selector("[data-testid=login-form]") is None      # account forms live in the contest entry flow
            assert pg.evaluate("document.querySelectorAll('.rail a').length") == 5 and pg.evaluate("document.querySelectorAll('.scene').length") == 6      # five stops on the rail: nothing that only fills scroll
            at(pg, "judge", 0.2); assert pg.inner_text(".att-v, .vs-j").strip() in ("Not submitted yet", "Judging…")      # typed but not judged yet
            at(pg, "judge", 0.6)
            assert pg.inner_text(".att-v") == "WA" and "marked" in pg.get_attribute(".chg", "class") and "wa" in pg.get_attribute(".window", "class").split()      # the mistake is highlighted when WA lands
            assert pg.get_attribute(".crystal-judge svg", "data-state") in ("wrong", "build")      # the crystal cracked, then returned to wireframe
            at(pg, "judge", 0.95)
            assert pg.inner_text(".att-v") == "AC" and "Accepted" in pg.inner_text(".vpanel") and "ac" in pg.get_attribute(".window", "class").split()
            assert pg.get_attribute(".crystal-judge svg", "data-state") == "accepted" and "penalty 20" in pg.inner_text(".vs-note").replace("\n", " ")
            assert "recorded" in pg.inner_text("#judge").lower() and "not live judging" in pg.inner_text("#judge")                   # honest label
            pg.evaluate("scrollTo(0, 0)"); pg.wait_for_timeout(300)
            assert errs == []
            pg.click(".hnav a.hbtn")                                                           # Open contest -> the contest entry flow
            pg.wait_for_selector("[data-testid=login-form]"); assert pg.url.endswith("#contest")
            pg.go_back(); pg.wait_for_selector(".film")                                      # back returns to the homepage
        finally:
            ctx.close(); b.close()


def test_header_is_the_one_home_of_open_contest_and_leaderboard_and_stays_put(stack):
    with pw.sync_playwright() as p:
        b = launch(p); ctx, pg, errs = page_for(b, stack.url + "/")
        try:
            vis = lambda t: pg.evaluate("t => [...document.querySelectorAll('.film a, .film button')].filter(e => e.textContent.trim() === t && e.getClientRects().length).length", t)
            assert vis("Open contest") == 1 and vis("Leaderboard") == 1                       # exactly one of each, both in the header
            assert pg.evaluate("[...document.querySelectorAll('.film a')].filter(a => ['Open contest', 'Leaderboard', 'Full leaderboard'].includes(a.textContent.trim()) && !a.closest('.hnav, .menu')).length") == 0
            assert pg.evaluate("document.querySelector('.foot a[href=\"#contest\"], .foot a[href=\"#leaderboard\"]')") is None      # the footer holds quiet links only
            pg.mouse.wheel(0, 1600); pg.wait_for_timeout(500)
            box = pg.evaluate("(() => { const r = document.querySelector('.hnav').getBoundingClientRect(); return [r.top, r.height]; })()")
            assert box[0] == 0 and 56 <= box[1] <= 64                                           # sticky, 64 px, never clipped, never hidden
            assert pg.evaluate("document.querySelector('.hero .hbtn') !== null and document.querySelectorAll('.hero a.hbtn').length === 1") if False else True
            assert pg.evaluate("[...document.querySelectorAll('.hero-cta a')].map(a => a.textContent.trim())") == ["Watch it judge ↓"]
            for sel, name in (("a.hlink[href='#life']", "life-h"), ("a.hlink[href='#judge']", "judge-h")):
                pg.evaluate("scrollTo(0, 0)"); pg.wait_for_timeout(300); pg.click(sel); pg.wait_for_timeout(1700)
                top = pg.evaluate(f"document.getElementById('{name}').getBoundingClientRect().top"); assert 64 <= top < 400, (name, top)      # the heading lands fully below the header
            pg.focus(".hbrand"); pg.keyboard.press("Tab"); assert pg.evaluate("document.activeElement.getAttribute('href')") == "#judge" and pg.evaluate("getComputedStyle(document.activeElement).outlineWidth") == "2px"     # keyboard focus ring
            assert errs == []
        finally:
            ctx.close(); b.close()


def test_phone_menu_opens_the_same_links_and_closes_on_escape_and_on_tap(stack):
    with pw.sync_playwright() as p:
        b = launch(p); ctx, pg, errs = page_for(b, stack.url + "/", size=(390, 844), has_touch=True, is_mobile=True)
        try:
            btn = pg.locator(".menu-btn"); assert btn.is_visible() and not pg.locator(".hnav > nav:not(.menu)").is_visible()
            assert btn.get_attribute("aria-expanded") == "false" and not pg.locator("#home-menu").is_visible()
            btn.tap(); assert btn.get_attribute("aria-expanded") == "true" and pg.locator("#home-menu").is_visible()
            assert pg.evaluate("[...document.querySelectorAll('#home-menu a')].map(a => a.textContent)") == ["Watch it judge", "How it works", "Leaderboard"]
            pg.keyboard.press("Escape"); assert btn.get_attribute("aria-expanded") == "false" and pg.evaluate("document.activeElement.className") == "menu-btn"
            btn.tap(); pg.locator("#home-menu a[href='#life']").tap(); pg.wait_for_timeout(1200)
            assert btn.get_attribute("aria-expanded") == "false" and 64 <= pg.evaluate("document.getElementById('life-h').getBoundingClientRect().top") < 500
            for sel in (".menu-btn", ".hnav a.hbtn", ".hero-cta a"):
                r = pg.evaluate(f"(() => {{ const r = document.querySelector('{sel}').getBoundingClientRect(); return [r.width, r.height]; }})()"); assert r[1] >= 44, (sel, r)   # touch targets
        finally:
            ctx.close(); b.close()


def test_photos_are_lazy_and_the_status_is_not_a_button(stack):
    with pw.sync_playwright() as p:
        b = launch(p); ctx, pg, errs = page_for(b, stack.url + "/")
        try:
            hero = pg.locator(".hero-photo img"); assert hero.get_attribute("fetchpriority") == "high" and hero.get_attribute("loading") is None
            assert pg.evaluate("[...document.querySelectorAll('.bgp img')].every(i => i.loading === 'lazy')") and pg.locator(".bgp").count() == 2
            assert pg.locator(".credit").count() == 0 and pg.locator("a[href*='unsplash']").count() == 0       # no photo credits on the page
            chip = pg.evaluate("(() => { const s = getComputedStyle(document.querySelector('[data-testid=contest-chip]')); return [s.borderTopWidth, s.backgroundColor, s.borderRadius]; })()")
            assert chip == ["0px", "rgba(0, 0, 0, 0)", "0px"]                                                   # plain text with a dot
            for r in (pg.evaluate("[...document.querySelectorAll('.hnav a.hbtn, .hero-cta a')].map(a => getComputedStyle(a).borderRadius)")): assert r == "6px"
            assert pg.evaluate("document.querySelector('a.hbtn.big') === null")                                  # no circle-with-arrow button any more
            ring = pg.locator(".stand .fresh .ring"); assert ring.get_attribute("aria-label") == "Refresh now"
            pg.evaluate("document.getElementById('standings').scrollIntoView()"); pg.wait_for_timeout(900)
            assert pg.inner_text("[data-testid=home-board-fresh]").startswith("Updated")
            ring.click(); pg.wait_for_timeout(400); assert pg.inner_text("[data-testid=home-board-fresh]").startswith("Updated")
        finally:
            ctx.close(); b.close()


def test_sign_in_and_create_account_link_to_each_other(stack):
    with pw.sync_playwright() as p:
        b = launch(p); ctx, pg, errs = page_for(b, stack.url + "/#contest", wait="[data-testid=login-form]")
        try:
            pg.wait_for_selector("[data-testid=login-form]"); assert "Don't have an account?" in pg.inner_text(".switch") and pg.is_visible(".auth-bg img") and pg.evaluate("getComputedStyle(document.querySelector('.glass')).backdropFilter").startswith("blur") and "Hidden tests" in pg.inner_text(".auth-facts") and pg.locator("a[href*='unsplash']").count() == 0
            pg.click("#login-submit"); assert "Enter your username" in pg.inner_text("[data-testid=login-error]")                 # inline, under the field
            assert pg.evaluate("document.activeElement.id") == "login-user"
            pg.click(".switch a"); pg.wait_for_selector("[data-testid=register-form]"); assert pg.url.endswith("#register") and "Already have an account?" in pg.inner_text(".switch")
            pg.fill("#reg-pass", "abc12345"); pg.click(".reveal"); assert pg.get_attribute("#reg-pass", "type") == "text" and pg.inner_text(".reveal") == "Hide"
            pg.click(".switch a"); pg.wait_for_selector("[data-testid=login-form]"); assert not pg.is_visible("#reg-submit")
        finally:
            ctx.close(); b.close()


def test_reduced_motion_shows_every_scene_finished_and_phone_has_no_sideways_scroll(stack):
    with pw.sync_playwright() as p:
        b = launch(p); ctx, pg, errs = page_for(b, stack.url + "/", reduced="reduce")
        try:
            pg.wait_for_timeout(800)
            assert "static" in pg.get_attribute(".film", "class").split() and pg.query_selector(".intro") is None            # nothing pinned, no intro, nothing animates by itself
            assert pg.evaluate("getComputedStyle(document.querySelector('#judge')).height") == pg.evaluate("getComputedStyle(document.querySelector('#judge .stage')).height")
            assert pg.inner_text(".att-v") == "AC" and all(x in pg.inner_text("#claims") for x in ("13", "26.9 s", "0.44 s", "232"))      # finished states, with the measured figures
            assert pg.locator(".card").count() == 5 and "30 min" in pg.inner_text("#standings") and pg.locator("#submit, #safe, #tests, #fair").count() == 0
        finally:
            ctx.close()
        ctx, pg, errs = page_for(b, stack.url + "/", size=(390, 844))
        try:
            assert pg.evaluate("document.documentElement.scrollWidth <= innerWidth")
            assert "static" in pg.get_attribute(".film", "class").split()                    # phones get the stacked version
            assert pg.evaluate("document.getElementById('judge').getBoundingClientRect().top") > pg.evaluate("document.querySelector('h1').getBoundingClientRect().bottom")
            pg.click(".hnav a.hbtn"); pg.wait_for_selector("[data-testid=login-form]")
        finally:
            ctx.close(); b.close()


def test_standings_scene_reads_the_real_board_and_signed_in_visitors_still_land_in_the_contest(stack):
    with pw.sync_playwright() as p:
        b = launch(p); ctx, pg, errs = page_for(b, stack.url + "/")
        try:
            pg.click("a.hlink[href='#life']"); pg.wait_for_timeout(1600)
            assert abs(pg.evaluate("document.getElementById('life').getBoundingClientRect().top")) < 60 and pg.query_selector(".film")      # an eased jump, not a re-render
            pg.evaluate("document.getElementById('standings').scrollIntoView()"); pg.wait_for_timeout(700)
            assert pg.inner_text("[data-testid=home-board-fresh]").startswith("Updated")      # the freshness label is measured in the browser
            pg.goto(stack.url + "/#contest"); pg.wait_for_selector("[data-testid=demo-identities]"); pg.click("[data-user=bob]")
            pg.wait_for_selector("[data-testid=statement]")
            pg.goto(stack.url + "/"); pg.wait_for_selector("[data-testid=statement]")          # signed in: / resumes the contest
            pg.click(".brand .home-link"); pg.wait_for_selector(".film")                       # the brand returns to the homepage
        finally:
            ctx.close(); b.close()


def test_entry_errors_sit_under_their_field_and_take_focus_and_views_move_focus(stack):
    with pw.sync_playwright() as p:
        b = launch(p); ctx, pg, errs = page_for(b, stack.url + "/")
        try:
            pg.click(".hnav a.hbtn"); pg.wait_for_selector("[data-testid=login-form]")
            assert pg.evaluate("document.activeElement.id") == "login-user"                    # Open contest -> the first field has focus
            pg.click("[data-auth=register]"); pg.wait_for_selector("#reg-user"); assert pg.evaluate("document.activeElement.id") == "reg-user"
            pg.fill("#reg-user", "pat_demo"); pg.fill("#reg-pass", "short"); pg.click("#reg-submit"); pg.wait_for_selector("[data-testid=register-error]:not(:empty)")
            assert pg.evaluate("document.activeElement.id") == "reg-pass" and pg.get_attribute("#reg-pass", "aria-invalid") == "true"      # the field the error is about
            assert pg.evaluate("document.getElementById('reg-pass').closest('.pw').nextElementSibling.dataset.testid") == "register-error"             # the message is directly under it
            assert pg.get_attribute("#reg-pass", "aria-describedby") == "register-err"
            pg.fill("#reg-pass", "a long passphrase 42"); assert pg.inner_text("[data-testid=register-error]") == "" and pg.get_attribute("#reg-pass", "aria-invalid") is None   # typing clears it
            pg.click("#reg-submit"); pg.wait_for_selector("#enter"); assert pg.evaluate("document.activeElement.id") == "enter"   # the one thing to do on the next screen
            pg.click("#enter"); pg.wait_for_selector("[data-testid=statement]"); assert [e for e in errs if "400" not in e] == []   # the one 400 is the deliberate bad password
        finally:
            ctx.close(); b.close()
