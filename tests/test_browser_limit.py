"""What a contestant SEES when they hit the outstanding-submission limit (real headless Chromium, local). Also saves a screenshot."""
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


def test_contestant_sees_a_clear_message_keeps_their_code_and_can_submit_again_after_a_verdict(stack):
    with pw.sync_playwright() as p:
        b = p.chromium.launch(env={**os.environ, **({"LD_LIBRARY_PATH": LIBS} if os.path.isdir(LIBS) else {})})
        bob = Person(b, stack.url, "bob")
        try:
            stack.paused.set()                                           # judging is busy: submissions stay waiting
            for src in ("AC first", "AC second"):
                bob.submit(src)
                wait_until(lambda: bob.page.input_value("#source") == "", 10, "submission accepted (the form empties itself on success)")
            bob.page.fill("#source", "AC third")
            bob.page.click("#submit")
            wait_until(lambda: text_of(bob.page, "[data-testid=form-error]") is not None, 10, "limit message")
            msg = text_of(bob.page, "[data-testid=form-error]")
            assert "2 submissions waiting to be judged" in msg and "limit is 2 at a time" in msg and "Wait for a verdict" in msg and "Your code is still in the box" in msg
            assert bob.page.input_value("#source") == "AC third"         # the code is still there
            assert not bob.page.is_disabled("#submit")                   # and they can press Submit again (a safe retry)
            os.makedirs("docs/measurements", exist_ok=True)
            bob.page.screenshot(path="docs/measurements/ui_limit_message.png", full_page=True)
            stack.paused.clear()
            wait_until(lambda: not stack.store.outstanding("demo", "bob", consistent=True), 20, "verdicts")
            import time
            time.sleep(2.2)                                              # known window: a retry within 2 s of a refusal can be refused once more (see docs)
            bob.page.click("#submit")                                    # same box, same code, now accepted
            wait_until(lambda: bob.page.input_value("#source") == "", 10, "third submission accepted")
            wait_until(lambda: len([m for m in stack.scan("SUB#") if m["SK"] == "META" and m["status"] == "DONE"]) == 3, 20, "all three judged")
            assert [m["user"] for m in stack.scan("SUB#") if m["SK"] == "META"] == ["bob"] * 3
            assert bob.problems == [], bob.problems
        finally:
            stack.paused.clear()
            bob.ctx.close(); b.close()
