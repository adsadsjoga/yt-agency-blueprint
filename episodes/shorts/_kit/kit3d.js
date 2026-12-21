// ---- My YouTube Channel Shorts 3D kit (K3). Inlined after kit.js when reel.json has "libs": ["three"] ----
// Everything is drawn from timeline time: build once, then render(t) poses the scene and calls draw().
const K3 = (() => {
  const ready = (key, p) => {
    window.__hf = window.__hf || {};
    window.__hf.buildReady = window.__hf.buildReady || {};
    window.__hf.buildReady[key] = p;
    return p;
  };
  function stage(canvasId, o = {}) {
    const canvas = document.getElementById(canvasId);
    const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, preserveDrawingBuffer: true, alpha: !!o.alpha });
    renderer.setPixelRatio(1);
    renderer.setSize(1080, 1920, false);
    renderer.setClearColor(o.bg ?? 0x07090d, o.alpha ? 0 : 1);
    renderer.outputEncoding = THREE.sRGBEncoding;
    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(o.fov || 40, 1080 / 1920, 0.05, 2000);
    return { renderer, scene, camera, draw: () => renderer.render(scene, camera) };
  }
  // Seeded star sphere
  function stars(scene, seed, n = 2400, R = 400) {
    const r = K.rng(seed), pos = new Float32Array(n * 3), col = new Float32Array(n * 3);
    for (let i = 0; i < n; i++) {
      const u = r() * 2 - 1, a = r() * Math.PI * 2, s = Math.sqrt(1 - u * u), m = 0.35 + Math.pow(r(), 3) * 0.65;
      pos[i * 3] = R * s * Math.cos(a); pos[i * 3 + 1] = R * u; pos[i * 3 + 2] = R * s * Math.sin(a);
      const w = r();
      col[i * 3] = m * (w < 0.15 ? 1 : 0.9); col[i * 3 + 1] = m * 0.93; col[i * 3 + 2] = m * (w > 0.8 ? 1 : 0.88);
    }
    const g = new THREE.BufferGeometry();
    g.setAttribute("position", new THREE.BufferAttribute(pos, 3));
    g.setAttribute("color", new THREE.BufferAttribute(col, 3));
    const p = new THREE.Points(g, new THREE.PointsMaterial({ size: 2.2, sizeAttenuation: false, vertexColors: true, transparent: true, depthWrite: false }));
    scene.add(p);
    return p;
  }
  // Canvas-made textures (deterministic, no network)
  function canvasTex(w, h, paint) {
    const c = document.createElement("canvas"); c.width = w; c.height = h;
    paint(c.getContext("2d"), w, h);
    const t = new THREE.CanvasTexture(c); t.encoding = THREE.sRGBEncoding;
    return t;
  }
  const glowTex = (rgb) => canvasTex(256, 256, (x, w) => {
    const g = x.createRadialGradient(w / 2, w / 2, 0, w / 2, w / 2, w / 2);
    g.addColorStop(0, `rgba(${rgb},1)`); g.addColorStop(0.12, `rgba(${rgb},0.75)`);
    g.addColorStop(0.4, `rgba(${rgb},0.18)`); g.addColorStop(1, `rgba(${rgb},0)`);
    x.fillStyle = g; x.fillRect(0, 0, w, w);
  });
  const spikeTex = (rgb) => canvasTex(512, 512, (x, w) => {
    x.translate(w / 2, w / 2);
    for (let k = 0; k < 6; k++) {
      x.save(); x.rotate(k * Math.PI / 3 + Math.PI / 6);
      const g = x.createLinearGradient(0, 0, w / 2, 0);
      g.addColorStop(0, `rgba(${rgb},0.95)`); g.addColorStop(1, `rgba(${rgb},0)`);
      x.fillStyle = g; x.beginPath(); x.moveTo(0, -5); x.lineTo(w / 2, -0.6); x.lineTo(w / 2, 0.6); x.lineTo(0, 5); x.fill();
      x.restore();
    }
  });
  function sprite(tex, size, opacity = 1) {
    const s = new THREE.Sprite(new THREE.SpriteMaterial({ map: tex, transparent: true, opacity, depthWrite: false, blending: THREE.AdditiveBlending }));
    s.scale.set(size, size, 1);
    return s;
  }
  // Texture from an <img> already in the scene markup (HyperFrames waits for it); key = img id
  function imgTex(id) {
    const img = document.getElementById(id), t = new THREE.Texture(img);
    t.encoding = THREE.sRGBEncoding;
    const done = () => { t.needsUpdate = true; };
    if (img.complete && img.naturalWidth) done();
    else ready("img-" + id, (img.decode ? img.decode() : new Promise((r) => (img.onload = r))).then(done, done));
    return t;
  }
  const smooth = (t, a, b) => K.ease(K.win(t, a, b));
  return { ready, stage, stars, canvasTex, glowTex, spikeTex, sprite, imgTex, smooth };
})();
