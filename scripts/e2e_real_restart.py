#!/usr/bin/env python3
"""End-to-end check against the REAL launcher (scripts/dev_up.sh): Docker containers, file-backed DynamoDB Local, real sandboxed judge, real clock,
the 10 s minimum interval ON, headless Chromium. Stops and restarts the whole app between two halves. Uses a throw-away HOME so no data of yours is touched.
LOCAL ONLY: no AWS. Run:  .venv/bin/python scripts/e2e_real_restart.py"""
import json, os, signal, subprocess, sys, tempfile, time
from playwright.sync_api import sync_playwright

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIBS = os.path.join(REPO, "build", "browser-libs", "root", "usr", "lib", "x86_64-linux-gnu")
HOME = tempfile.mkdtemp(prefix="verdict-e2e-home-")
ENV = {**os.environ, "HOME": HOME, "PORT": "8099"}
WRONG = "a, b = map(int, input().split())\nprint(a + b + 1)\n"
RIGHT = "a, b = map(int, input().split())\nprint(a + b)\n"
URL, PW = "http://127.0.0.1:8099", "a long passphrase 42"
facts = []


def say(msg):
    facts.append(msg); print("  OBSERVED:", msg, flush=True)


def start():
    log = open(os.path.join(HOME, "app.log"), "a")
    p = subprocess.Popen([os.path.join(REPO, "scripts", "dev_up.sh")], cwd=REPO, env=ENV, stdout=log, stderr=log, start_new_session=True)
    for _ in range(120):
        try:
            import urllib.request; urllib.request.urlopen(URL + "/api/contest", timeout=2).read(); return p
        except Exception:
            time.sleep(1)
    raise SystemExit("app did not start; see " + os.path.join(HOME, "app.log"))


def stop(p):
    os.killpg(p.pid, signal.SIGINT); p.wait(60)                                  # Ctrl-C: the script stops the two containers it started


def wait(page, fn, what, t=60):
    end = time.time() + t
    while time.time() < end:
        v = fn()
        if v: return v
        time.sleep(0.3)
    raise SystemExit("timed out waiting for " + what)


def txt(page, sel):
    el = page.query_selector(sel); return el.inner_text() if el else None


proc = start()
try:
    with sync_playwright() as pw:
        b = pw.chromium.launch(env={**os.environ, **({"LD_LIBRARY_PATH": LIBS} if os.path.isdir(LIBS) else {})})
        ctx = b.new_context(); pg = ctx.new_page(); pg.goto(URL + "#contest")
        pg.wait_for_selector("[data-testid=login-form]")
        say(f"landing offers Create account and Sign in; preset identities present: {pg.query_selector('[data-user]') is not None}")
        pg.click("[data-auth=register]"); pg.fill("#reg-user", "ananya_test"); pg.fill("#reg-pass", PW); pg.click("#reg-submit"); pg.wait_for_selector("#enter"); pg.click("#enter")
        pg.wait_for_selector("[data-testid=statement]")
        pg.fill("#source", WRONG); pg.click("#submit")
        wait(pg, lambda: txt(pg, "[data-testid=verdict]") == "WA", "WA")
        say(f"attempt 1 verdict {txt(pg, '[data-testid=verdict]')}; editor still holds the code: {pg.input_value('#source') == WRONG}")
        t_first = time.time()
        pg.click("#source"); pg.keyboard.press("Control+End"); pg.keyboard.press("ArrowUp"); pg.keyboard.press("End"); pg.keyboard.press("ArrowLeft")
        for _ in range(4): pg.keyboard.press("Backspace")
        assert pg.input_value("#source") == RIGHT
        pg.click("#submit")
        wait(pg, lambda: txt(pg, "[data-testid=form-error]"), "interval message", 10)
        say("second submit inside 10 s was refused with: " + txt(pg, "[data-testid=form-error]").split(".")[0] + ". Code stayed in the editor: " + str(pg.input_value("#source") == RIGHT))
        time.sleep(max(0, 11 - (time.time() - t_first)))
        pg.click("#submit")
        wait(pg, lambda: txt(pg, "[data-testid=verdict]") == "AC", "AC")
        say(f"attempt 2 verdict AC; editor holds the fixed code: {pg.input_value('#source') == RIGHT}")
        pg.click("button[data-tab=mine]"); pg.wait_for_selector("[data-testid=mine] tr[data-id]")
        ids = [r.get_attribute("data-id") for r in pg.query_selector_all("[data-testid=mine] tr[data-id]")]
        pg.click(f"tr[data-id='{ids[-1]}'] [data-testid=view-code]"); pg.wait_for_selector("[data-testid=snapshot]")
        say(f"first attempt reopened read-only, still contains '+ 1': {'+ 1' in pg.input_value('[data-testid=snapshot]')}, editable: {pg.is_editable('[data-testid=snapshot]')}")
        pg.click("#back"); pg.click("button[data-tab=board]")
        wait(pg, lambda: txt(pg, "[data-testid=board] tr[data-user=ananya_test] [data-col=solved]") == "1", "board", 20)
        score = (txt(pg, "[data-testid=board] tr[data-user=ananya_test] [data-col=solved]"), txt(pg, "[data-testid=board] tr[data-user=ananya_test] [data-col=penalty]"))
        say(f"leaderboard row before restart: solved={score[0]} penalty={score[1]}")
        ctx.close()
        # a separate organizer, created with the separate local tool (password piped on stdin, as a hidden prompt would read it)
        r = subprocess.run([sys.executable, os.path.join(REPO, "scripts", "create_organizer.py"), "olga_real"], input=f"{PW}\n{PW}\n", text=True, env=ENV, capture_output=True)
        say("create_organizer: " + (r.stdout.strip() or r.stderr.strip())[:120])
        say(f"the database directory exists on disk: {os.path.isdir(os.path.join(HOME, '.verdict-local', 'app', 'ddb'))}")
        b.close()
    stop(proc); say("app stopped (containers stopped)")
    left = subprocess.run(["docker", "ps", "-q", "--filter", "ancestor=amazon/dynamodb-local:latest"], capture_output=True, text=True).stdout.split()
    say(f"dynamodb-local containers still running after stop (from this app): {len(left)}")
    proc = start(); say("app started again")
    with sync_playwright() as pw:
        b = pw.chromium.launch(env={**os.environ, **({"LD_LIBRARY_PATH": LIBS} if os.path.isdir(LIBS) else {})})
        ctx = b.new_context(); pg = ctx.new_page(); pg.goto(URL + "#contest"); pg.wait_for_selector("[data-testid=login-form]")
        pg.fill("#login-user", "ananya_test"); pg.fill("#login-pass", PW); pg.click("#login-submit"); pg.wait_for_selector("[data-testid=who]")
        pg.click("button[data-tab=mine]"); pg.wait_for_selector("[data-testid=mine] tr[data-id]")
        ids2 = [r.get_attribute("data-id") for r in pg.query_selector_all("[data-testid=mine] tr[data-id]")]
        say(f"after restart My submissions has {len(ids2)} attempts, same ids as before: {ids2 == ids}")
        pg.click(f"tr[data-id='{ids2[-1]}'] [data-testid=view-code]"); pg.wait_for_selector("[data-testid=snapshot]")
        say(f"after restart the first attempt still contains '+ 1': {'+ 1' in pg.input_value('[data-testid=snapshot]')}")
        pg.click("#back"); pg.click("button[data-tab=board]")
        wait(pg, lambda: txt(pg, "[data-testid=board] tr[data-user=ananya_test] [data-col=solved]") == "1", "board after restart", 20)
        score2 = (txt(pg, "[data-testid=board] tr[data-user=ananya_test] [data-col=solved]"), txt(pg, "[data-testid=board] tr[data-user=ananya_test] [data-col=penalty]"))
        say(f"leaderboard row after restart: solved={score2[0]} penalty={score2[1]} (same as before: {score2 == score})")
        pg.click("#logout"); pg.wait_for_selector("[data-testid=login-form]")
        pg.fill("#login-user", "olga_real"); pg.fill("#login-pass", PW); pg.click("#login-submit"); pg.wait_for_selector("[data-testid=who]")
        say("organizer account (created locally, not via sign-up) sees: " + pg.inner_text("#nav").replace("\n", " | "))
        ctx.close(); b.close()
finally:
    try: stop(proc)
    except Exception: pass
print(json.dumps(facts, indent=1))
