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


def page_for(b, url, reduced="no-preference", size=(1440, 900), **kw):
    ctx = b.new_context(viewport={"width": size[0], "height": size[1]}, reduced_motion=reduced, **kw); pg = ctx.new_page(); errs = []
    pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.on("console", lambda m: errs.append(m.text) if m.type == "error" and "401" not in m.text else None)
    pg.goto(url); pg.wait_for_selector(".home")
    return ctx, pg, errs


def until(pg, js, what, timeout=25):
    """Poll a JS expression (the page CSP forbids wait_for_function with a string)."""
    import time
    end = time.time() + timeout
    while time.time() < end:
        if pg.evaluate(js): return
        pg.wait_for_timeout(150)
    raise AssertionError(f"timed out waiting for {what}")


def test_the_recorded_run_plays_as_a_story_and_never_steals_focus_and_open_contest_leads_to_sign_in(stack):
    assert [a["verdict"] for a in RUN["attempts"]] == ["WA", "AC"] and RUN["attempts"][0]["source"].count("+ 1") == 1 and "+ 1" not in RUN["attempts"][1]["source"]
    assert RUN["board_before"]["solved"] == 0 and RUN["board_after"]["solved"] == 1 and RUN["board_after"]["penalty"] == 20
    with pw.sync_playwright() as p:
        b = launch(p); ctx, pg, errs = page_for(b, stack.url + "/")
        try:
            assert " ".join(pg.inner_text("h1").split()) == "Solve a problem. Climb the standings." and pg.locator("h1").count() == 1
            assert pg.evaluate("getComputedStyle(document.querySelector('header#top')).display") == "none"       # the app header is not on the homepage
            assert pg.query_selector("#source") is None and pg.query_selector("[data-testid=login-form]") is None
            assert "Recorded run" in pg.inner_text("[data-testid=recorded-label]")                              # the replay is labelled, always
            pg.focus("a.hlink[href='#how']")                                                                      # keyboard focus somewhere else on the page
            until(pg, "document.querySelector('.hint.on') !== null", "the + 1 to be pointed at")
            assert "marked" in pg.get_attribute(".chg", "class") and "Line 2" in pg.inner_text(".hint")        # 1. the eye is drawn to the extra + 1 first
            assert pg.inner_text(".att-v, .vs-j").strip() in ("Not submitted yet",)                              #    ... before anything is judged
            until(pg, "(document.querySelector('.att-v')||{}).textContent === 'WA'", "Wrong answer")
            assert "wa" in pg.get_attribute(".window", "class").split() and "hidden" in pg.inner_text(".vs-note")  # 2. WA, with the honest note that tests stay hidden
            until(pg, "document.querySelector('.chg.struck') !== null", "the correction")                          # 3. the + 1 is struck, then removed
            until(pg, "document.querySelector('.chg.gone') !== null", "the + 1 removed")
            until(pg, "(document.querySelector('.att-v')||{}).textContent === 'AC'", "Accepted")
            until(pg, "document.querySelector('[data-testid=standing]').textContent.includes('penalty 20')", "the standing to update")   # 4. then the standing moves
            assert pg.evaluate("document.activeElement.getAttribute('href')") == "#how"                          # the animation never moved focus
            pg.click("[data-testid=replay]"); until(pg, "(document.querySelector('.vs-j')||{}).textContent === 'Not submitted yet'", "the replay to restart", 5)
            pg.click("[data-testid=skip]"); assert "penalty 20" in pg.inner_text("[data-testid=standing]") and pg.inner_text(".att-v") == "AC"
            assert errs == []
            pg.click(".hnav a.hopen"); pg.wait_for_selector("[data-testid=login-form]"); assert pg.url.endswith("#contest")
            pg.go_back(); pg.wait_for_selector(".home")
        finally:
            ctx.close(); b.close()


def test_header_is_the_one_home_of_the_actions_and_anchors_land_with_the_heading_visible(stack):
    with pw.sync_playwright() as p:
        b = launch(p); ctx, pg, errs = page_for(b, stack.url + "/")
        try:
            vis = lambda t: pg.evaluate("t => [...document.querySelectorAll('.home a, .home button')].filter(e => e.textContent.trim() === t && e.getClientRects().length).length", t)
            assert vis("Open contest") == 1 and vis("Leaderboard") == 1                                           # exactly one of each, both in the header
            assert pg.evaluate("document.querySelector('.hnav').getBoundingClientRect().height") <= 64
            assert pg.evaluate("document.querySelector('.hnav').getBoundingClientRect().top") == 0                # never clipped at the top edge
            pg.click("a.hlink[href='#how']"); pg.wait_for_timeout(1400)
            top = pg.evaluate("document.getElementById('how-h').getBoundingClientRect().top"); assert 60 <= top < 300     # the heading is fully visible below the sticky header
            assert pg.get_attribute("a.hlink[href='#how']", "aria-current") is not None                          # the active section is shown
            pg.click("a.hlink[href='#judge']"); pg.wait_for_timeout(1400)
            assert pg.evaluate("document.getElementById('judge-window').getBoundingClientRect().top") >= 60
            pg.evaluate("scrollTo(0, 0)"); pg.focus("a.hlink[href='#how']"); pg.keyboard.press("Enter"); pg.wait_for_timeout(1400)     # keyboard: Enter on a link jumps too
            assert 60 <= pg.evaluate("document.getElementById('how-h').getBoundingClientRect().top") < 300
            pg.focus(".hbrand"); pg.keyboard.press("Tab")                                                       # a keyboard user tabbing onto a link sees a 2 px ring
            assert pg.evaluate("[getComputedStyle(document.activeElement).outlineStyle, getComputedStyle(document.activeElement).outlineWidth]") == ["solid", "2px"]
        finally:
            ctx.close(); b.close()


def test_phone_menu_is_accessible_and_touch_targets_are_big_enough(stack):
    with pw.sync_playwright() as p:
        b = launch(p); ctx, pg, errs = page_for(b, stack.url + "/", size=(390, 844), has_touch=True, is_mobile=True)
        try:
            assert pg.evaluate("document.documentElement.scrollWidth <= innerWidth")
            btn = pg.locator(".menu-btn"); assert btn.is_visible() and not pg.locator(".hlinks").is_visible()
            box = btn.bounding_box(); assert box["width"] >= 44 and box["height"] >= 44
            assert pg.evaluate("document.querySelector('.hopen').getBoundingClientRect().height") >= 44
            assert btn.get_attribute("aria-expanded") == "false" and pg.get_attribute("#home-menu", "hidden") is not None
            btn.tap(); assert btn.get_attribute("aria-expanded") == "true" and pg.locator("#home-menu").is_visible()
            assert pg.evaluate("document.activeElement.closest('#home-menu') !== null")                           # focus moves into the menu
            pg.keyboard.press("Escape"); assert btn.get_attribute("aria-expanded") == "false" and pg.evaluate("document.activeElement.className") == "menu-btn"   # Escape closes, focus returns
            btn.tap(); pg.keyboard.press("Shift+Tab")                                                             # the trap: Shift+Tab from the first link wraps inside the menu
            assert pg.evaluate("document.activeElement.closest('#home-menu') !== null || document.activeElement.className === 'menu-btn'")
            pg.locator("#home-menu a[href='#how']").tap(); pg.wait_for_timeout(1400)
            assert btn.get_attribute("aria-expanded") == "false"                                                  # a link tap closes the menu
            assert 60 <= pg.evaluate("document.getElementById('how-h').getBoundingClientRect().top") < 400
            assert pg.evaluate("document.querySelector('#home-menu a[href=\"#leaderboard\"]') !== null")
        finally:
            ctx.close(); b.close()


def test_reduced_motion_shows_the_whole_story_as_text_and_a_diff(stack):
    with pw.sync_playwright() as p:
        b = launch(p); ctx, pg, errs = page_for(b, stack.url + "/", reduced="reduce")
        try:
            pg.wait_for_timeout(600)
            assert pg.query_selector(".diff") is not None and "- print(a + b + 1)" in pg.inner_text(".diff") and "+ print(a + b)" in pg.inner_text(".diff")
            v = pg.inner_text(".static-verdicts"); assert "WA" in v and "Wrong answer" in v and "AC" in v and "Accepted" in v and "penalty 20" in v
            assert "Recorded run" in pg.inner_text("[data-testid=recorded-label]") and pg.query_selector(".sbtn.press") is None
        finally:
            ctx.close(); b.close()


def test_standings_reads_the_real_board_and_signed_in_visitors_still_land_in_the_contest(stack):
    with pw.sync_playwright() as p:
        b = launch(p); ctx, pg, errs = page_for(b, stack.url + "/")
        try:
            pg.evaluate("document.getElementById('standings').scrollIntoView()"); pg.wait_for_timeout(700)
            assert pg.inner_text("[data-testid=home-board-fresh]").strip().startswith("Updated")                 # the freshness label is measured in the browser
            pg.goto(stack.url + "/#contest"); pg.wait_for_selector("[data-testid=demo-identities]"); pg.click("[data-user=bob]")
            pg.wait_for_selector("[data-testid=statement]")
            pg.goto(stack.url + "/"); pg.wait_for_selector("[data-testid=statement]")          # signed in: / resumes the contest
            pg.click(".brand .home-link"); pg.wait_for_selector(".home")                       # the brand returns to the homepage
        finally:
            ctx.close(); b.close()


def test_entry_errors_sit_under_their_field_and_take_focus_and_views_move_focus(stack):
    with pw.sync_playwright() as p:
        b = launch(p); ctx, pg, errs = page_for(b, stack.url + "/")
        try:
            pg.click(".hnav a.hopen"); pg.wait_for_selector("[data-testid=login-form]")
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
