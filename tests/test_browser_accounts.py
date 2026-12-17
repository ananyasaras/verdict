"""Real headless Chromium, REAL sandboxed judge, NORMAL mode (no demo identities): sign up, enter the contest, submit a wrong then a right solution, keep the
code in the editor, revisit each attempt read-only, restart the app and sign back in, and check a second contestant cannot get at the first one's code."""
import os
import re
import uuid

import pytest
from test_browser import LIBS, Person, text_of, wait_until
from verdict_svc.devstack import Stack

pw = pytest.importorskip("playwright.sync_api")
pytestmark = [pytest.mark.local_aws, pytest.mark.browser, pytest.mark.docker]

WRONG = "a, b = map(int, input().split())\nprint(a + b + 1)\n"
RIGHT = "a, b = map(int, input().split())\nprint(a + b)\n"
PASSWORD = "a long passphrase 42"


def make_stack(emulators, table):
    return Stack(emulators["ddb"], emulators["sqs"], judge="container", ttl_s=0.5, demo=False, table=table, contest_id="club",
                 contest_config={"max_outstanding": 2, "min_interval_s": 0}).start()      # interval off here only to keep the test fast; the 10 s rule has its own tests


def register(p, name):
    p.page.wait_for_selector("[data-testid=login-form], [data-testid=register-form]"); (p.page.query_selector("[data-auth=register]") and p.page.click("[data-auth=register]")); p.page.fill("#reg-user", name); p.page.fill("#reg-pass", PASSWORD); p.page.click("#reg-submit")
    p.page.wait_for_selector("#enter")


def sign_in(p, name):
    p.page.fill("#login-user", name); p.page.fill("#login-pass", PASSWORD); p.page.click("#login-submit")
    p.page.wait_for_selector("[data-testid=who]")


def verdict_of(p):
    return text_of(p.page, "[data-testid=verdict]")


def rows(stack, user):
    return sorted((m for m in stack.scan("SUB#") if m["SK"] == "META" and m["user"] == user), key=lambda m: m["submitted_at"])


def test_account_editor_snapshots_restart_and_privacy(emulators):
    table = "e" + uuid.uuid4().hex[:8]
    s = make_stack(emulators, table)
    log = []
    with pw.sync_playwright() as p:
        b = p.chromium.launch(env={**os.environ, **({"LD_LIBRARY_PATH": LIBS} if os.path.isdir(LIBS) else {})})
        try:
            # ---------------------------------------------------------------- landing: no demo identities, two ways in
            me = Person(b, s.url)
            me.page.wait_for_selector("[data-testid=login-form]")
            assert me.page.is_visible("[data-testid=login-form]") and me.page.is_visible("#login-submit") and not me.page.is_visible("#reg-submit")   # one task per screen: sign in first
            me.page.click("[data-auth=register]"); me.page.wait_for_selector("#reg-submit"); assert me.page.is_visible("#reg-submit") and not me.page.is_visible("#login-submit")
            assert me.page.query_selector("[data-testid=demo-identities]") is None and me.page.query_selector("[data-user]") is None
            assert not me.page.is_visible("#devpanel")
            # a bad sign-up is explained, a good one lands on "Enter contest"
            me.page.fill("#reg-user", "newbie_1"); me.page.fill("#reg-pass", "short"); me.page.click("#reg-submit")
            wait_until(lambda: text_of(me.page, "[data-testid=register-error]"), 10, "validation message")
            assert "8 to 128" in text_of(me.page, "[data-testid=register-error]")
            assert me.problems == ["console error: Failed to load resource: the server responded with a status of 400 (Bad Request)"]   # the browser logs the deliberate 400; nothing else
            me.problems.clear()
            register(me, "newbie_1")
            assert "newbie_1" in me.page.inner_text("[data-testid=who]") and "contestant" in me.page.inner_text("[data-testid=who]")
            assert me.page.query_selector("button[data-tab=admin]") is None and "Organizer" not in me.page.inner_text("#nav")
            me.page.click("#enter")
            me.page.wait_for_selector("[data-testid=statement]")
            assert "Print their sum" in me.page.inner_text("[data-testid=statement]")

            # ---------------------------------------------------------------- attempt 1: wrong; the code stays; verdict below it
            me.page.select_option("#lang", "python")
            me.page.fill("#source", WRONG)
            me.page.click("#submit")
            wait_until(lambda: verdict_of(me) == "WA", 60, "Wrong answer")
            assert me.page.input_value("#source") == WRONG and me.page.input_value("#lang") == "python"      # nothing disappeared
            first = rows(s, "newbie_1")[0]["id"]
            head1 = text_of(me.page, "[data-testid=attempt-head]")
            assert first[:8] in head1 and "Python 3" in head1

            # ---------------------------------------------------------------- remove "+ 1" with real keystrokes, submit again
            me.page.click("#source")
            me.page.keyboard.press("Control+End"); me.page.keyboard.press("ArrowUp"); me.page.keyboard.press("End"); me.page.keyboard.press("ArrowLeft")
            for _ in range(4):
                me.page.keyboard.press("Backspace")
            assert me.page.input_value("#source") == RIGHT, repr(me.page.input_value("#source"))
            assert text_of(me.page, "[data-testid=editor-changed]") and first[:8] in text_of(me.page, "[data-testid=editor-changed]")   # the WA above is about attempt 1
            me.page.click("#submit")
            wait_until(lambda: len(rows(s, "newbie_1")) == 2, 20, "second attempt stored")
            second = rows(s, "newbie_1")[1]["id"]
            wait_until(lambda: verdict_of(me) == "AC" and second[:8] in (text_of(me.page, "[data-testid=attempt-head]") or ""), 60, "Accepted for attempt 2")
            assert me.page.input_value("#source") == RIGHT and second != first
            assert text_of(me.page, "[data-testid=editor-changed]") in (None, "")

            # ---------------------------------------------------------------- edit WHILE judging: the edit survives, the verdict says which attempt it is for
            s.paused.set()
            me.page.click("#source"); me.page.keyboard.press("Control+End"); me.page.keyboard.type("# my edit while judging\n")
            edited = me.page.input_value("#source")
            me.page.click("#submit")
            wait_until(lambda: len(rows(s, "newbie_1")) == 3, 20, "third attempt stored")
            third = rows(s, "newbie_1")[2]["id"]
            wait_until(lambda: text_of(me.page, "[data-testid=pending]") is not None, 10, "judging shown")
            me.page.click("#source"); me.page.keyboard.press("Control+End")                  # click back into the editor, as a person would (focus was on the button)
            me.page.keyboard.type("# typed after submit\n")                                  # keep typing while it is being judged
            typed = me.page.input_value("#source")
            assert typed == edited + "# typed after submit\n"
            s.paused.clear()
            wait_until(lambda: verdict_of(me) == "AC" and third[:8] in text_of(me.page, "[data-testid=attempt-head]"), 60, "verdict for attempt 3")
            assert me.page.input_value("#source") == typed                                  # the verdict did not overwrite or reset the editor
            note = text_of(me.page, "[data-testid=editor-changed]")
            assert note and third[:8] in note and "not for the code in the editor" in note

            # ---------------------------------------------------------------- My submissions -> View code (read-only snapshot of the FIRST attempt)
            me.page.click("button[data-tab=mine]")
            me.page.wait_for_selector("[data-testid=mine] tr[data-id]")
            assert len(me.page.query_selector_all("[data-testid=mine] tr[data-id]")) == 3
            me.page.click(f"tr[data-id='{first}'] [data-testid=view-code]")
            me.page.wait_for_selector("[data-testid=snapshot]")
            snap = me.page.input_value("[data-testid=snapshot]")
            assert snap == WRONG and "+ 1" in snap
            assert me.page.get_attribute("[data-testid=snapshot]", "readonly") is not None and not me.page.is_editable("[data-testid=snapshot]")
            assert "Python 3" in me.page.inner_text("[data-testid=code-meta]") and text_of(me.page, "[data-testid=code-verdict]") == "WA"
            me.page.click("#back"); me.page.click("button[data-tab=problem]")                 # back in the editor: the draft is still there
            me.page.wait_for_selector("#source")
            assert me.page.input_value("#source") == typed

            # ---------------------------------------------------------------- leaderboard shows the score (1 solved, 20 penalty for the one wrong try)
            s.cache.invalidate()
            me.page.click("button[data-tab=board]")
            wait_until(lambda: text_of(me.page, "[data-testid=board] tr[data-user=newbie_1] [data-col=solved]") == "1", 15, "board row")
            pen = int(text_of(me.page, "[data-testid=board] tr[data-user=newbie_1] [data-col=penalty]"))
            assert 20 <= pen <= 22, pen

            # ---------------------------------------------------------------- sign out: a copied cookie is dead; landing is back
            cookies = me.ctx.cookies()
            me.page.click("#logout")
            me.page.wait_for_selector("[data-testid=login-form]")
            thief = b.new_context(); thief.add_cookies(cookies); tp = thief.new_page(); tp.goto(s.url + "#contest")
            assert tp.evaluate("fetch('/api/me').then(r => r.status)") == 401
            assert tp.evaluate(f"fetch('/api/submissions/{first}/source').then(r => r.status)") == 401
            thief.close()
            assert me.problems == [], me.problems
            me.ctx.close()

            # ---------------------------------------------------------------- restart the app on the same data, sign back in
            s.close()
            s = make_stack(emulators, table)
            again = Person(b, s.url)
            again.page.wait_for_selector("[data-testid=login-form]")
            again.page.fill("#login-user", "newbie_1"); again.page.fill("#login-pass", "wrong password!!"); again.page.click("#login-submit")
            wait_until(lambda: text_of(again.page, "[data-testid=login-error]"), 10, "wrong password message")
            assert "Wrong username or password" in text_of(again.page, "[data-testid=login-error]")
            sign_in(again, "newbie_1")
            again.page.click("button[data-tab=mine]")
            again.page.wait_for_selector("[data-testid=mine] tr[data-id]")
            assert [r.get_attribute("data-id") for r in again.page.query_selector_all("[data-testid=mine] tr[data-id]")] == [third, second, first]    # newest first, all survived
            again.page.click(f"tr[data-id='{first}'] [data-testid=view-code]")
            again.page.wait_for_selector("[data-testid=snapshot]")
            assert again.page.input_value("[data-testid=snapshot]") == WRONG
            again.page.click("button[data-tab=board]")
            wait_until(lambda: text_of(again.page, "[data-testid=board] tr[data-user=newbie_1] [data-col=solved]") == "1", 15, "standing after restart")
            assert int(text_of(again.page, "[data-testid=board] tr[data-user=newbie_1] [data-col=penalty]")) == pen
            assert again.problems == [], again.problems
            again.ctx.close()

            # ---------------------------------------------------------------- a second contestant
            other = Person(b, s.url)
            register(other, "second_1"); other.page.click("#enter"); other.page.wait_for_selector("[data-testid=statement]")
            r = other.fetch("GET", f"/api/submissions/{first}/source")
            assert r["status"] == 404 and WRONG not in str(r["json"])
            ghost = other.fetch("GET", f"/api/submissions/{uuid.uuid4()}/source")
            assert (r["status"], r["json"]) == (ghost["status"], ghost["json"])                  # not-yours looks exactly like not-there
            assert other.fetch("GET", f"/api/submissions/{first}")["status"] == 404
            other.page.evaluate(f"go('code', '{first}')")                                         # what the page does for "View code"
            wait_until(lambda: text_of(other.page, "[data-testid=code-error]"), 10, "not found message")
            assert other.page.query_selector("[data-testid=snapshot]") is None
            assert other.fetch("GET", "/api/admin/board")["status"] == 403
            assert other.fetch("POST", "/api/admin/unfreeze", {"confirm": "unfreeze"})["status"] == 403
            assert other.page.query_selector("button[data-tab=admin]") is None
            assert other.fetch("GET", "/api/dev/identities")["status"] == 404 and other.fetch("POST", "/api/dev/login", {"user": "olga"})["status"] == 404
            assert [x["user"] for x in s.store.list_organizers("club")] == []
            assert other.problems == [], other.problems
            other.ctx.close()
        finally:
            b.close()
            s.close()
