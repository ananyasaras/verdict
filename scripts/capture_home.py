#!/usr/bin/env python3
"""Fresh signed-OUT screenshots of the real homepage on the real launcher (throw-away HOME, port 8098): docs/screenshots/home-*.png."""
import os, signal, subprocess, sys, tempfile, time, urllib.request
from playwright.sync_api import sync_playwright
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIBS = os.path.join(REPO, "build", "browser-libs", "root", "usr", "lib", "x86_64-linux-gnu")
HOME = tempfile.mkdtemp(prefix="verdict-home-"); ENV = {**os.environ, "HOME": HOME, "PORT": "8098"}; URL = "http://127.0.0.1:8098"
OUT = os.path.join(REPO, "docs", "screenshots"); TAG = sys.argv[1] if len(sys.argv) > 1 else "run"
proc = subprocess.Popen([os.path.join(REPO, "scripts", "dev_up.sh")], cwd=REPO, env=ENV, stdout=open(os.path.join(HOME, "log"), "a"), stderr=subprocess.STDOUT, start_new_session=True)
try:
    for _ in range(150):
        try: urllib.request.urlopen(URL + "/api/contest", timeout=2).read(); break
        except Exception: time.sleep(1)
    with sync_playwright() as pw:
        b = pw.chromium.launch(env={**os.environ, "LD_LIBRARY_PATH": LIBS})
        for name, (w, h), reduced in [("1280", (1280, 720), "no-preference"), ("1440", (1440, 900), "no-preference"), ("390", (390, 844), "no-preference"), ("1440-reduced", (1440, 900), "reduce")]:
            ctx = b.new_context(viewport={"width": w, "height": h}, reduced_motion=reduced); pg = ctx.new_page(); errs = []
            pg.on("console", lambda m: errs.append(m.text) if m.type == "error" else None); pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.goto(URL + "/"); pg.wait_for_selector(".scene")
            if reduced == "no-preference":
                pg.wait_for_selector('.scene[data-step="2"]'); pg.wait_for_timeout(250); pg.screenshot(path=f"{OUT}/home-{TAG}-{name}-wa.png")
                pg.wait_for_selector('.scene[data-step="6"]'); pg.wait_for_timeout(900)
            else: pg.wait_for_timeout(500)
            pg.screenshot(path=f"{OUT}/home-{TAG}-{name}.png"); print(name, "console/page errors:", errs)
            if name == "1440": pg.screenshot(path=f"{OUT}/home-{TAG}-1440-full.png", full_page=True)
            if name == "390": pg.screenshot(path=f"{OUT}/home-{TAG}-390-full.png", full_page=True)
            ctx.close()
        b.close()
finally:
    os.killpg(proc.pid, signal.SIGINT); proc.wait(60)
