"use strict";
// The Verdict crystal: an original icosahedron drawn with SVG lines and translucent faces. No library, no canvas, no image.
// It has five states, set with crystal.setState(): "build" (violet wireframe), "judging" (turning, pulses run along its edges), "accepted" (the faces fill in like glass, one mint flash),
// "wrong" (a short jitter, one face turns red for 400 ms, then it goes back to wireframe) and "asleep" (grey, dim, slow breathing). Looks come from CSS (.crystal-svg[data-state]).
// Motion: it turns slowly and leans gently toward the pointer. It stops when it is off-screen or the tab is hidden. With prefers-reduced-motion,
// or on a phone, it is drawn once and does not move.
function makeCrystal(host, opts) {
  opts = opts || {};
  const NS = "http://www.w3.org/2000/svg", phi = (1 + Math.sqrt(5)) / 2;
  const V = [[0, 1, phi], [0, -1, phi], [0, 1, -phi], [0, -1, -phi], [1, phi, 0], [-1, phi, 0], [1, -phi, 0], [-1, -phi, 0], [phi, 0, 1], [-phi, 0, 1], [phi, 0, -1], [-phi, 0, -1]];
  const near = (a, b) => Math.abs(Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2]) - 2) < 1e-6;
  const E = [], F = [];
  for (let i = 0; i < 12; i++) for (let j = i + 1; j < 12; j++) if (near(V[i], V[j])) E.push([i, j]);
  for (let i = 0; i < 12; i++) for (let j = i + 1; j < 12; j++) for (let k = j + 1; k < 12; k++) if (near(V[i], V[j]) && near(V[j], V[k]) && near(V[i], V[k])) F.push([i, j, k]);
  const svg = document.createElementNS(NS, "svg");
  svg.setAttribute("viewBox", "-110 -110 220 220"); svg.setAttribute("class", "crystal-svg"); svg.dataset.state = opts.state || "build"; svg.setAttribute("aria-hidden", "true"); svg.setAttribute("focusable", "false");
  const defs = document.createElementNS(NS, "defs");
  const gid = "cg" + Math.random().toString(36).slice(2, 7);
  defs.innerHTML = `<linearGradient id="${gid}" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#b9a6ff"/><stop offset=".6" stop-color="#7c5cff"/><stop offset="1" stop-color="#3ddc97"/></linearGradient>`;
  svg.append(defs);
  const mk = (tag, attrs) => { const e = document.createElementNS(NS, tag); for (const k in attrs) e.setAttribute(k, attrs[k]); svg.append(e); return e; };
  const faces = F.map(() => mk("polygon", { fill: `url(#${gid})`, stroke: "none", class: "cf" }));
  const lines = E.map((_, i) => { const l = mk("line", { class: "cl", "stroke-linecap": "round", pathLength: "1" }); l.style.setProperty("--i", String(i)); return l; });
  const dots = V.map(() => mk("circle", { r: "1.9", class: "cd" }));
  host.append(svg);
  const S = 46, light = [0.3, -0.5, 0.8];
  let ax = 0.5, ay = 0.4, tx = 0, ty = 0, px = 0, py = 0, raf = 0, last = 0, speed = 1, jit = 0, hold = 0;
  function draw() {
    const jx = jit ? (Math.random() - 0.5) * jit : 0, cx = Math.cos(ax + py + jx), sx = Math.sin(ax + py), cy = Math.cos(ay + px), sy = Math.sin(ay + px);
    const P = V.map(([x, y, z]) => { const y1 = y * cx - z * sx, z1 = y * sx + z * cx, x2 = x * cy + z1 * sy, z2 = -x * sy + z1 * cy; return [x2, y1, z2]; });
    E.forEach(([a, b], i) => { const l = lines[i], A = P[a], B = P[b]; l.setAttribute("x1", (A[0] * S).toFixed(1)); l.setAttribute("y1", (A[1] * S).toFixed(1)); l.setAttribute("x2", (B[0] * S).toFixed(1)); l.setAttribute("y2", (B[1] * S).toFixed(1)); l.setAttribute("opacity", (0.28 + 0.5 * ((A[2] + B[2]) / 2 + 1.7) / 3.4).toFixed(2)); });
    F.forEach(([a, b, c], i) => {
      const A = P[a], B = P[b], C = P[c], poly = faces[i];
      const nx = (B[1] - A[1]) * (C[2] - A[2]) - (B[2] - A[2]) * (C[1] - A[1]), ny = (B[2] - A[2]) * (C[0] - A[0]) - (B[0] - A[0]) * (C[2] - A[2]), nz = (B[0] - A[0]) * (C[1] - A[1]) - (B[1] - A[1]) * (C[0] - A[0]);
      const m = Math.hypot(nx, ny, nz) || 1, facing = (nx * light[0] + ny * light[1] + nz * light[2]) / m;     // how much this face catches the light
      poly.setAttribute("points", `${(A[0] * S).toFixed(1)},${(A[1] * S).toFixed(1)} ${(B[0] * S).toFixed(1)},${(B[1] * S).toFixed(1)} ${(C[0] * S).toFixed(1)},${(C[1] * S).toFixed(1)}`);
      poly.setAttribute("opacity", Math.max(0, 0.03 + 0.2 * Math.abs(facing)).toFixed(3));
    });
    P.forEach((p, i) => { dots[i].setAttribute("cx", (p[0] * S).toFixed(1)); dots[i].setAttribute("cy", (p[1] * S).toFixed(1)); dots[i].setAttribute("opacity", (0.35 + 0.65 * (p[2] + 1.7) / 3.4).toFixed(2)); });
  }
  function frame(t) {
    const dt = Math.min(0.05, (t - last) / 1000 || 0.016); last = t;
    ay += dt * 0.22 * speed; ax += dt * 0.07 * speed;                                  // a slow drift
    px += (tx - px) * Math.min(1, dt * 3); py += (ty - py) * Math.min(1, dt * 3);   // ease toward the pointer
    draw(); raf = requestAnimationFrame(frame);
  }
  const still = () => matchMedia("(prefers-reduced-motion: reduce)").matches || (!opts.always && matchMedia("(max-width: 700px)").matches);
  const run = () => { if (!raf && !still() && !document.hidden) { last = performance.now(); raf = requestAnimationFrame(frame); } };
  const halt = () => { if (raf) cancelAnimationFrame(raf); raf = 0; };
  draw();
  if (!still()) {
    const io = new IntersectionObserver((es) => { if (es.some((e) => e.isIntersecting)) run(); else halt(); }, { threshold: 0.05 }); io.observe(host);
    document.addEventListener("visibilitychange", () => (document.hidden ? halt() : run()));
    addEventListener("pointermove", (e) => { const r = host.getBoundingClientRect(); tx = Math.max(-0.45, Math.min(0.45, ((e.clientX - (r.left + r.width / 2)) / innerWidth) * 1.1)); ty = Math.max(-0.35, Math.min(0.35, ((e.clientY - (r.top + r.height / 2)) / innerHeight) * 0.8)); }, { passive: true });
  }
  const failFace = faces[3];
  function setState(name) {
    svg.dataset.state = name; speed = name === "asleep" ? 0.15 : name === "judging" ? 1.6 : 1; jit = 0;
    clearTimeout(hold);
    if (name === "wrong") { jit = 0.18; failFace.classList.add("fail"); hold = setTimeout(() => { jit = 0; failFace.classList.remove("fail"); svg.dataset.state = "build"; speed = 1; draw(); }, 420); }
    if (still()) draw();
  }
  return { stop: halt, setState, el: svg };
}
