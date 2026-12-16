"""What a contestant SEES when they hit the outstanding-submission limit (real headless Chromium, local). Also saves a screenshot."""
import os

import pytest
from test_browser import LIBS, Person, text_of, wait_until
from verdict_svc.devstack import Stack

pw = pytest.importorskip("playwright.sync_api")
pytestmark = [pytest.mark.local_aws, pytest.mark.browser]


def mine(stack, user):
    return [m for m in stack.scan("SUB#") if m["SK"] == "META" and m["user"] == user]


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
            for k, src in enumerate(("AC first", "AC second")):
                bob.submit(src)
                wait_until(lambda: len(mine(stack, "bob")) == k + 1, 10, "submission accepted")
                assert bob.page.input_value("#source") == src                 # the editor keeps the code after a successful submit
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
            wait_until(lambda: len(mine(stack, "bob")) == 3, 10, "third submission accepted")
            wait_until(lambda: len([m for m in stack.scan("SUB#") if m["SK"] == "META" and m["status"] == "DONE"]) == 3, 20, "all three judged")
            assert [m["user"] for m in stack.scan("SUB#") if m["SK"] == "META"] == ["bob"] * 3
            assert bob.problems == [], bob.problems
        finally:
            stack.paused.clear()
            bob.ctx.close(); b.close()


# ---- lost confirmation and a busy server, seen by a real browser -------------------------------------------------------------------------
def test_lost_confirmation_keeps_code_and_retry_makes_exactly_one_submission(stack):
    """The server ACCEPTS the submission but the response never reaches the page (route.fetch, then abort). The student sees a clear message with the
    code still in the box; pressing Submit again sends the SAME client_id and ends with exactly one submission."""
    with pw.sync_playwright() as p:
        b = p.chromium.launch(env={**os.environ, **({"LD_LIBRARY_PATH": LIBS} if os.path.isdir(LIBS) else {})})
        al = Person(b, stack.url, "alice")
        try:
            seen = []

            def handler(route):
                req = route.request
                if req.method == "POST" and req.url.endswith("/api/submissions"):
                    seen.append(req.post_data_json["client_id"])
                    if len(seen) == 1:
                        route.fetch()                  # the server really processes it ...
                        route.abort()                  # ... and the answer is lost on the way back
                        return
                route.continue_()
            al.page.route("**/api/submissions", handler)
            al.submit("AC lost-confirmation")
            wait_until(lambda: text_of(al.page, "[data-testid=form-error]") is not None, 10, "message")
            assert "may or may not have arrived" in text_of(al.page, "[data-testid=form-error]")
            assert al.page.input_value("#source") == "AC lost-confirmation"      # code kept
            assert not al.page.is_disabled("#submit")                            # the button works again (it used to stay disabled)
            al.page.click("#submit")
            wait_until(lambda: text_of(al.page, "[data-testid=attempt-head]") is not None, 10, "retry accepted")
            assert al.page.input_value("#source") == "AC lost-confirmation"      # still there after success
            assert len(seen) == 2 and seen[0] == seen[1]                         # same client_id
            wait_until(lambda: any(m["status"] == "DONE" for m in stack.scan("SUB#") if m["SK"] == "META"), 20, "judged")
            assert len([m for m in stack.scan("SUB#") if m["SK"] == "META" and m["user"] == "alice"]) == 1
        finally:
            al.ctx.close(); b.close()


def test_busy_message_is_shown_and_code_is_kept(stack):
    """What the page shows for the server's 503 'busy' answer. The 503 itself comes from the real server in test_throttle_api.py; here it is
    injected so only the PAGE's behaviour is under test."""
    from verdict_svc.http_api import BUSY_MESSAGE
    with pw.sync_playwright() as p:
        b = p.chromium.launch(env={**os.environ, **({"LD_LIBRARY_PATH": LIBS} if os.path.isdir(LIBS) else {})})
        al = Person(b, stack.url, "alice")
        try:
            body = '{"error":"busy","message":"%s","retry_after_s":2}' % BUSY_MESSAGE
            al.page.route("**/api/submissions", lambda r: r.fulfill(status=503, content_type="application/json", body=body) if r.request.method == "POST" else r.continue_())
            al.submit("AC busy")
            wait_until(lambda: text_of(al.page, "[data-testid=form-error]") is not None, 10, "message")
            assert "system is busy" in text_of(al.page, "[data-testid=form-error]")
            assert al.page.input_value("#source") == "AC busy" and not al.page.is_disabled("#submit")
        finally:
            al.ctx.close(); b.close()


def test_editing_after_a_lost_confirmation_makes_a_new_attempt_not_the_old_one(stack):
    """Lost confirmation, then the student CHANGES the code and submits: that is a deliberate new attempt (new id, new code), not a silent
    return of the first submission. Pressing Submit again WITHOUT changing the code still recovers the first one (tested above)."""
    with pw.sync_playwright() as p:
        b = p.chromium.launch(env={**os.environ, **({"LD_LIBRARY_PATH": LIBS} if os.path.isdir(LIBS) else {})})
        al = Person(b, stack.url, "alice")
        try:
            seen = []

            def handler(route):
                req = route.request
                if req.method == "POST" and req.url.endswith("/api/submissions"):
                    seen.append(req.post_data_json["client_id"])
                    if len(seen) == 1:
                        route.fetch(); route.abort(); return
                route.continue_()
            al.page.route("**/api/submissions", handler)
            al.submit("AC version one")
            wait_until(lambda: text_of(al.page, "[data-testid=form-error]") is not None, 10, "message")
            al.page.fill("#source", "AC version two")                           # the student edits, then submits again
            al.page.click("#submit")
            wait_until(lambda: len(mine(stack, "alice")) == 2, 10, "two stored submissions")
            assert len(set(seen)) == 2                                          # a NEW client_id was used
            assert sorted(stack.store.get_source(m["id"]) for m in mine(stack, "alice")) == ["AC version one", "AC version two"]
            assert al.page.input_value("#source") == "AC version two"
        finally:
            al.ctx.close(); b.close()
