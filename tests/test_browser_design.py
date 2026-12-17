"""Interaction details of the redesigned pages, in real headless Chromium (local, fake judge). Layout facts are also checked by scripts/capture_screens.py."""
import os

import pytest
from test_browser import LIBS, Person, text_of, wait_until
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


def test_leaderboard_notation_is_reachable_by_keyboard_and_touch_and_my_row_is_marked(stack):
    with pw.sync_playwright() as p:
        b = launch(p)
        bob = Person(b, stack.url, "bob")
        try:
            bob.submit("WA first")
            wait_until(lambda: text_of(bob.page, "[data-testid=verdict]") == "WA", 20, "WA")
            bob.page.fill("#source", "AC second"); stack.clock.set(stack.clock() + 3600)
            bob.page.click("#submit")
            wait_until(lambda: text_of(bob.page, "[data-testid=verdict]") == "AC", 20, "AC")
            bob.page.click("button[data-tab=board]")
            wait_until(lambda: bob.page.query_selector("tr[data-user=bob] button.note"), 10, "row")
            assert bob.page.get_attribute("tr[data-user=bob]", "class") == "me" and bob.page.query_selector("tr[data-user=bob] .you")
            cell = bob.page.query_selector("tr[data-user=bob] button.note")
            assert cell.inner_text().startswith("+1 (") and "wrong try" in cell.get_attribute("aria-label")
            assert not bob.page.is_visible(".tip")
            for _ in range(8):                                          # keyboard: Tab until the cell is focused, the tip shows, Escape closes it
                bob.page.keyboard.press("Tab")
                if bob.page.evaluate("document.activeElement.classList.contains('note')"): break
            assert bob.page.is_visible("button.note:focus .tip")
            bob.page.keyboard.press("Escape"); bob.page.click("h2")
            assert not bob.page.is_visible(".tip")
            bob.page.click("tr[data-user=bob] button.note")             # click/tap opens it, a second tap closes it (a touch screen has no hover, so test the state)
            assert bob.page.evaluate("document.querySelector('tr[data-user=bob] button.note').classList.contains('open')")
            assert bob.page.is_visible(".tip")
            bob.page.wait_for_timeout(2600)                              # the 2 s refresh must not close it or drop the focus
            assert bob.page.is_visible(".tip")
            bob.page.click("tr[data-user=bob] button.note"); bob.page.mouse.move(5, 400)    # (a hovering mouse shows it too, so move away)
            assert not bob.page.evaluate("document.querySelector('tr[data-user=bob] button.note').classList.contains('open')")
            assert not bob.page.is_visible(".tip")
            assert bob.problems == [], bob.problems
        finally:
            bob.ctx.close(); b.close()


def test_phone_switch_between_problem_and_code_keeps_the_draft_and_the_cooldown_counts_down(stack):
    stack.store.set_limits("demo", min_interval_s=10)
    with pw.sync_playwright() as p:
        b = launch(p)
        ctx = b.new_context(viewport={"width": 390, "height": 844}, has_touch=True, is_mobile=True)
        page = ctx.new_page(); page.goto(stack.url + "#contest")
        page.wait_for_selector("[data-user=bob]"); page.click("[data-user=bob]")
        page.wait_for_selector("[data-testid=statement]", timeout=10000)
        assert page.is_visible("[data-testid=statement]") and not page.is_visible("#source")      # reading view first
        page.click(".tabs-m button[data-view=code]")
        assert page.is_visible("#source") and not page.is_visible("[data-testid=statement]")
        page.fill("#source", "my half-written draft")
        page.click(".tabs-m button[data-view=read]"); page.click(".tabs-m button[data-view=code]")
        assert page.input_value("#source") == "my half-written draft"
        page.click("#submit")
        wait_until(lambda: "Next submission in" in (text_of(page, "[data-testid=cooldown]") or ""), 10, "cooldown shown")
        n1 = int((text_of(page, "[data-testid=cooldown]") or "0").split()[-2])
        page.wait_for_timeout(2200)
        n2 = int((text_of(page, "[data-testid=cooldown]") or "0").split()[-2])
        assert n2 < n1
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")                # no sideways page scroll
        ctx.close()


def test_invite_only_signup_shows_the_code_field_and_sign_in_needs_no_code(emulators):
    import hashlib
    code = "tangerine-42-quartz"
    s = Stack(emulators["ddb"], emulators["sqs"], judge="fake", demo=False, invite_sha256=hashlib.sha256(code.encode()).hexdigest(), table="inv" + __import__("uuid").uuid4().hex[:8]).start()
    try:
        with pw.sync_playwright() as p:
            b = launch(p)
            ctx = b.new_context(); page = ctx.new_page(); page.goto(s.url + "#contest")
            page.wait_for_selector("[data-testid=login-form]")
            page.click("[data-auth=register]"); page.wait_for_selector("#reg-invite")                                                          # one task per screen: the sign-up tab shows the sign-up form
            assert page.is_visible("#reg-invite") and not page.query_selector("#login-invite") and not page.is_visible("#login-submit")   # only the sign-up form asks
            page.fill("#reg-user", "guest_one"); page.fill("#reg-pass", "a long passphrase 42"); page.fill("#reg-invite", "wrong-code"); page.click("#reg-submit")
            wait_until(lambda: "invite code" in (text_of(page, "[data-testid=register-error]") or ""), 10, "refusal message")
            assert page.is_visible("#reg-invite") and page.input_value("#reg-user") == "guest_one"        # what they typed is still there
            page.fill("#reg-invite", code); page.click("#reg-submit")
            page.wait_for_selector("#enter", timeout=10000)
            ctx.close(); b.close()
    finally:
        s.close()
