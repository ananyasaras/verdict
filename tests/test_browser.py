"""M5 ACCEPTANCE (local): the 11:29 / 11:31 freeze scenario driven through a REAL browser (headless Chromium via Playwright) against the real
local server, the real sandboxed judge in Docker, DynamoDB Local and ElasticMQ. Separate browser contexts = separate cookie jars = separate people.
Contest 09:00-12:00, freeze 11:30. Contest time is simulated (set through the dev panel buttons in the page)."""
import os
import time

import pytest
from boardlib import board_table, independent_standings
from verdict_svc.devstack import END, Stack, at

pytestmark = [pytest.mark.docker, pytest.mark.local_aws, pytest.mark.browser]
pw = pytest.importorskip("playwright.sync_api")

LIBS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "build", "browser-libs", "root", "usr", "lib", "x86_64-linux-gnu")
AC = "import sys\na, b = map(int, sys.stdin.read().split())\nprint(a + b)\n"
WA = "print(0)\n"
XSS_CE = "#error <img src=x onerror=alert(1)> do not render me\nint main(){}\n"


@pytest.fixture(scope="module")
def stack(emulators):
    s = Stack(emulators["ddb"], emulators["sqs"], judge="container", ttl_s=5.0).start()
    yield s
    s.close()


@pytest.fixture(scope="module")
def browser():
    with pw.sync_playwright() as p:
        env = {**os.environ, **({"LD_LIBRARY_PATH": LIBS} if os.path.isdir(LIBS) else {})}
        b = p.chromium.launch(env=env)
        yield b
        b.close()


class Person:
    """One browser context (own cookies/storage) with one page. Fails the test on any alert() or console error from the page."""
    def __init__(self, browser, url, user=None):
        self.ctx = browser.new_context()
        self.page = self.ctx.new_page()
        self.problems = []
        self.page.on("dialog", lambda d: (self.problems.append(f"dialog: {d.message}"), d.dismiss()))
        self.page.on("pageerror", lambda e: self.problems.append(f"pageerror: {e}"))
        self.page.on("console", lambda m: self.problems.append(f"console error: {m.text}") if m.type == "error" and "401" not in m.text and "404" not in m.text and "403" not in m.text and "429" not in m.text else None)
        self.url = url
        self.page.goto(url if "#" in url else url + "#contest")      # '/' alone is the public homepage; the contest and its sign-in form live at /#contest
        if user:
            self.page.click(f"[data-user={user}]")
            self.page.wait_for_selector("[data-testid=who]")

    def submit(self, source, lang="python"):
        self.page.select_option("#lang", lang)
        self.page.fill("#source", source)
        self.page.click("#submit")

    def fetch(self, method, path, body=None):
        """A request made BY THIS PERSON'S BROWSER (their cookies, same origin), like page script or the address bar would."""
        return self.page.evaluate("""async ([m, p, b]) => {
            const o = {method: m, headers: {"X-Verdict": "1"}, credentials: "same-origin"};
            if (b) { o.headers["Content-Type"] = "application/json"; o.body = JSON.stringify(b); }
            const r = await fetch(p, o); let j = null; try { j = await r.json(); } catch (e) {}
            return {status: r.status, json: j, cache: r.headers.get("cache-control")};
        }""", [method, path, body])

    def board_cell(self, user, col="solved"):
        return self.page.inner_text(f"[data-testid=board] tr[data-user={user}] [data-col={col}]")

    def open_tab(self, name):
        self.page.click(f"nav [data-tab={name}]")


def wait_until(fn, timeout=30.0, what="condition"):
    """Poll from Python. We do NOT use page.wait_for_function: it evals a string in the page, which the site's CSP (no unsafe-eval) forbids,
    and the test must not weaken the CSP (no bypass_csp)."""
    end, last = time.time() + timeout, None
    while time.time() < end:
        try:
            if fn():
                return
        except Exception as e:                      # element not there yet
            last = e
        time.sleep(0.1)
    raise AssertionError(f"timed out waiting for {what} ({last})")


def text_of(page, sel):
    loc = page.locator(sel)
    return loc.first.inner_text(timeout=1000) if loc.count() else None


def set_clock(person, label):
    person.page.click(f"[data-clock='{label}']")
    wait_until(lambda: label in (text_of(person.page, "[data-testid=devclock]") or ""), 10, f"clock {label}")


def test_freeze_scenario_in_a_real_browser(stack, browser):
    url = stack.url
    alice, bob, carol = Person(browser, url, "alice"), Person(browser, url, "bob"), Person(browser, url, "carol")
    olga, public = Person(browser, url, "olga"), Person(browser, url)
    people = [alice, bob, carol, olga, public]
    try:
        # ---- 0. the form states the published limit and refuses an over-limit paste before any request is made ----
        assert "64.0 KB" in bob.page.inner_text("[data-testid=count]") or "KB of 64.0 KB" in bob.page.inner_text("[data-testid=count]")
        bob.page.fill("#source", "a" * (64 * 1024 + 1))
        assert bob.page.is_disabled("#submit")
        assert "limit is 64.0 KB" in bob.page.inner_text("[data-testid=too-large]")
        bob.page.fill("#source", "")
        assert "Paste" in (bob.page.get_attribute("#source", "placeholder") or "Paste")

        # ---- 1. 10:00 Alice's first try is wrong ----
        alice.submit(WA)
        alice.page.wait_for_selector("[data-testid=verdict]", timeout=60000)
        assert alice.page.inner_text("[data-testid=verdict]") == "WA"

        # ---- 2. a compile error whose message contains HTML is shown as text, never as markup, and is not scored ----
        carol.submit(XSS_CE, "cpp")
        carol.page.wait_for_selector("[data-testid=detail]", timeout=60000)
        assert carol.page.inner_text("[data-testid=verdict]") == "CE"
        assert "<img src=x" in carol.page.inner_text("[data-testid=detail]")
        assert carol.page.locator("main img").count() == 0

        # ---- 3. THE EXAMPLE. 11:29: Alice submits a correct solution; judging is held until the clock reads 11:31 ----
        set_clock(alice, "11:29")
        stack.paused.set()
        alice.submit(AC)
        alice.page.wait_for_selector("[data-testid=pending]")
        set_clock(alice, "11:31")
        stack.paused.clear()
        wait_until(lambda: text_of(alice.page, "[data-testid=verdict]") == "AC", 60, "Alice AC")
        sid_alice = alice.page.get_attribute("[data-testid=verdict] >> xpath=ancestor::div[@data-id]", "data-id")
        meta = stack.store.get_meta(sid_alice)
        assert meta["submitted_at"] == at(11, 29) and meta["judged_at"] == at(11, 31)          # submitted 11:29, judged 11:31

        # Anyone looking at the public leaderboard sees it count (149 min + 20 for the earlier wrong try)
        public.open_tab("board")
        public.page.wait_for_selector("[data-testid=board]")
        wait_until(lambda: public.board_cell("alice") == "1", 20, "Alice on public board")
        assert public.board_cell("alice", "penalty") == "169"
        assert "frozen" in public.page.inner_text("[data-testid=frozen-banner]").lower()

        # ---- 4. 11:31: Bob submits a correct solution inside the freeze ----
        bob.submit(AC)
        wait_until(lambda: text_of(bob.page, "[data-testid=verdict]") == "AC", 60, "Bob AC")
        sid_bob = bob.page.get_attribute("[data-testid=verdict] >> xpath=ancestor::div[@data-id]", "data-id")
        assert stack.store.get_meta(sid_bob)["submitted_at"] == at(11, 31)
        # Bob sees his own verdict (decision: contestants keep seeing their own results) and it is in his list
        assert bob.page.inner_text("[data-testid=verdict]") == "AC"
        bob.open_tab("mine")
        bob.page.wait_for_selector(f"[data-testid=mine] tr[data-id='{sid_bob}']")

        # ---- 5. Carol (another contestant) cannot read Bob's verdict and cannot unfreeze ----
        r = carol.fetch("GET", f"/api/submissions/{sid_bob}")
        missing = carol.fetch("GET", "/api/submissions/00000000-0000-4000-8000-000000000000")
        assert r["status"] == 404 and r["json"] == missing["json"] and r["cache"] == "private, no-store"
        assert carol.fetch("POST", "/api/admin/unfreeze", {"confirm": "unfreeze"})["status"] == 403
        assert carol.fetch("GET", "/api/admin/board")["status"] == 403
        assert carol.page.locator("nav [data-tab=admin]").count() == 0                          # and the UI does not even offer it
        assert public.fetch("GET", f"/api/submissions/{sid_bob}")["status"] == 401              # anonymous
        assert public.fetch("POST", "/api/admin/unfreeze", {"confirm": "unfreeze"})["status"] == 401

        # ---- 6. the public board hides Bob's solve, across cache refreshes (TTL 5 s: wait through two) ----
        for _ in range(2):
            time.sleep(5.5)
            public.page.wait_for_selector("[data-testid=board]")
            assert public.board_cell("bob") == "0" and public.board_cell("bob", "penalty") == "0"
            assert public.board_cell("alice") == "1"
        assert public.page.locator("[data-testid=frozen-banner]").count() == 1

        # ---- 7. the organizer sees the full standings (Bob solved) and that the public board is frozen ----
        olga.page.wait_for_selector("[data-testid=public-state]")
        assert "FROZEN" in olga.page.inner_text("[data-testid=public-state]")
        wait_until(lambda: olga.board_cell("bob") == "1", 20, "Bob on organizer board")
        assert olga.board_cell("bob", "penalty") == "151"
        assert "once the contest has ended" in olga.page.inner_text("#main")                     # no unfreeze before 12:00
        assert olga.page.locator("#unfreeze").count() == 0

        # ---- 8. 12:05: the contest is over but the board STAYS frozen until the organizer explicitly unfreezes ----
        set_clock(olga, "12:05")
        olga.page.wait_for_selector("#ack", timeout=15000)
        assert public.fetch("GET", "/api/board")["json"]["frozen"] is True
        assert olga.page.is_disabled("#unfreeze")                                               # needs the explicit acknowledgement first
        olga.page.check("#ack")
        t0 = time.monotonic()
        olga.page.click("#unfreeze")
        wait_until(lambda: "unfrozen" in (text_of(olga.page, "[data-testid=public-state]") or ""), 15, "unfrozen banner")

        # ---- 9. the public standings update. Freshness is MEASURED here, not promised ----
        wait_until(lambda: public.board_cell("bob") == "1", 60, "Bob on public board after unfreeze")
        seen = time.monotonic() - t0
        print(f"\nMEASURED (local, 1 process, no CDN, board poll 2 s, cache TTL 5 s, unfreeze invalidates the cache): "
              f"organizer click -> public board shows Bob solved after {seen:.2f} s")
        assert public.board_cell("bob", "penalty") == "151" and public.board_cell("alice", "penalty") == "169"
        assert public.page.locator("[data-testid=frozen-banner]").count() == 0

        # ---- 10. final board == standings recomputed from submissions ----
        final = public.fetch("GET", "/api/board")["json"]
        contest = stack.store.get_contest("demo")
        solved_only = lambda t: {u: v for u, v in t.items() if v[0]}          # Carol's CE scored nothing, so she has no solved problems
        recomputed = independent_standings(stack, contest, public=False, now=at(12, 5))
        assert recomputed["carol"] == (0, 0)                                    # the CE really did not score
        assert solved_only(board_table(final)) == solved_only(recomputed) == {"alice": (1, 169), "bob": (1, 151)}
        assert [r["user"] for r in final["rows"][:2]] == ["bob", "alice"]

        # ---- 11. hostile display name stays text; nothing the pages did raised an alert, a script error or a console error ----
        assert public.page.locator("[data-testid=board] img").count() == 0
        assert "<img src=x onerror=alert(1)> Dave" in public.page.inner_text("tr[data-user=dave]")
        for who in people:
            assert who.problems == [], who.problems
    finally:
        stack.paused.clear()
        for who in people:
            who.ctx.close()
