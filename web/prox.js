/* Cursor-weight text: headings and buttons get heavier the closer the mouse is, then ease back. Plain JS port of the "variable font cursor proximity"
   idea (no React, no build step). Works on elements matched by SEL; the letters are only split when the cursor comes near an element (so page load
   pays nothing), and only for mouse-like pointers when the visitor has not asked for reduced motion: otherwise nothing here runs and the text is plain.
   Rest weight = the element's own weight; heaviest = 800 (or data-prox="from to"). The accessible name stays the element's real text (aria-label);
   the letter spans are aria-hidden. Buttons keep their width (min-width at the heaviest weight) so nothing shifts under the cursor. */
(() => {
  if (!matchMedia("(hover: hover) and (pointer: fine)").matches || matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  const SEL = 'h1, h2, h3, a.hbtn, button:not(.linklike):not(.note):not(:disabled):not([aria-busy="true"]):not(.reveal):not(#devpanel button)';
  const TO = 800, RADIUS_EM = 2.4, MIN_RADIUS = 44, EASE = 0.28;
  let x = -1e4, y = -1e4, raf = 0;
  const tracked = new Set();

  function labelOf(el) {
    const c = el.cloneNode(true);
    c.querySelectorAll('[aria-hidden="true"]').forEach((n) => n.remove());
    return c.textContent.replace(/\s+/g, " ").trim();
  }
  function split(el) {
    const cs = getComputedStyle(el), own = parseFloat(cs.fontWeight) || 500, d = (el.getAttribute("data-prox") || "").split(" ").map(Number);
    const from = d.length === 2 && d[0] ? d[0] : Math.min(own, 700), to = d.length === 2 && d[1] ? d[1] : TO;
    const label = labelOf(el), walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT), nodes = [], letters = [];
    for (let n; (n = walker.nextNode());) if (n.nodeValue.trim() && !n.parentElement.closest("[aria-hidden='true']")) nodes.push(n);
    if (!nodes.length) return null;
    for (const n of nodes) {
      const frag = document.createElement("span");                    // ONE item per text run, so a flex parent (buttons) keeps the spaces between words
      frag.className = "pxc";
      n.nodeValue.split(/(\s+)/).forEach((part) => {
        if (!part) return;
        if (/^\s+$/.test(part)) { frag.append(part); return; }
        const w = document.createElement("span"); w.className = "pxw"; w.setAttribute("aria-hidden", "true");
        for (const ch of part) { const l = document.createElement("span"); l.className = "pxl"; l.textContent = ch; l.style.fontVariationSettings = `"wght" ${from}`; w.append(l); letters.push({ el: l, w: from, to: from }); }
        frag.append(w);
      });
      n.replaceWith(frag);
    }
    el.setAttribute("aria-label", label);
    return { letters, from, to, size: parseFloat(cs.fontSize) };
  }
  // A button keeps its resting width while its text swells (the extra few pixels spill evenly into its side padding), so nothing around it moves.
  function lock(el, st) {
    if (!el.matches("button, a.hbtn") || el.style.width) return;
    for (const L of st.letters) L.el.style.fontVariationSettings = `"wght" ${st.from}`;
    el.style.width = Math.ceil(el.getBoundingClientRect().width) + "px";
    for (const L of st.letters) L.el.style.fontVariationSettings = `"wght" ${L.w.toFixed(0)}`;
  }
  addEventListener("resize", () => { for (const el of tracked) el.style.width = ""; });
  function frame() {
    raf = 0;
    let busy = false;
    for (const el of document.querySelectorAll(SEL)) {                   // a few dozen elements; only those near the cursor get split
      let st = el.__prox;
      if (st && !el.querySelector(".pxl")) st = el.__prox = null;        // the app re-rendered its text: start over
      const near = (() => { const b = el.getBoundingClientRect(), r = Math.max(MIN_RADIUS, parseFloat(getComputedStyle(el).fontSize) * RADIUS_EM);
        return x > b.left - r && x < b.right + r && y > b.top - r && y < b.bottom + r; })();
      if (!st && !near) continue;
      if (!st) { st = el.__prox = split(el); if (!st) continue; tracked.add(el); }
      if (near) lock(el, st);
      const r = Math.max(MIN_RADIUS, st.size * RADIUS_EM);
      for (const L of st.letters) {
        let target = st.from;
        if (near) { const b = L.el.getBoundingClientRect(), dist = Math.hypot(x - (b.left + b.width / 2), y - (b.top + b.height / 2)); target = st.from + (st.to - st.from) * Math.pow(Math.max(0, 1 - dist / r), 1.4); }
        const next = L.w + (target - L.w) * EASE;
        L.w = Math.abs(target - next) < 0.5 ? target : next;
        if (L.w !== target) busy = true;
        L.el.style.fontVariationSettings = `"wght" ${L.w.toFixed(0)}`;
      }
    }
    if (busy) raf = requestAnimationFrame(frame);
  }
  const kick = () => { if (!raf) raf = requestAnimationFrame(frame); };
  addEventListener("pointermove", (e) => { x = e.clientX; y = e.clientY; kick(); }, { passive: true });
  document.addEventListener("pointerleave", () => { x = y = -1e4; kick(); });
})();
