"""Screenshots, image requests and text contrast of the homepage hero in its three looks (?time=morning|midday|night).
Usage: .venv/bin/python scripts/capture_looks.py [base-url]   (default http://127.0.0.1:8080). Writes docs/time-of-day/<look>-<w>x<h>.png and prints the measurements."""
import io, os, sys
from playwright.sync_api import sync_playwright
from PIL import Image
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIBS = os.path.join(REPO, "build", "browser-libs", "root", "usr", "lib", "x86_64-linux-gnu")
BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8080"
OUT = os.path.join(REPO, "docs", "time-of-day"); os.makedirs(OUT, exist_ok=True)
def lin(c): c /= 255; return c / 12.92 if c <= .03928 else ((c + .055) / 1.055) ** 2.4
def lum(p): return .2126 * lin(p[0]) + .7152 * lin(p[1]) + .0722 * lin(p[2])
def cr(a, b): x, y = sorted([lum(a), lum(b)], reverse=True); return (x + .05) / (y + .05)
def rgb(s):
    import re; return tuple(int(float(x)) for x in re.findall(r"[\d.]+", s)[:3])
SEL = [".hnav a", ".hero-chip .chip", ".hero h1 .hl > span", ".hero-sub", ".hero-cta a"]
with sync_playwright() as p:
    b = p.chromium.launch(env={**os.environ, "LD_LIBRARY_PATH": LIBS})
    for w, h in ((1280, 720), (390, 844)):
        for look in ("morning", "midday", "night"):
            ctx = b.new_context(viewport={"width": w, "height": h}, device_scale_factor=1, is_mobile=w < 500, has_touch=w < 500, bypass_csp=True); pg = ctx.new_page(); reqs = []
            pg.on("request", lambda r: reqs.append(r.url.split("/img/")[1]) if "/img/hero" in r.url else None)
            pg.goto(f"{BASE}/?time={look}", wait_until="networkidle"); pg.wait_for_timeout(2600)
            pg.screenshot(path=f"{OUT}/{look}-{w}x{h}.png")
            print(f"{w}x{h} {look}: hero images requested: {reqs}")
            worst = []
            for sel in SEL:
                for el in pg.query_selector_all(sel)[:3]:
                    if not el.is_visible(): continue
                    box = el.bounding_box(); col = (207, 200, 227) if sel.startswith('.hero h1') else rgb(pg.evaluate("e => { const c = getComputedStyle(e); return c.webkitTextFillColor && c.webkitTextFillColor !== 'rgba(0, 0, 0, 0)' ? c.webkitTextFillColor : c.color }", el))
                    if not box or box["y"] > h or box["width"] < 4: continue
                    if sel.startswith(".hero-chip"): box = {**box, "x": box["x"] + 24, "width": box["width"] - 24}   # skip the status dot
                    # hide the glyphs (and the shimmer fill) so only the picture behind the text is sampled
                    pg.add_style_tag(content=f"{sel}{{color:transparent!important;-webkit-text-fill-color:transparent!important;background:none!important;text-shadow:none!important;animation:none!important}}")
                    pg.wait_for_timeout(80)
                    im = Image.open(io.BytesIO(pg.screenshot(clip={"x": max(0, box["x"]), "y": box["y"], "width": min(box["width"], w - max(0, box["x"])), "height": min(box["height"], h - box["y"])}))).convert("RGB")
                    px = list(im.resize((min(60, im.width), min(24, im.height))).get_flattened_data() if hasattr(im, "get_flattened_data") else im.resize((min(60, im.width), min(24, im.height))).getdata())
                    bright = max(px, key=lum); worst.append((cr(col, bright), sel, col, bright)); break
            for c, sel, col, bg in sorted(worst)[:6]: print(f"    {sel:26s} text {col} over lightest backdrop {bg}: {c:.2f}:1")
            ctx.close()
    b.close()
