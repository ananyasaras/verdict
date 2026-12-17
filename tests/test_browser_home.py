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


def page_for(b, url, reduced="no-preference", size=(1440, 900)):
    ctx = b.new_context(viewport={"width": size[0], "height": size[1]}, reduced_motion=reduced); pg = ctx.new_page(); errs = []
    pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.on("console", lambda m: errs.append(m.text) if m.type == "error" and "401" not in m.text else None)
    pg.goto(url); pg.wait_for_selector(".film")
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
            assert pg.evaluate("document.querySelectorAll('.rail a').length") == 9 and pg.evaluate("document.querySelectorAll('.scene').length") >= 10      # 9 stops on the rail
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


def test_nav_hides_on_the_way_down_and_returns_on_the_way_up_and_the_rail_tracks_progress(stack):
    with pw.sync_playwright() as p:
        b = launch(p); ctx, pg, errs = page_for(b, stack.url + "/")
        try:
            pg.mouse.wheel(0, 900); pg.wait_for_timeout(600); assert "away" in pg.get_attribute(".hnav", "class")
            pg.mouse.wheel(0, -300); pg.wait_for_timeout(600); assert "away" not in pg.get_attribute(".hnav", "class")
            assert float(pg.evaluate("getComputedStyle(document.querySelector('.bar-fill')).getPropertyValue('--p')") or 0) > 0
            assert pg.evaluate("document.querySelectorAll('.rail a[aria-current]').length") <= 1
        finally:
            ctx.close(); b.close()


def test_reduced_motion_shows_every_scene_finished_and_phone_has_no_sideways_scroll(stack):
    with pw.sync_playwright() as p:
        b = launch(p); ctx, pg, errs = page_for(b, stack.url + "/", reduced="reduce")
        try:
            pg.wait_for_timeout(800)
            assert "static" in pg.get_attribute(".film", "class").split() and pg.query_selector(".intro") is None            # nothing pinned, no intro, nothing animates by itself
            assert pg.evaluate("getComputedStyle(document.querySelector('#judge')).height") == pg.evaluate("getComputedStyle(document.querySelector('#judge .stage')).height")
            assert pg.inner_text(".att-v") == "AC" and pg.inner_text("#c-dup") == "13" and pg.inner_text("#c-lost") == "12" and pg.inner_text("#c-sub") == "232"      # finished states, with the rehearsal's figures
            assert pg.locator(".card").count() == 5 and "min" in pg.inner_text("#fair")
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
            pg.click("[data-auth=register]"); assert pg.evaluate("document.activeElement.id") == "reg-user"
            pg.fill("#reg-user", "pat_demo"); pg.fill("#reg-pass", "short"); pg.click("#reg-submit"); pg.wait_for_selector("[data-testid=register-error]:not(:empty)")
            assert pg.evaluate("document.activeElement.id") == "reg-pass" and pg.get_attribute("#reg-pass", "aria-invalid") == "true"      # the field the error is about
            assert pg.evaluate("document.getElementById('reg-pass').nextElementSibling.dataset.testid") == "register-error"             # the message is directly under it
            assert pg.get_attribute("#reg-pass", "aria-describedby") == "register-err"
            pg.fill("#reg-pass", "a long passphrase 42"); assert pg.inner_text("[data-testid=register-error]") == "" and pg.get_attribute("#reg-pass", "aria-invalid") is None   # typing clears it
            pg.click("#reg-submit"); pg.wait_for_selector("#enter"); assert pg.evaluate("document.activeElement.id") == "enter"   # the one thing to do on the next screen
            pg.click("#enter"); pg.wait_for_selector("[data-testid=statement]"); assert [e for e in errs if "400" not in e] == []   # the one 400 is the deliberate bad password
        finally:
            ctx.close(); b.close()
