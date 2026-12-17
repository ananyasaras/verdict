"""Draws the interim hero art (an original SVG, no photograph): a printed problem sheet on a dark desk, lit from the upper left,
with one handwritten correction circling the extra `+ 1` of the recorded demo. TODO(ananya): replace with the real photo (docs/redesign/SHOT-LIST.md).
Run: python3 scripts/make_hero_art.py   ->  web/img/hero-desktop.svg and web/img/hero-mobile.svg"""
import math, os, random
random.seed(11)
OUT = os.path.join(os.path.dirname(__file__), "..", "web", "img")
DEFS = '''<defs>
<radialGradient id="lt" cx="{lx}" cy="{ly}" r="{lr}"><stop offset="0" stop-color="#b9a6ff" stop-opacity=".32"/><stop offset=".45" stop-color="#7c5cff" stop-opacity=".10"/><stop offset="1" stop-color="#07060c" stop-opacity="0"/></radialGradient>
<linearGradient id="desk" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#14111f"/><stop offset="1" stop-color="#07060c"/></linearGradient>
<linearGradient id="paper" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#f4f1fa"/><stop offset="1" stop-color="#cfc9de"/></linearGradient>
<linearGradient id="shade" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stop-color="#07060c" stop-opacity=".94"/><stop offset=".34" stop-color="#07060c" stop-opacity=".55"/><stop offset=".6" stop-color="#07060c" stop-opacity="0"/></linearGradient>
<linearGradient id="shadeV" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#07060c" stop-opacity=".95"/><stop offset=".45" stop-color="#07060c" stop-opacity=".55"/><stop offset="1" stop-color="#07060c" stop-opacity="0"/></linearGradient>
<linearGradient id="pen" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#4b2fc9"/><stop offset=".5" stop-color="#b9a6ff"/><stop offset="1" stop-color="#221e30"/></linearGradient>
<filter id="soft"><feGaussianBlur stdDeviation="14"/></filter><filter id="s2"><feGaussianBlur stdDeviation="3"/></filter>
</defs>'''
def sheet(cx, cy, w, h, rot, s):
    L = []; x0, y0 = -w / 2, -h / 2
    L.append(f'<g transform="translate({cx} {cy}) rotate({rot})">')
    L.append(f'<rect x="{x0+18}" y="{y0+26}" width="{w}" height="{h}" fill="#000" opacity=".5" filter="url(#soft)"/>')      # shadow
    L.append(f'<rect x="{x0}" y="{y0}" width="{w}" height="{h}" rx="3" fill="url(#paper)"/>')
    L.append(f'<text x="{x0+s*44}" y="{y0+s*66}" font-family="Georgia,serif" font-size="{s*38}" fill="#17141f">A + B</text>')
    L.append(f'<line x1="{x0+s*44}" y1="{y0+s*82}" x2="{x0+w-s*44}" y2="{y0+s*82}" stroke="#17141f" stroke-opacity=".35"/>')
    for i, t in enumerate(["Read two integers a and b from", "standard input, separated by", "whitespace. Print their sum."]):
        L.append(f'<text x="{x0+s*44}" y="{y0+s*122+i*s*28}" font-family="Georgia,serif" font-size="{s*21}" fill="#2a2638">{t}</text>')
    L.append(f'<text x="{x0+s*44}" y="{y0+s*226}" font-family="Georgia,serif" font-size="{s*15}" letter-spacing="2" fill="#6a648a">YOUR SUBMISSION</text>')
    L.append(f'<rect x="{x0+s*34}" y="{y0+s*240}" width="{w-s*68}" height="{s*108}" rx="3" fill="#17141f" opacity=".08"/>')
    L.append(f'<text x="{x0+s*50}" y="{y0+s*278}" font-family="Menlo,Consolas,monospace" font-size="{s*22}" fill="#2a2638">a, b = map(int, input().split())</text>')
    lx = x0 + s * 50; ly = y0 + s * 324
    L.append(f'<text x="{lx}" y="{ly}" font-family="Menlo,Consolas,monospace" font-size="{s*22}" fill="#17141f" xml:space="preserve">print(a + b + 1)</text>')
    # the correction: a hand-drawn loop around "+ 1" (character width of 22px monospace is ~0.6em)
    cw = s * 22 * 0.602; ex = lx + cw * 13.5; ew = cw * 3.3; ey = ly - s * 8; eh = s * 19
    pts = []
    for k in range(0, 150):
        t = k / 149 * 2 * math.pi * 1.07 + 0.6
        r = 1 + 0.035 * math.sin(3 * t) + 0.002 * k
        pts.append((ex + (ew / 2 + s * 6) * math.cos(t) * r, ey + (eh + s * 3) * math.sin(t) * r))
    d = "M " + " L ".join(f"{x:.1f} {y:.1f}" for x, y in pts)
    L.append(f'<path d="{d}" fill="none" stroke="#3b2bd6" stroke-width="{s*3.2}" stroke-linecap="round" stroke-linejoin="round" opacity=".92"/>')
    ax, ay = ex + ew / 2 + s * 10, ey - eh - s * 4
    L.append(f'<path d="M {ax:.1f} {ay:.1f} C {ax+s*40:.1f} {ay-s*34:.1f}, {ax+s*78:.1f} {ay-s*30:.1f}, {ax+s*102:.1f} {ay-s*58:.1f}" fill="none" stroke="#3b2bd6" stroke-width="{s*2.6}" stroke-linecap="round"/>')
    L.append(f'<text x="{ax+s*100:.1f}" y="{ay-s*66:.1f}" font-family="Georgia,serif" font-style="italic" font-size="{s*30}" fill="#3b2bd6" transform="rotate(-6 {ax+s*100:.1f} {ay-s*66:.1f})">why +1?</text>')
    for i in range(3):
        L.append(f'<rect x="{x0+s*44}" y="{y0+s*376+i*s*22}" width="{(w-s*88)*(0.9-0.2*i)}" height="{s*6}" rx="3" fill="#17141f" opacity=".14"/>')
    L.append('</g>'); return "\n".join(L)
def keys(x, y, n, kw, kh, gap, rot):
    out = [f'<g transform="rotate({rot} {x} {y})">']
    for r in range(2):
        for i in range(n):
            kx = x + i * (kw + gap) + (r % 2) * kw * .5; ky = y + r * (kh + gap)
            out.append(f'<rect x="{kx}" y="{ky}" width="{kw}" height="{kh}" rx="10" fill="#171422"/><rect x="{kx+3}" y="{ky+3}" width="{kw-6}" height="{kh*.5}" rx="8" fill="#b9a6ff" opacity=".07"/>')
    out.append('</g>'); return "\n".join(out)
def pen(x, y, ln, rot):
    return f'<g transform="translate({x} {y}) rotate({rot})"><rect x="0" y="-9" width="{ln}" height="18" rx="9" fill="url(#pen)"/><polygon points="{ln},-9 {ln+34},0 {ln},9" fill="#17141f"/><rect x="40" y="-9" width="8" height="18" fill="#f3f1f8" opacity=".5"/></g>'
def desktop():
    W, H = 1600, 900
    a = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" preserveAspectRatio="xMaxYMid slice"><!-- TODO(ananya): replace with the original photo, see docs/redesign/SHOT-LIST.md -->', DEFS.format(lx=".18", ly="0", lr=".9"),
         f'<rect width="{W}" height="{H}" fill="url(#desk)"/>', f'<rect width="{W}" height="{H}" fill="url(#lt)"/>']
    for i in range(70):                                                   # fine desk grain
        a.append(f'<rect x="{random.randrange(W)}" y="{random.randrange(H)}" width="{random.randrange(60,260)}" height="1" fill="#b9a6ff" opacity="{random.uniform(.02,.06):.3f}"/>')
    a.append(keys(560, 800, 12, 92, 70, 12, -2)); a.append(sheet(1250, 740, 640, 560, -4, 1.0)); a.append(pen(830, 880, 280, -14))
    a.append(f'<rect width="{W}" height="{H}" fill="url(#shade)"/>'); a.append('</svg>'); return "\n".join(a)
def mobile():
    W, H = 800, 1000
    a = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" preserveAspectRatio="xMidYMax slice"><!-- TODO(ananya): replace with the original mobile crop -->', DEFS.format(lx=".2", ly="0", lr=".9"),
         f'<rect width="{W}" height="{H}" fill="url(#desk)"/>', f'<rect width="{W}" height="{H}" fill="url(#lt)"/>']
    a.append(keys(60, 930, 6, 100, 70, 12, 0)); a.append(sheet(400, 600, 600, 560, -3, .9)); a.append(pen(120, 960, 280, -14))
    a.append(f'<rect width="{W}" height="{H}" fill="url(#shadeV)"/>'); a.append('</svg>'); return "\n".join(a)
os.makedirs(OUT, exist_ok=True)
open(os.path.join(OUT, "hero-desktop.svg"), "w").write(desktop()); open(os.path.join(OUT, "hero-mobile.svg"), "w").write(mobile())
print("ok")
