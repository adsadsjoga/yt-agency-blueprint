// ---- My YouTube Channel Shorts kit (9:16). Inlined into every scene by _kit/build_reel.py ----
// Globe + fbm + rng ported from episodes/main-series/ep01/scenes/_kit.js.
const K = (() => {
  const clamp = (v, a = 0, b = 1) => Math.min(b, Math.max(a, v));
  const lerp = (a, b, t) => a + (b - a) * t;
  const ease = (t) => { t = clamp(t); return t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2; };
  const win = (t, a, b) => clamp((t - a) / (b - a));
  function rng(seed) {
    let a = seed >>> 0;
    return () => {
      a = (a + 0x6d2b79f5) >>> 0;
      let t = a;
      t = Math.imul(t ^ (t >>> 15), t | 1);
      t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }
  function noise2(seed, period) {
    const r = rng(seed), N = 256, g = new Float32Array(N * N);
    for (let i = 0; i < g.length; i++) g[i] = r();
    return (x, y) => {
      const xi = Math.floor(x), yi = Math.floor(y), xf = x - xi, yf = y - yi;
      const px = (v) => ((v % period) + period) % period % N, py = (v) => ((v % N) + N) % N;
      const a = g[py(yi) * N + px(xi)], b = g[py(yi) * N + px(xi + 1)];
      const c = g[py(yi + 1) * N + px(xi)], d = g[py(yi + 1) * N + px(xi + 1)];
      const u = xf * xf * (3 - 2 * xf), v = yf * yf * (3 - 2 * yf);
      return lerp(lerp(a, b, u), lerp(c, d, u), v);
    };
  }
  function fbm(seed, period, oct = 5) {
    const ns = [];
    for (let o = 0; o < oct; o++) ns.push(noise2(seed + o * 101, period << o));
    return (x, y) => {
      let s = 0, amp = 0.5, f = 1;
      for (let o = 0; o < oct; o++) { s += amp * ns[o](x * f, y * f); amp *= 0.5; f *= 2; }
      return s / (1 - Math.pow(0.5, oct));
    };
  }

  // Equirect texture -> lit sphere (per-size lookup tables, see ep01 kit)
  function Globe(texFn, tw = 512, th = 256) {
    const tex = new Uint8ClampedArray(tw * th * 3);
    for (let j = 0; j < th; j++) for (let i = 0; i < tw; i++) {
      const c = texFn(i / tw, j / th), k = (j * tw + i) * 3;
      tex[k] = c[0]; tex[k + 1] = c[1]; tex[k + 2] = c[2];
    }
    const off = document.createElement("canvas"), octx = off.getContext("2d");
    let img = null, size = 0;
    const luts = new Map();
    function lutFor(S, L, amb, squash) {
      const key = S + "|" + L.join(",") + "|" + amb + "|" + squash;
      let t = luts.get(key);
      if (t) return t;
      if (luts.size > 16) luts.clear();
      const n = S * S, r = S / 2;
      const idx = new Int32Array(n), row = new Int32Array(n), u0 = new Float32Array(n), sh = new Float32Array(n), al = new Uint8ClampedArray(n);
      let m = 0;
      for (let y = 0; y < S; y++) {
        const ny = (y + 0.5 - r) / r;
        for (let x = 0; x < S; x++) {
          // squash > 0 pinches the poles into Bennu's spinning-top shape
          const nx0 = (x + 0.5 - r) / r;
          const w = 1 - squash * Math.pow(Math.abs(ny), 1.6);
          const nx = nx0 / Math.max(0.2, w), q = nx * nx + ny * ny;
          if (q >= 1) continue;
          const nz = Math.sqrt(1 - q);
          const lat = Math.asin(clamp(ny, -1, 1)), lon = Math.atan2(nx, nz);
          let u = lon / (2 * Math.PI); u -= Math.floor(u);
          const v = lat / Math.PI + 0.5;
          const lam = clamp((nx * L[0] - ny * L[1] + nz * L[2]) * 1.1 + 0.05);
          const limb = 0.55 + 0.45 * Math.pow(nz, 0.25);
          idx[m] = y * S + x; row[m] = Math.min(th - 1, (v * th) | 0) * tw; u0[m] = u * tw;
          sh[m] = amb + (1 - amb) * lam * limb; al[m] = 255 * clamp((1 - Math.sqrt(q)) * r / 1.5);
          m++;
        }
      }
      t = { m, idx, row, u0, sh, al };
      luts.set(key, t);
      return t;
    }
    this.draw = (ctx, cx, cy, R, rot, light, o = {}) => {
      const S = Math.max(8, Math.min(o.max || 760, Math.round(R) * 2));
      if (S !== size) { size = S; off.width = off.height = S; img = octx.createImageData(S, S); }
      const d = img.data, T = lutFor(S, light, o.ambient ?? 0.05, o.squash ?? 0);
      d.fill(0);
      let sh0 = (rot / (2 * Math.PI)) * tw; sh0 -= Math.floor(sh0 / tw) * tw;
      const { m, idx, row, u0, sh, al } = T;
      for (let i = 0; i < m; i++) {
        let u = u0[i] + sh0; if (u >= tw) u -= tw;
        const k = (row[i] + (u | 0)) * 3, p = idx[i] * 4, s = sh[i];
        d[p] = tex[k] * s; d[p + 1] = tex[k + 1] * s; d[p + 2] = tex[k + 2] * s; d[p + 3] = al[i];
      }
      octx.putImageData(img, 0, 0);
      ctx.drawImage(off, cx - R, cy - R, R * 2, R * 2);
    };
  }
  const TEX = {
    bennu: () => { const f = fbm(81, 10), b = fbm(83, 40, 3); return (u, v) => {
      const n = f(u * 10, v * 5), bo = b(u * 40, v * 20); let g = 34 + n * 46;
      if (bo > 0.66) g += (bo - 0.66) * 260; if (bo < 0.3) g -= 14;
      return [g, g * 0.97, g * 0.93]; }; },
  };

  // Seeded 9:16 star field drawn on a canvas
  function Stars(seed, n, o = {}) {
    const r = rng(seed), list = [];
    for (let i = 0; i < n; i++) {
      const m = Math.pow(r(), 3);
      list.push({ x: r() * 1080, y: r() * 1920, s: 0.8 + m * 2.4, a: 0.2 + m * 0.8, tw: r() * 6.28,
        c: r() < 0.15 ? "255,214,170" : r() < 0.3 ? "190,220,255" : "240,244,250" });
    }
    this.draw = (ctx, t, d = {}) => {
      const dx = d.dx || 0, dy = d.dy || 0, al = d.alpha ?? 1;
      for (const s of list) {
        let x = (s.x + dx) % 1080; if (x < 0) x += 1080;
        let y = (s.y + dy) % 1920; if (y < 0) y += 1920;
        ctx.fillStyle = `rgba(${s.c},${s.a * al * (0.85 + 0.15 * Math.sin(t * 1.7 + s.tw))})`;
        ctx.fillRect(x, y, s.s, s.s);
      }
    };
  }
  // Static SVG star field (no canvas): call once at build time
  function svgStars(id, seed, n) {
    const r = rng(seed); let h = "";
    for (let i = 0; i < n; i++) {
      const m = Math.pow(r(), 3);
      h += `<circle cx="${(r() * 1080).toFixed(1)}" cy="${(r() * 1920).toFixed(1)}" r="${(0.7 + m * 1.8).toFixed(2)}" fill="#F4F6FA" opacity="${(0.2 + m * 0.75).toFixed(2)}"/>`;
    }
    document.getElementById(id).innerHTML = h;
  }

  // ---- word anchors: W (absolute word list) and S0 (scene start) are injected by the builder ----
  const norm = (s) => s.toLowerCase().replace(/[^a-z0-9]/g, "");
  const NW = W.map((w) => norm(w.word));
  function at(phrase, off = 0, occ = 1) {
    const p = phrase.split(/\s+/).map(norm).filter(Boolean);
    let seen = 0;
    for (let i = 0; i + p.length <= NW.length; i++) {
      if (W[i].start < S0 - 0.5) continue; // occurrences count from this scene's start
      let ok = true;
      for (let j = 0; j < p.length; j++) if (NW[i + j] !== p[j]) { ok = false; break; }
      if (ok && ++seen === occ) return Math.max(0, Math.round((W[i].start - S0 + off) * 1000) / 1000);
    }
    throw new Error("anchor not found: " + phrase);
  }

  // ---- motion (power4.out 0.3 s in, 0.2 s out) ----
  const inn = (tl, sel, t, from = { y: 18 }) =>
    tl.fromTo(sel, Object.assign({ opacity: 0 }, from), { opacity: 1, x: 0, y: 0, scale: 1, duration: 0.3, ease: "power4.out" }, t);
  const out = (tl, sel, t) => tl.to(sel, { opacity: 0, duration: 0.2, ease: "power2.in" }, t);
  const pop = (tl, sel, t) =>
    tl.fromTo(sel, { scale: 1.12, transformOrigin: "left center" }, { scale: 1, duration: 0.35, ease: "expo.out" }, t);
  const draw = (tl, sel, t, dur = 0.9, e = "power3.inOut") => {
    document.querySelectorAll(sel).forEach((p) => {
      const L = p.getTotalLength(); p.style.strokeDasharray = L + " " + L;
      tl.fromTo(p, { strokeDashoffset: L }, { strokeDashoffset: 0, duration: dur, ease: e }, t);
    });
  };
  const count = (tl, sel, a, b, t, dur, fmt) => {
    const o = { v: a }, node = document.querySelector(sel);
    node.textContent = fmt(a);
    tl.fromTo(o, { v: a }, { v: b, duration: dur, ease: "power2.out", onUpdate: () => { node.textContent = fmt(o.v); } }, t);
  };
  // Synced list: item i enters at times[i]; the active row is accented, older rows dim
  const list = (tl, ids, times, color, dimTo = 0.55) => {
    ids.forEach((id, i) => {
      inn(tl, id, times[i], { x: -24 });
      tl.fromTo(id, { borderLeftColor: color }, { borderLeftColor: color, duration: 0.01 }, times[i]);
      if (i > 0) tl.to(ids[i - 1], { opacity: dimTo, borderLeftColor: "rgba(243,245,248,0.25)", duration: 0.25 }, times[i]);
    });
  };
  function clock(tl, D, render) {
    const c = { t: 0 };
    tl.fromTo(c, { t: 0 }, { t: D, duration: D, ease: "none", onUpdate: () => render(c.t) }, 0);
    render(0);
  }
  const fmtInt = (v) => Math.round(v).toLocaleString("en-US");
  // Subtle scene envelope & continuous Ken Burns / match-zoom helper
  const sceneFade = (tl, D, fadeIn = 0.16, fadeOut = 0.2) => {
    if (fadeIn > 0) tl.fromTo("#root", { opacity: 0 }, { opacity: 1, duration: fadeIn, ease: "power2.out" }, 0);
    if (fadeOut > 0 && D > fadeOut + fadeIn) tl.to("#root", { opacity: 0, duration: fadeOut, ease: "power2.in" }, Math.max(0, D - fadeOut));
  };
  const matchZoom = (tl, sel, D, from = 1.0, to = 1.06, dx = 0, dy = 0) =>
    tl.fromTo(sel, { scale: from, x: 0, y: 0 }, { scale: to, x: dx, y: dy, duration: D, ease: "none" }, 0);
  return { clamp, lerp, ease, win, rng, fbm, Globe, TEX, Stars, svgStars, at, inn, out, pop, draw, count, list, clock, fmtInt, sceneFade, matchZoom };
})();
const at = K.at;
