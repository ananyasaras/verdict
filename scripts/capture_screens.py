#!/usr/bin/env python3
"""Drive the REAL launcher (throw-away HOME, port 8097, real judge, real clock, 10 s cooldown) in headless Chromium, take desktop and mobile
screenshots into docs/screenshots/, and assert layout facts (submit button and verdict visible together at normal zoom). LOCAL ONLY."""
import os, signal, subprocess, sys, tempfile, time, urllib.request
from playwright.sync_api import sync_playwright

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIBS = os.path.join(REPO, "build", "browser-libs", "root", "usr", "lib", "x86_64-linux-gnu")
HOME = tempfile.mkdtemp(prefix="verdict-shots-home-"); ENV = {**os.environ, "HOME": HOME, "PORT": "8097"}
URL, PW, OUT = "http://127.0.0.1:8097", "a long passphrase 42", os.path.join(REPO, "docs", "screenshots")
WRONG = "a, b = map(int, input().split())\nprint(a + b + 1)\n"
RIGHT = "a, b = map(int, input().split())\nprint(a + b)\n"
issues = []


def start():
    log = open(os.path.join(HOME, "app.log"), "a")
    p = subprocess.Popen([os.path.join(REPO, "scripts", "dev_up.sh")], cwd=REPO, env=ENV, stdout=log, stderr=log, start_new_session=True)
    for _ in range(150):
        try: urllib.request.urlopen(URL + "/api/contest", timeout=2).read(); return p
        except Exception: time.sleep(1)
    raise SystemExit("app did not start")


def wait(fn, what, t=60):
    end = time.time() + t
    while time.time() < end:
        v = fn()
        if v: return v
        time.sleep(0.25)
    raise SystemExit("timed out: " + what)


def in_view(pg, sel):
    box = pg.eval_on_selector(sel, "e => { const r = e.getBoundingClientRect(); return [r.top, r.bottom, r.left, r.right, innerHeight, innerWidth]; }")
    return box[0] >= 0 and box[1] <= box[4] and box[2] >= 0 and box[3] <= box[5]


def run(pw, name, vw, vh, mobile):
    b = pw.chromium.launch(env={**os.environ, "LD_LIBRARY_PATH": LIBS})
    ctx = b.new_context(viewport={"width": vw, "height": vh}, has_touch=mobile, is_mobile=mobile, device_scale_factor=2 if mobile else 1); pg = ctx.new_page()
    errors = []; pg.on("pageerror", lambda e: errors.append(str(e))); pg.on("console", lambda m: errors.append(m.text) if m.type == "error" and "400" not in m.text and "401" not in m.text else None)
    shot = lambda n: pg.screenshot(path=f"{OUT}/{name}-{n}.png", full_page=False)
    pg.goto(URL + "#contest"); pg.wait_for_selector("[data-testid=login-form]"); shot("1-signin")
    user = f"{name}_demo"
    pg.click("[data-auth=register]"); pg.fill("#reg-user", user); pg.fill("#reg-pass", PW); pg.click("#reg-submit"); pg.wait_for_selector("#enter"); shot("2-enter"); pg.click("#enter")
    pg.wait_for_selector("[data-testid=statement]")
    if mobile: shot("3-problem"); pg.click(".tabs-m button[data-view=code]")
    pg.click("#source"); pg.keyboard.insert_text(WRONG); shot("4-editor")
    pg.click("#submit")
    wait(lambda: pg.query_selector("[data-testid=pending]") or pg.query_selector("[data-testid=verdict]"), "judging")
    wait(lambda: (pg.query_selector("[data-testid=verdict]") or None) and pg.inner_text("[data-testid=verdict]") == "WA", "WA")
    shot("5-wa")
    for sel in ("#submit", "#lang", "[data-testid=verdict]"):
        if not in_view(pg, sel): issues.append(f"{name}: {sel} not inside the viewport after the verdict")
    # edit one line with real keystrokes; cursor must stay
    pg.click("#source"); pg.keyboard.press("Control+End"); pg.keyboard.press("ArrowUp"); pg.keyboard.press("End"); pg.keyboard.press("ArrowLeft")
    for _ in range(4): pg.keyboard.press("Backspace")
    assert pg.input_value("#source") == RIGHT, repr(pg.input_value("#source"))
    shot("6-edited-cooldown")
    time.sleep(10.5); pg.click("#submit")
    wait(lambda: pg.query_selector("[data-testid=verdict]") and pg.inner_text("[data-testid=verdict]") == "AC", "AC"); shot("7-ac")
    pg.click("button[data-tab=mine]"); pg.wait_for_selector("[data-testid=mine] tr[data-id]"); shot("8-submissions")
    ids = [r.get_attribute("data-id") for r in pg.query_selector_all("[data-testid=mine] tr[data-id]")]
    pg.click(f"tr[data-id='{ids[-1]}'] [data-testid=view-code]"); pg.wait_for_selector("[data-testid=snapshot]")
    assert "+ 1" in pg.input_value("[data-testid=snapshot]"); shot("9-first-attempt")
    pg.click("button[data-tab=board]"); wait(lambda: pg.query_selector(f"tr[data-user={user}]"), "board row")
    pg.focus(f"tr[data-user={user}] td:nth-child(2)") if False else None
    pg.focus("table.board th:nth-child(1)") if False else None
    pg.focus("[data-testid=refreshed]") if False else None
    pg.click("h2"); pg.keyboard.press("Tab"); 
    for _ in range(6):
        if pg.evaluate("document.activeElement.classList.contains('note')"): break
        pg.keyboard.press("Tab")
    time.sleep(.3); shot("10-board")
    if not pg.is_visible("button.note:focus .tip"): issues.append(f"{name}: tooltip not visible on keyboard focus")
    pg.keyboard.press("Escape")
    if pg.evaluate("document.documentElement.scrollWidth > innerWidth"): issues.append(f"{name}: horizontal page scroll on the board")
    if errors: issues.append(f"{name}: console/page errors: {errors}")
    ctx.close(); b.close()


proc = start()
try:
    os.makedirs(OUT, exist_ok=True)
    with sync_playwright() as pw:
        run(pw, "desktop", 1440, 900, False)
        run(pw, "laptop", 1280, 720, False)
        run(pw, "mobile", 390, 844, True)
finally:
    os.killpg(proc.pid, signal.SIGINT); proc.wait(60)
print("LAYOUT ISSUES:", issues or "none")
sys.exit(1 if issues else 0)
