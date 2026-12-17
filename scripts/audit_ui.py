#!/usr/bin/env python3
"""Local UI audit against a throw-away stack (port 8098, real Docker judge): touch-target size, keyboard focus visibility and computed text contrast
on solid backgrounds, for the signed-out pages and the contest pages, at 1280x720 and 390x844 (touch).  Text over photos is measured separately by pixel sampling.
LOCAL ONLY; touches no AWS and none of your own data (temporary HOME).    Usage: .venv/bin/python scripts/audit_ui.py"""
import os, signal, subprocess, sys, tempfile, time, urllib.request
from playwright.sync_api import sync_playwright

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIBS = os.path.join(REPO, "build", "browser-libs", "root", "usr", "lib", "x86_64-linux-gnu")
HOME = tempfile.mkdtemp(prefix="verdict-audit-home-"); ENV = {**os.environ, "HOME": HOME, "PORT": "8098"}
URL, PW = "http://127.0.0.1:8098", "a long passphrase 42"

TARGETS = """(touch) => { const out = []; const min = touch ? 44 : 24;
  for (const e of document.querySelectorAll('a[href], button, select, input:not([type=hidden]), textarea, [role=button], [role=tab]')) {
    const cs = getComputedStyle(e), r = e.getBoundingClientRect(); if (cs.visibility === 'hidden' || cs.display === 'none' || r.width < 1 || r.height < 1 || e.closest('[hidden]')) continue;
    if (e.matches('a') && e.closest('p, li, .fine, .legend, .hint') && !touch) continue;          // links inside a sentence are exempt (WCAG 2.5.8)
    if (Math.min(r.width, r.height) < min - 0.5) out.push((e.tagName.toLowerCase() + (e.id ? '#' + e.id : '') + (e.className && typeof e.className === 'string' ? '.' + e.className.split(' ')[0] : '') + ' "' + (e.innerText || e.getAttribute('aria-label') || e.value || '').trim().slice(0, 20) + '" ' + Math.round(r.width) + 'x' + Math.round(r.height))); }
  return out; }"""
CONTRAST = """() => { const out = [];
  const lum = (c) => { const f = (v) => { v /= 255; return v <= .03928 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4; }; return .2126 * f(c[0]) + .7152 * f(c[1]) + .0722 * f(c[2]); };
  const parse = (s) => { const m = s.match(/[\\d.]+/g).map(Number); return [m[0], m[1], m[2], m[3] === undefined ? 1 : m[3]]; };
  const over = (f, b) => [f[0] * f[3] + b[0] * (1 - f[3]), f[1] * f[3] + b[1] * (1 - f[3]), f[2] * f[3] + b[2] * (1 - f[3]), 1];
  const bgOf = (e) => { const stack = []; for (let n = e; n; n = n.parentElement) { const cs = getComputedStyle(n); if (cs.backgroundImage !== 'none') return null; const c = parse(cs.backgroundColor); if (c[3] > 0) stack.push(c); if (c[3] >= 1) break; }
    let b = [7, 6, 12, 1]; for (const c of stack.reverse()) b = over(c, b); return b; };
  const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT), seen = new Set();
  while (w.nextNode()) { const t = w.currentNode, e = t.parentElement; if (!t.textContent.trim() || seen.has(e)) continue; seen.add(e);
    const cs = getComputedStyle(e), r = e.getBoundingClientRect(); if (cs.visibility === 'hidden' || r.width < 2 || r.height < 2 || e.closest('[hidden], [aria-hidden=true], .film, .intro, option')) continue;
    const bg = bgOf(e); if (!bg) continue; const fg = over(parse(cs.color), bg), a = lum(fg), b = lum(bg), cr = (Math.max(a, b) + .05) / (Math.min(a, b) + .05);
    const big = parseFloat(cs.fontSize) >= 24 || (parseFloat(cs.fontSize) >= 18.66 && +cs.fontWeight >= 700);
    if (cr < (big ? 3 : 4.5)) out.push(cr.toFixed(2) + ' ' + e.tagName.toLowerCase() + ' "' + t.textContent.trim().slice(0, 28) + '"'); }
  return out; }"""


def focus_audit(pg, n=45):
    bad, seen = [], set()
    pg.evaluate("document.activeElement && document.activeElement.blur(); scrollTo(0,0)")
    for _ in range(n):
        pg.keyboard.press("Tab")
        r = pg.evaluate("""() => { const e = document.activeElement; if (!e || e === document.body) return null; const cs = getComputedStyle(e);
          const ok = (cs.outlineStyle !== 'none' && parseFloat(cs.outlineWidth) >= 2) || (cs.boxShadow !== 'none' && /\\d+px/.test(cs.boxShadow));
          return [e.tagName.toLowerCase() + (e.id ? '#' + e.id : '') + ' "' + (e.innerText || e.getAttribute('aria-label') || '').trim().slice(0, 18) + '"', ok]; }""")
        if not r or r[0] in seen: continue
        seen.add(r[0])
        if not r[1]: bad.append(r[0])
    return len(seen), bad


def report(pg, label, touch):
    n, nofocus = focus_audit(pg); small = pg.evaluate(TARGETS, touch); low = pg.evaluate(CONTRAST)
    print(f"{label}: focus stops {n}, no visible focus {nofocus or 'none'}; small targets {small or 'none'}; low contrast on solid bg {low or 'none'}", flush=True)
    return len(nofocus) + len(small) + len(low)


proc = subprocess.Popen([os.path.join(REPO, "scripts", "dev_up.sh")], cwd=REPO, env=ENV, stdout=open(os.path.join(HOME, "log"), "a"), stderr=subprocess.STDOUT, start_new_session=True)
total = 0
try:
    for _ in range(150):
        try: urllib.request.urlopen(URL + "/api/contest", timeout=2).read(); break
        except Exception: time.sleep(1)
    with sync_playwright() as pw:
        b = pw.chromium.launch(env={**os.environ, "LD_LIBRARY_PATH": LIBS})
        for (w, h, touch) in ((1280, 720, False), (390, 844, True)):
            ctx = b.new_context(viewport={"width": w, "height": h}, has_touch=touch, is_mobile=touch); pg = ctx.new_page(); tag = f"{w}px"
            pg.goto(URL + "/"); pg.wait_for_selector(".film"); pg.wait_for_timeout(4500); total += report(pg, tag + " home", touch)
            pg.goto(URL + "/#leaderboard"); pg.wait_for_selector("table.board, .empty-box, .legend"); pg.wait_for_timeout(500); total += report(pg, tag + " leaderboard (signed out)", touch)
            pg.goto(URL + "/#contest"); pg.wait_for_selector("#login-user"); total += report(pg, tag + " sign in", touch)
            pg.click("[data-auth=register]"); pg.wait_for_selector("#reg-user"); total += report(pg, tag + " create account", touch)
            pg.fill("#reg-user", f"audit_{w}"); pg.fill("#reg-pass", PW); pg.click("#reg-submit"); pg.wait_for_selector("#enter"); total += report(pg, tag + " enter contest", touch)
            pg.click("#enter"); pg.wait_for_selector("[data-testid=statement]"); pg.wait_for_timeout(600); total += report(pg, tag + " workspace", touch)
            (pg.click(".tabs-m button[data-view=code]") if touch else None); pg.click("#source"); pg.keyboard.type("a, b = map(int, input().split())\nprint(a + b + 1)"); pg.keyboard.press("Control+Enter")
            for _ in range(240):
                if pg.query_selector("[data-testid=verdict]"): break
                time.sleep(0.25)
            pg.wait_for_timeout(500); total += report(pg, tag + " workspace with verdict", touch)
            pg.click("button[data-tab=mine]"); pg.wait_for_selector("table.hist"); total += report(pg, tag + " my submissions", touch)
            pg.click("button[data-tab=board]"); pg.wait_for_selector("table.board"); total += report(pg, tag + " leaderboard", touch)
            ctx.close()
        b.close()
    print("TOTAL FINDINGS", total)
finally:
    os.killpg(proc.pid, signal.SIGINT); proc.wait(60)
