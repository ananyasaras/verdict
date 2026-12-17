#!/usr/bin/env python3
"""The whole contestant journey in a REAL browser against the REAL launcher (throw-away HOME, port 8099, real Docker judge, real clock, real 10 s cooldown),
recording a video and a screenshot of every screen.  LOCAL ONLY; your own accounts and leaderboard are not touched.
  signed-out homepage -> Open contest -> create account -> Enter contest -> wrong submission -> edit during the cooldown -> accepted -> My submissions
  -> View code on attempt 1 -> leaderboard.      Output: build/journey/*.webm, docs/screenshots/<tag>/*.png, build/journey-<tag>/ (tag from JOURNEY_TAG, default v3)"""
import json, os, signal, subprocess, sys, tempfile, time, urllib.request
from playwright.sync_api import sync_playwright

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIBS = os.path.join(REPO, "build", "browser-libs", "root", "usr", "lib", "x86_64-linux-gnu")
HOME = tempfile.mkdtemp(prefix="verdict-journey-home-"); ENV = {**os.environ, "HOME": HOME, "PORT": "8099"}
URL, PW = "http://127.0.0.1:8099", "a long passphrase 42"
TAGDIR = os.environ.get("JOURNEY_TAG", "v3")           # never writes over build/journey or docs/screenshots/final-*: the approved recording lives there
OUT, VID = os.path.join(REPO, "docs", "screenshots", TAGDIR), os.path.join(REPO, "build", "journey-" + TAGDIR)
os.makedirs(VID, exist_ok=True); os.makedirs(OUT, exist_ok=True)
WRONG = "a, b = map(int, input().split())\nprint(a + b + 1)"
T = {}; t0 = [0.0]


def mark(name): T[name] = round(time.time() - t0[0], 1); print(f"  t={T[name]:>5}s  {name}", flush=True)


def until(fn, what, t=60):
    end = time.time() + t
    while time.time() < end:
        v = fn()
        if v: return v
        time.sleep(0.15)
    raise SystemExit("timed out: " + what)


proc = subprocess.Popen([os.path.join(REPO, "scripts", "dev_up.sh")], cwd=REPO, env=ENV, stdout=open(os.path.join(HOME, "log"), "a"), stderr=subprocess.STDOUT, start_new_session=True)
try:
    for _ in range(150):
        try: urllib.request.urlopen(URL + "/api/contest", timeout=2).read(); break
        except Exception: time.sleep(1)
    with sync_playwright() as pw:
        b = pw.chromium.launch(env={**os.environ, "LD_LIBRARY_PATH": LIBS})
        ctx = b.new_context(viewport={"width": 1280, "height": 720}, record_video_dir=VID, record_video_size={"width": 1280, "height": 720})
        pg = ctx.new_page(); errs = []
        pg.on("pageerror", lambda e: errs.append(str(e))); pg.on("console", lambda m: errs.append(m.text) if m.type == "error" and "401" not in m.text else None)
        shot = lambda n: pg.screenshot(path=f"{OUT}/{n}.png")
        t0[0] = time.time()
        pg.goto(URL + "/"); pg.wait_for_selector(".scene"); mark("homepage"); pg.wait_for_timeout(3000); shot("00-home-hero")
        pg.evaluate("document.querySelector('.scene').scrollIntoView({block: 'center', behavior: 'smooth'})")      # the replay starts when the scene is on screen
        pg.wait_for_selector('.scene[data-step="2"]'); pg.wait_for_timeout(300); shot("01-home-wa")
        pg.wait_for_selector('.scene[data-step="6"]'); pg.wait_for_timeout(2600); shot("02-home-accepted"); mark("replay finished")
        pg.evaluate("scrollTo({top: 0, behavior: 'smooth'})"); pg.wait_for_timeout(1200); pg.click(".hnav a.hbtn"); pg.wait_for_selector("[data-testid=login-form]"); pg.wait_for_timeout(1200); shot("03-sign-in"); mark("sign-in screen")
        pg.click("[data-auth=register]"); pg.wait_for_selector("#reg-user")
        pg.type("#reg-user", "ada_demo", delay=70); pg.type("#reg-pass", PW, delay=40); shot("04-create-account"); pg.wait_for_timeout(400)
        pg.click("#reg-submit"); pg.wait_for_selector("#enter"); pg.wait_for_timeout(700); shot("05-enter-contest"); mark("account created")
        pg.click("#enter"); pg.wait_for_selector("[data-testid=statement]"); pg.wait_for_timeout(900); shot("06-workspace-empty"); mark("workspace")
        pg.click("#source"); pg.keyboard.type(WRONG, delay=22); pg.wait_for_timeout(500); shot("07-workspace-typed")
        pg.keyboard.press("Control+Enter"); ts = time.time()
        until(lambda: pg.query_selector("[data-testid=verdict]"), "WA"); pg.wait_for_timeout(2400); shot("08-workspace-wrong-answer"); mark("wrong answer shown")
        pg.keyboard.press("Control+End")                                       # keep typing during the cooldown: remove ' + 1'
        pg.wait_for_timeout(500)
        pg.keyboard.press("ArrowLeft")
        for _ in range(4): pg.keyboard.press("Backspace"); pg.wait_for_timeout(260)
        pg.wait_for_timeout(1200); shot("09-workspace-editing-during-cooldown"); mark("edited during cooldown")
        until(lambda: time.time() - ts > 10.4, "cooldown", 20)
        pg.click("#submit"); until(lambda: pg.query_selector("[data-testid=verdict]") and pg.inner_text("[data-testid=verdict]") == "AC", "AC")
        pg.wait_for_timeout(2600); shot("10-workspace-accepted"); mark("accepted shown")
        pg.click("button[data-tab=mine]"); pg.wait_for_selector("table.hist"); pg.wait_for_timeout(2400); shot("11-my-submissions"); mark("history")
        rows = pg.query_selector_all("table.hist tbody tr"); first = rows[-1]                  # newest first: the last row is attempt 1
        first.query_selector("[data-testid=view-code]").click(); pg.wait_for_selector("[data-testid=snapshot]"); pg.wait_for_timeout(3000); shot("12-view-original-attempt"); mark("original source opened")
        snap = pg.input_value("[data-testid=snapshot]"); assert "a + b + 1" in snap, snap
        pg.click("button[data-tab=board]"); pg.wait_for_selector("table.board"); pg.wait_for_timeout(8000); shot("13-leaderboard"); mark("leaderboard")
        row = pg.inner_text("table.board tbody tr"); print("  board row:", row.replace("\n", " | ").replace("\t", " "))
        T["total_s"] = round(time.time() - t0[0], 1); T["errors"] = errs; T["board_row"] = row
        vpath = pg.video.path(); ctx.close()
        # phone
        m = b.new_context(viewport={"width": 390, "height": 844}, has_touch=True, is_mobile=True); mp = m.new_page()
        mshot = lambda n: mp.screenshot(path=f"{OUT}/{n}.png")
        mp.goto(URL + "/"); mp.wait_for_selector(".scene"); mshot("m0-home-hero"); mp.evaluate("document.querySelector('.scene').scrollIntoView({block: 'center'})"); mp.wait_for_selector('.scene[data-step="6"]'); mp.wait_for_timeout(1000); mshot("m1-home")
        mp.goto(URL + "/#contest"); mp.wait_for_selector("#login-user"); mshot("m2-sign-in")
        mp.fill("#login-user", "ada_demo"); mp.fill("#login-pass", PW); mp.click("#login-submit"); mp.wait_for_selector("[data-testid=statement]"); mshot("m3-workspace-problem")
        mp.click(".tabs-m button[data-view=code]"); mp.wait_for_timeout(300); mshot("m4-workspace-code")
        mp.click("button[data-tab=mine]"); mp.wait_for_selector("table.hist"); mp.wait_for_timeout(500); mshot("m5-my-submissions")
        mp.click("button[data-tab=board]"); mp.wait_for_selector("table.board"); mp.wait_for_timeout(500); mshot("m6-leaderboard")
        T["mobile_scroll_ok"] = bool(mp.evaluate("document.documentElement.scrollWidth <= innerWidth")); m.close(); b.close()
    if os.path.exists(vpath): os.replace(vpath, os.path.join(VID, "verdict-journey.webm"))
    json.dump(T, open(os.path.join(VID, "timings.json"), "w"), indent=1); print(json.dumps({k: v for k, v in T.items() if k in ("total_s", "errors", "mobile_scroll_ok")}))
finally:
    os.killpg(proc.pid, signal.SIGINT); proc.wait(60)
