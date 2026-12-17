#!/usr/bin/env python3
"""Before/after capture for the polish pass. Throw-away HOME, port 8097, real launcher and real Docker judge. LOCAL ONLY.
Usage: capture_polish.py TAG   ->  docs/screenshots/polish/TAG/*.png and home-replay.webm (a clip that starts at page load, i.e. at the start of the replay)
Captures: homepage at fixed replay states (1280x720), reduced motion, mobile 390x844 entry flow, and the mobile verdict-below-editor moment."""
import json, os, signal, subprocess, sys, tempfile, time, urllib.request
from playwright.sync_api import sync_playwright
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIBS = os.path.join(REPO, "build", "browser-libs", "root", "usr", "lib", "x86_64-linux-gnu")
HOME = tempfile.mkdtemp(prefix="verdict-polish-"); ENV = {**os.environ, "HOME": HOME, "PORT": "8097"}; URL = "http://127.0.0.1:8097"
TAG = sys.argv[1]; OUT = os.path.join(REPO, "docs", "screenshots", "polish", TAG); os.makedirs(OUT, exist_ok=True)
PW = "a long passphrase 42"; R = {}
proc = subprocess.Popen([os.path.join(REPO, "scripts", "dev_up.sh")], cwd=REPO, env=ENV, stdout=open(os.path.join(HOME, "log"), "a"), stderr=subprocess.STDOUT, start_new_session=True)
def until(fn, what, t=60):
    end = time.time() + t
    while time.time() < end:
        v = fn()
        if v: return v
        time.sleep(0.1)
    raise SystemExit("timed out: " + what)
try:
    for _ in range(150):
        try: urllib.request.urlopen(URL + "/api/contest", timeout=2).read(); break
        except Exception: time.sleep(1)
    with sync_playwright() as pw:
        b = pw.chromium.launch(env={**os.environ, "LD_LIBRARY_PATH": LIBS})
        # --- homepage 1280x720 with a video clip that starts at page load
        ctx = b.new_context(viewport={"width": 1280, "height": 720}, record_video_dir=OUT, record_video_size={"width": 1280, "height": 720}); pg = ctx.new_page()
        t0 = time.time(); pg.goto(URL + "/"); pg.wait_for_selector(".scene")
        pg.wait_for_timeout(250); pg.screenshot(path=f"{OUT}/home-1280-entrance-250ms.png")
        pg.wait_for_selector('.scene[data-step="0"]'); pg.wait_for_selector('.scene[data-step="1"]'); pg.wait_for_timeout(200)
        R["step1_at_s"] = round(time.time() - t0, 2)
        pg.wait_for_selector('.scene[data-step="2"]'); R["step2_wa_at_s"] = round(time.time() - t0, 2); pg.wait_for_timeout(300); pg.screenshot(path=f"{OUT}/home-1280-wa.png")
        pg.wait_for_selector('.scene[data-step="3"]'); R["step3_removed_at_s"] = round(time.time() - t0, 2)
        pg.wait_for_selector('.scene[data-step="5"]' if TAG != "before" else '.scene[data-step="5"]'); R["step5_ac_at_s"] = round(time.time() - t0, 2)
        if TAG != "before": pg.wait_for_selector('.scene[data-step="6"]'); R["step6_score_at_s"] = round(time.time() - t0, 2)
        pg.wait_for_timeout(1200); pg.screenshot(path=f"{OUT}/home-1280-ac.png"); pg.wait_for_timeout(1500)
        vp = pg.video.path(); ctx.close()
        if os.path.exists(vp): os.replace(vp, f"{OUT}/home-replay.webm")
        ctx = b.new_context(viewport={"width": 1280, "height": 720}, reduced_motion="reduce"); pg = ctx.new_page(); pg.goto(URL + "/"); pg.wait_for_selector(".scene"); pg.wait_for_timeout(500); pg.screenshot(path=f"{OUT}/home-1280-reduced.png"); ctx.close()
        # --- mobile entry flow, then the verdict-below-editor moment
        m = b.new_context(viewport={"width": 390, "height": 844}, has_touch=True, is_mobile=True); mp = m.new_page()
        sh = lambda n: mp.screenshot(path=f"{OUT}/m-{n}.png")
        mp.goto(URL + "/"); mp.wait_for_selector('.scene[data-step="5"]' if TAG == "before" else '.scene[data-step="6"]'); mp.wait_for_timeout(1500); sh("1-home")
        mp.tap(".hnav a.hbtn"); mp.wait_for_selector("[data-testid=login-form]"); mp.wait_for_timeout(500); sh("2-sign-in")
        R["m_focus_after_open_contest"] = mp.evaluate("document.activeElement && (document.activeElement.id || document.activeElement.tagName)")
        mp.tap("[data-auth=register]"); mp.wait_for_selector("#reg-user"); R["m_focus_after_register_tab"] = mp.evaluate("document.activeElement && (document.activeElement.id || document.activeElement.tagName)")
        mp.fill("#reg-user", "ada_demo"); mp.fill("#reg-pass", "short"); mp.tap("#reg-submit"); mp.wait_for_timeout(600); sh("3-register-error")
        R["m_error_is_next_to_field"] = mp.evaluate("(() => { const e = document.querySelector('#reg-pass'); const m = document.querySelector('.msg.error'); if (!m) return null; return Math.round(m.getBoundingClientRect().top - e.getBoundingClientRect().bottom); })()")
        mp.fill("#reg-pass", PW); mp.tap("#reg-submit")
        until(lambda: mp.query_selector("#enter") or mp.query_selector("[data-testid=statement]"), "enter or workspace")
        if mp.query_selector("#enter"): sh("4-enter-contest"); mp.tap("#enter")
        mp.wait_for_selector("[data-testid=statement]"); mp.wait_for_timeout(400)
        R["m_focus_in_workspace"] = mp.evaluate("document.activeElement && (document.activeElement.id || document.activeElement.tagName)")
        mp.tap(".tabs-m button[data-view=code]"); mp.wait_for_timeout(300)
        mp.tap("#source"); mp.keyboard.type("a, b = map(int, input().split())\nprint(a + b + 1)", delay=5); mp.wait_for_timeout(200)
        mp.evaluate("(() => { const s = document.querySelector('#source'); s.setSelectionRange(s.value.length - 1, s.value.length - 1); })()"); sh("5-code-typed")
        mp.tap("#submit"); until(lambda: mp.query_selector("[data-testid=verdict]"), "WA", 90); mp.wait_for_timeout(800); sh("6-verdict-arrives")
        R["m_verdict_in_viewport"] = mp.evaluate("(() => { const v = document.querySelector('[data-testid=verdict]'); const r = v.getBoundingClientRect(); return r.top >= 0 && r.bottom <= innerHeight; })()")
        R["m_scrollY"] = mp.evaluate("scrollY")
        R["m_focus_after_verdict"] = mp.evaluate("document.activeElement && document.activeElement.id")
        R["m_caret_after_verdict"] = mp.evaluate("(() => { const s = document.querySelector('#source'); return [s.selectionStart, s.value.length]; })()")
        R["m_draft_kept"] = "a + b + 1" in mp.input_value("#source")
        m.close(); b.close()
    json.dump(R, open(f"{OUT}/results.json", "w"), indent=1); print(json.dumps(R, indent=1))
finally:
    os.killpg(proc.pid, signal.SIGINT); proc.wait(60)
