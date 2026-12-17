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
    pg.goto(url); pg.wait_for_selector(".scene")
    if reduced == "no-preference": pg.evaluate("document.querySelector('.scene').scrollIntoView({block: 'center'})")      # the replay starts when the scene is on screen
    return ctx, pg, errs


def test_recording_is_real_and_the_scene_replays_it_then_open_contest_leads_to_sign_in(stack):
    assert [a["verdict"] for a in RUN["attempts"]] == ["WA", "AC"] and RUN["attempts"][0]["source"].count("+ 1") == 1 and "+ 1" not in RUN["attempts"][1]["source"]
    assert RUN["board_before"]["solved"] == 0 and RUN["board_after"]["solved"] == 1 and RUN["board_after"]["penalty"] == 20
    with pw.sync_playwright() as p:
        b = launch(p); ctx, pg, errs = page_for(b, stack.url + "/")
        try:
            assert " ".join(pg.inner_text("h1").split()) == "Solve a problem. Climb the standings."
            assert pg.is_visible("#top") is False                                          # the app header is not on the homepage
            assert pg.query_selector("#source") is None and pg.query_selector("[data-testid=login-form]") is None   # account forms live in the contest entry flow
            pg.wait_for_selector('.scene[data-step="2"]', timeout=8000)
            assert pg.inner_text(".att-v") == "WA" and "chg marked" in pg.get_attribute(".chg", "class")          # the mistake is highlighted when WA lands
            assert "+ 1" in pg.inner_text("pre.code")
            pg.wait_for_selector('.scene[data-step="6"]', timeout=10000)
            assert "+ 1" not in pg.evaluate("document.querySelector('pre.code').innerText.replace(document.querySelector('.chg').innerText, '')") or pg.evaluate("getComputedStyle(document.querySelector('.chg')).opacity") == "0"
            assert pg.inner_text(".att-v") == "AC" and "Accepted" in pg.inner_text(".vstage")
            detail = pg.inner_text("#run"); assert "WA" in detail and "AC" in detail and "print(a + b + 1)" in detail and "+1 (0)" in detail and "20" in detail   # timings, attempts and standings live in the detail section
            pg.click("[data-testid=replay]"); pg.wait_for_selector('.scene[data-step="0"]', timeout=3000)   # replay restarts from the first attempt
            pg.wait_for_selector('.scene[data-step="1"]', timeout=3000); pg.click("[data-testid=pause]"); step = pg.get_attribute(".scene", "data-step")
            pg.wait_for_timeout(2600); assert pg.get_attribute(".scene", "data-step") == step and pg.inner_text("[data-testid=pause]") == "Play"   # paused: nothing advances
            pg.click("[data-testid=skip]"); assert pg.get_attribute(".scene", "data-step") == "6"                # skip to the result
            pg.click("[data-testid=replay]"); pg.wait_for_selector('.scene[data-step="0"]', timeout=3000)
            pg.wait_for_selector('.scene[data-step="6"]', timeout=10000)
            assert errs == []
            pg.click(".hnav a.hbtn")                                                           # Open contest -> the contest entry flow
            pg.wait_for_selector("[data-testid=login-form]"); assert pg.url.endswith("#contest")
            pg.go_back(); pg.wait_for_selector(".scene")                                     # back returns to the homepage
        finally:
            ctx.close(); b.close()


def test_reduced_motion_shows_the_whole_story_at_once_and_phone_has_no_sideways_scroll(stack):
    with pw.sync_playwright() as p:
        b = launch(p); ctx, pg, errs = page_for(b, stack.url + "/", reduced="reduce")
        try:
            pg.wait_for_timeout(1500)
            assert pg.get_attribute(".scene", "data-step") == "static"                       # nothing animates by itself
            assert "struck" in pg.get_attribute(".chg", "class") and pg.inner_text(".chg").strip() == "+ 1"       # removed text stays visible, struck through
            assert "AC" in pg.inner_text(".vstage") and "WA" in pg.inner_text("#run")
        finally:
            ctx.close()
        ctx, pg, errs = page_for(b, stack.url + "/", size=(390, 844))
        try:
            assert pg.evaluate("document.documentElement.scrollWidth <= innerWidth")
            assert pg.evaluate("document.querySelector('.scene').getBoundingClientRect().top") > pg.evaluate("document.querySelector('h1').getBoundingClientRect().bottom")   # the visual sits below the headline
            pg.click(".hnav a.hbtn"); pg.wait_for_selector("[data-testid=login-form]")
        finally:
            ctx.close(); b.close()


def test_signed_in_visitors_still_land_in_the_contest_and_how_judging_works_scrolls_in_page(stack):
    with pw.sync_playwright() as p:
        b = launch(p); ctx, pg, errs = page_for(b, stack.url + "/")
        try:
            pg.click("a.hlink[href='#how']"); pg.wait_for_timeout(300)
            assert pg.evaluate("document.getElementById('how').getBoundingClientRect().top") < 200 and pg.query_selector(".scene")   # scrolled, not re-rendered
            pg.goto(stack.url + "/#contest"); pg.wait_for_selector("[data-testid=demo-identities]"); pg.click("[data-user=bob]")
            pg.wait_for_selector("[data-testid=statement]")
            pg.goto(stack.url + "/"); pg.wait_for_selector("[data-testid=statement]")          # signed in: / resumes the contest
            pg.click(".brand .home-link"); pg.wait_for_selector(".scene")                      # the brand returns to the homepage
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
