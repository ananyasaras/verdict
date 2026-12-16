#!/usr/bin/env python3
"""Run the real A+B flow on the REAL launcher (throw-away HOME, port 8096, real judge, real clock, 10 s cooldown) and capture the contest workspace.
  scripts/capture_workspace.py <tag>   ->  docs/screenshots/workspace-<tag>-*.png and a printed list of what was OBSERVED about focus/cursor/cooldown.
LOCAL ONLY. Uses a throw-away database so your own accounts and leaderboard are untouched."""
import json, os, signal, subprocess, sys, tempfile, time, urllib.request
from playwright.sync_api import sync_playwright

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIBS = os.path.join(REPO, "build", "browser-libs", "root", "usr", "lib", "x86_64-linux-gnu")
TAG = sys.argv[1] if len(sys.argv) > 1 else "run"
HOME = tempfile.mkdtemp(prefix="verdict-ws-home-"); ENV = {**os.environ, "HOME": HOME, "PORT": "8096"}
URL, PW, OUT = "http://127.0.0.1:8096", "a long passphrase 42", os.path.join(REPO, "docs", "screenshots")
WRONG = "a, b = map(int, input().split())\nprint(a + b + 1)\n"
obs = []


def say(k, v): obs.append((k, v)); print(f"  OBSERVED {k}: {v}", flush=True)


def start():
    p = subprocess.Popen([os.path.join(REPO, "scripts", "dev_up.sh")], cwd=REPO, env=ENV, stdout=open(os.path.join(HOME, "log"), "a"), stderr=subprocess.STDOUT, start_new_session=True)
    for _ in range(150):
        try: urllib.request.urlopen(URL + "/api/contest", timeout=2).read(); return p
        except Exception: time.sleep(1)
    raise SystemExit("app did not start")


def wait(fn, what, t=60):
    end = time.time() + t
    while time.time() < end:
        v = fn()
        if v: return v
        time.sleep(0.2)
    raise SystemExit("timed out: " + what)


def caret(pg): return pg.evaluate("[document.activeElement.id, document.getElementById('source').selectionStart, document.getElementById('source').selectionEnd]")
def visible_together(pg, sels):
    r = pg.evaluate("sels => sels.map(s => { const e = document.querySelector(s); if (!e) return null; const b = e.getBoundingClientRect(); return [Math.round(b.top), Math.round(b.bottom)]; })", sels)
    return {s: v for s, v in zip(sels, r)}, all(v and v[0] >= 0 and v[1] <= 720 for v in r)


proc = start()
try:
    os.makedirs(OUT, exist_ok=True)
    with sync_playwright() as pw:
        b = pw.chromium.launch(env={**os.environ, "LD_LIBRARY_PATH": LIBS})
        pg = b.new_context(viewport={"width": 1280, "height": 720}).new_page()
        shot = lambda n: pg.screenshot(path=f"{OUT}/workspace-{TAG}-{n}.png")
        pg.goto(URL + "#contest"); pg.wait_for_selector("#login-user")
        pg.click("[data-auth=register]"); pg.fill("#reg-user", "ws_tester"); pg.fill("#reg-pass", PW); pg.click("#reg-submit"); pg.wait_for_selector("#enter"); pg.click("#enter"); pg.wait_for_selector("[data-testid=statement]")
        shot("1-empty")
        pg.click("#source"); pg.keyboard.insert_text(WRONG)
        shot("2-typed")
        pg.keyboard.press("Control+Enter")                                   # submit from the keyboard: focus stays in the editor
        t0 = time.time()
        # keep typing while judging: a comment on a new line at the end (cursor moves with it)
        pg.keyboard.insert_text("# more")
        before = caret(pg); text_before = pg.input_value("#source")
        wait(lambda: pg.query_selector("[data-testid=verdict]"), "verdict")
        say("verdict arrived after", f"{time.time() - t0:.1f}s")
        after = caret(pg)
        say("focus+caret before/after verdict", f"{before} -> {after}")
        say("edits intact", pg.input_value("#source") == text_before)
        say("note naming the attempt", (pg.inner_text("[data-testid=editor-changed]") if pg.query_selector("[data-testid=editor-changed]") else None))
        shot("3-wa")
        dims, ok = visible_together(pg, ["[data-testid=statement] .sample", "#lang", "#submit", "[data-testid=verdict]", "#source"]); say("y-ranges at 1280x720 (all inside)", f"{dims} -> {ok}")
        r = pg.evaluate("(() => { const b = document.getElementById('source').getBoundingClientRect(); return [Math.round(b.width), Math.round(b.height)]; })()"); say("editor size px", r)
        # fix the mistake: remove the trailing comment and ' + 1'; keep typing during the cooldown
        pg.click("#source"); pg.keyboard.press("Control+End")
        for _ in range(len("# more")): pg.keyboard.press("Backspace")
        pg.keyboard.press("ArrowUp"); pg.keyboard.press("End"); pg.keyboard.press("ArrowLeft")
        for _ in range(4): pg.keyboard.press("Backspace")
        cool = pg.inner_text("[data-testid=cooldown]") if pg.query_selector("[data-testid=cooldown]") else ""
        say("cooldown text while editing", cool or "(none shown)")
        say("submit during cooldown", pg.inner_text("#submit") + " aria-disabled=" + str(pg.get_attribute("#submit", "aria-disabled")))
        say("caret after typing in cooldown", caret(pg))
        shot("4-fixed-cooldown")
        wait(lambda: time.time() - t0 > 10.6, "cooldown", 20)
        pg.keyboard.press("Control+Enter")
        wait(lambda: pg.query_selector("[data-testid=verdict]") and pg.inner_text("[data-testid=verdict]") == "AC", "AC")
        shot("5-ac")
        say("final editor text", repr(pg.input_value("#source")))
        pg.set_viewport_size({"width": 390, "height": 844})
        pg.goto(URL); pg.wait_for_selector("[data-testid=statement]"); shot("6-mobile-problem"); pg.click(".tabs-m button[data-view=code]"); say("mobile draft kept after switching", repr(pg.input_value("#source"))); shot("7-mobile-code")
        b.close()
finally:
    os.killpg(proc.pid, signal.SIGINT); proc.wait(60)
json.dump(obs, open(os.path.join(REPO, "build", f"workspace-{TAG}.json"), "w"), indent=1, default=str)
