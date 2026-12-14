// Radar hero scene: signal rings leave the telescope dish, recent leads glow in the sky
// and the dish "picks up" each one in turn. Built into assets/scene.js (see scene/README.md).
import {
  WebGLRenderer, Scene, OrthographicCamera, Group, Mesh, RingGeometry, MeshBasicMaterial,
  BufferGeometry, Float32BufferAttribute, Points, ShaderMaterial, Line, LineBasicMaterial,
  AdditiveBlending, NormalBlending, Color, QuadraticBezierCurve3, Vector3
} from 'three';

const IMG = { w: 2172, h: 724 };
const HORN = [1470, 186];                 // feed horn above the dish, in image pixels
const DISH = { x: 1597, y: 283, rx: 365, ry: 118, angle: -29.5 }; // rim ellipse
const AIM = [-0.79, -0.61];               // the dish looks up and to the left

const hero = document.querySelector('.hero');
const motionOK = !matchMedia('(prefers-reduced-motion: reduce)').matches;
const saveData = navigator.connection && navigator.connection.saveData;

function feed() { return (window.radar && window.radar.data) || { items: [] }; }
function dark() { return document.documentElement.classList.contains('dark'); }

// Where an image pixel lands inside the hero, following the CSS background of .hero::before.
function mapper() {
  const box = hero.getBoundingClientRect();
  const cs = getComputedStyle(hero, '::before');
  const [sw, sh] = cs.backgroundSize.split(' ').concat('auto');
  const len = (v, full) => v.endsWith('%') ? parseFloat(v) / 100 * full : v.endsWith('px') ? parseFloat(v) : null;
  let w = len(sw, box.width), h = len(sh, box.height);
  if (w == null && h == null) { w = IMG.w; h = IMG.h; }
  else if (w == null) w = h * IMG.w / IMG.h;
  else if (h == null) h = w * IMG.h / IMG.w;
  const [px, py] = cs.backgroundPosition.split(' ').concat('50%');
  const off = (v, free) => v.endsWith('%') ? parseFloat(v) / 100 * free : parseFloat(v) || 0;
  const ox = off(px, box.width - w), oy = off(py, box.height - h), s = w / IMG.w;
  return { s, at: (x, y) => [ox + x * s, oy + y * s], width: box.width, height: box.height };
}

function hash(str) {
  let h = 2166136261;
  for (let i = 0; i < str.length; i++) { h ^= str.charCodeAt(i); h = Math.imul(h, 16777619); }
  return (h >>> 0) / 4294967295;
}

function start() {
  const canvas = document.createElement('canvas');
  canvas.className = 'signal';
  canvas.setAttribute('aria-hidden', 'true');
  let renderer;
  try { renderer = new WebGLRenderer({ canvas, alpha: true, antialias: true, powerPreference: 'low-power' }); }
  catch { return; }
  hero.prepend(canvas);
  renderer.setPixelRatio(Math.min(devicePixelRatio || 1, 2));

  const scene = new Scene();
  const camera = new OrthographicCamera(0, 1, 0, -1, -2000, 2000);
  const rings = new Group(), sky = new Group(), mist = new Group(), links = new Group();
  scene.add(mist, rings, links, sky);

  // Signal rings, tilted in 3D to match the dish rim.
  const ringGeo = new RingGeometry(0.985, 1, 128);
  const pool = Array.from({ length: 7 }, () => {
    const m = new Mesh(ringGeo, new MeshBasicMaterial({ color: 0xffffff, transparent: true, opacity: 0, depthWrite: false, blending: AdditiveBlending }));
    m.rotation.order = 'ZXY';
    rings.add(m);
    return { mesh: m, born: -1e9 };
  });

  // Soft round sprites for lead lights and mist.
  const pointShader = (additive) => new ShaderMaterial({
    transparent: true, depthWrite: false, blending: additive ? AdditiveBlending : NormalBlending,
    uniforms: { time: { value: 0 }, ratio: { value: renderer.getPixelRatio() }, hot: { value: -1 }, glow: { value: 1 } },
    vertexShader: `
      attribute float size; attribute float phase; attribute vec3 tint; attribute float idx;
      uniform float time; uniform float ratio; uniform float hot;
      varying vec3 vTint; varying float vAlpha;
      void main(){
        vTint = tint;
        float tw = 0.62 + 0.38 * sin(time * (0.9 + phase) + phase * 40.0);
        float lit = abs(idx - hot) < 0.5 ? 1.0 : 0.0;
        vAlpha = mix(tw, 1.0, lit);
        gl_PointSize = size * ratio * (1.0 + lit * 1.6) * (0.85 + 0.15 * tw);
        gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
      }`,
    fragmentShader: `
      uniform float glow; varying vec3 vTint; varying float vAlpha;
      void main(){
        vec2 c = gl_PointCoord - 0.5; float d = length(c);
        float core = 1.0 - smoothstep(0.02, 0.2, d);
        float halo = (1.0 - smoothstep(0.0, 0.5, d)) * 0.55;
        float a = (core + halo) * vAlpha * glow;
        if (a < 0.01) discard;
        gl_FragColor = vec4(mix(vTint, vec3(1.0), core * 0.45), a);
      }`
  });
  const lightMat = pointShader(false), mistMat = pointShader(true);
  let lights = null, lightIds = [], lightXY = [];
  let mistPts = null, mistSeed = [];

  let map, W = 1, H = 1, horn = [0, 0], dish = [0, 0];
  const pointer = { x: 0, y: 0, tx: 0, ty: 0 };

  function layout() {
    map = mapper(); W = map.width; H = map.height;
    renderer.setSize(W, H, false);
    camera.left = 0; camera.right = W; camera.top = 0; camera.bottom = -H; camera.updateProjectionMatrix();
    horn = map.at(...HORN); dish = map.at(DISH.x, DISH.y);
    buildLights(); buildMist();
  }

  // Keep lights in open sky: away from the headline and the dish.
  function freeSpot(seed) {
    const intro = document.querySelector('.intro').getBoundingClientRect(), box = hero.getBoundingClientRect();
    const left = Math.min(W * 0.78, intro.right - box.left + 36), top = 14, bottom = H * 0.62;
    const [dx, dy] = dish, rx = DISH.rx * map.s * 1.1, ry = DISH.ry * map.s * 1.6;
    const ca = Math.cos(DISH.angle * Math.PI / 180), sa = Math.sin(DISH.angle * Math.PI / 180);
    if (W - left < 80) return null;
    for (let k = 0; k < 24; k++) {
      const u = hash(seed + ':' + k), v = hash(k + ':' + seed);
      const x = left + u * (W - 24 - left), y = top + v * (bottom - top);
      const u1 = (x - dx) * ca + (y - dy) * sa, v1 = -(x - dx) * sa + (y - dy) * ca;
      if ((u1 / rx) ** 2 + (v1 / ry) ** 2 < 1) continue;       // the dish itself
      if (x > dx - rx * 0.5 && y > dy + ry * 0.3) continue;    // tower and hills
      const [sx, sy] = map.at(1852, 252);
      if (Math.hypot(x - sx, y - sy) < 232 * map.s) continue;  // keep the sun clean
      return [x, y];
    }
    return null;
  }

  function buildLights() {
    if (lights) { sky.remove(lights); lights.geometry.dispose(); }
    const now = Date.now(), items = feed().items.filter(p => now - Date.parse(p.published) < 72 * 3600e3).slice(0, 70);
    const pos = [], size = [], phase = [], tint = [], idx = [];
    lightIds = []; lightXY = [];
    const warm = new Color('#fa632b'), cool = new Color(dark() ? '#e9f4ff' : '#1d5a8f');
    items.forEach((p, i) => {
      const spot = freeSpot(p.id); if (!spot) return;
      const age = (now - Date.parse(p.published)) / 3600e3, fresh = age < 6;
      pos.push(spot[0], -spot[1], 0);
      size.push((fresh ? 24 : 17) + (p.marketplace ? 0 : 6) + Math.min(8, (p.budget_usd || 0) / 300));
      phase.push(hash('p' + p.id) * 3);
      const c = fresh || !p.marketplace ? warm : cool; tint.push(c.r, c.g, c.b);
      idx.push(lightIds.length); lightIds.push(p.id); lightXY.push(spot);
    });
    const g = new BufferGeometry();
    g.setAttribute('position', new Float32BufferAttribute(pos, 3));
    g.setAttribute('size', new Float32BufferAttribute(size, 1));
    g.setAttribute('phase', new Float32BufferAttribute(phase, 1));
    g.setAttribute('tint', new Float32BufferAttribute(tint, 3));
    g.setAttribute('idx', new Float32BufferAttribute(idx, 1));
    lights = new Points(g, lightMat); sky.add(lights);
  }

  function buildMist() {
    if (mistPts) { mist.remove(mistPts); mistPts.geometry.dispose(); }
    const n = Math.round(Math.min(90, W / 14)), pos = [], size = [], phase = [], tint = [], idx = [];
    mistSeed = [];
    const c = new Color(dark() ? '#9fc6e6' : '#ffffff');
    for (let i = 0; i < n; i++) {
      const u = hash('m' + i), v = hash('n' + i);
      mistSeed.push([u, v, 0.2 + hash('s' + i) * 0.8]);
      pos.push(u * W, -(H * (0.72 + v * 0.26)), 0);
      size.push(18 + hash('z' + i) * 42); phase.push(hash('q' + i) * 3); tint.push(c.r, c.g, c.b); idx.push(-5);
    }
    const g = new BufferGeometry();
    g.setAttribute('position', new Float32BufferAttribute(pos, 3));
    g.setAttribute('size', new Float32BufferAttribute(size, 1));
    g.setAttribute('phase', new Float32BufferAttribute(phase, 1));
    g.setAttribute('tint', new Float32BufferAttribute(tint, 3));
    g.setAttribute('idx', new Float32BufferAttribute(idx, 1));
    mistPts = new Points(g, mistMat); mist.add(mistPts);
  }

  // A travelling arc from a lead light down to the feed horn.
  const arcs = [];
  function pickUp(i, t) {
    if (i < 0 || !lightXY[i]) return;
    const [x, y] = lightXY[i], [hx, hy] = horn;
    const mid = new Vector3((x + hx) / 2, -Math.min(y, hy) + 60 + Math.abs(x - hx) * 0.12, 0);
    const curve = new QuadraticBezierCurve3(new Vector3(x, -y, 0), mid, new Vector3(hx, -hy, 0));
    const g = new BufferGeometry().setFromPoints(curve.getPoints(80));
    const line = new Line(g, new LineBasicMaterial({ color: 0xfa632b, transparent: true, opacity: 0.9, depthWrite: false }));
    g.setDrawRange(0, 0); links.add(line);
    arcs.push({ line, born: t, idx: i });
    lightMat.uniforms.hot.value = i;
  }

  let last = 0, lastRing = -1e9, lastPick = 0, running = false, visible = true, raf = 0, focusId = null;
  function frame(ms) {
    raf = requestAnimationFrame(frame);
    const t = ms / 1000; last = t;
    lightMat.uniforms.time.value = t; mistMat.uniforms.time.value = t * 0.5;
    const night = dark();
    lightMat.uniforms.glow.value = night ? 1 : 0.95; mistMat.uniforms.glow.value = night ? 0.18 : 0.28;

    // Ease toward the pointer for a little depth.
    pointer.x += (pointer.tx - pointer.x) * 0.05; pointer.y += (pointer.ty - pointer.y) * 0.05;
    sky.position.set(pointer.x * 10, -pointer.y * 6, 0);
    mist.position.set(-pointer.x * 5 + ((t * 6) % 40) - 20, 0, 0);
    rings.position.set(pointer.x * 2, -pointer.y * 2, 0);

    // Emit a ring every 1.6 s from the feed horn, moving along the dish's line of sight.
    if (t - lastRing > 1.6) {
      const r = pool.find(p => t - p.born > 5.2);
      if (r) { r.born = t; lastRing = t; }
    }
    const s = map.s, ang = DISH.angle * Math.PI / 180, tilt = Math.acos(DISH.ry / DISH.rx);
    for (const r of pool) {
      const k = (t - r.born) / 5.2;
      if (k < 0 || k > 1) { r.mesh.visible = false; continue; }
      const narrow = W < 760, d = k * (narrow ? 260 : 620) * s, grow = (0.18 + k * (narrow ? 0.75 : 1.05)) * DISH.rx * s;
      r.mesh.visible = true;
      r.mesh.position.set(horn[0] + AIM[0] * d, -(horn[1] + AIM[1] * d), 0);
      r.mesh.scale.set(grow, grow, 1);
      r.mesh.rotation.set(tilt + k * 0.25, 0, -ang);
      r.mesh.material.opacity = (night ? 0.6 : 0.8) * (narrow ? 0.55 : 1) * Math.sin(Math.PI * Math.min(1, k * 1.15)) * (1 - k * 0.4);
    }

    // Every few seconds the dish picks up a lead: newest first, then at random.
    if (t - lastPick > 3.4 && lightIds.length) {
      lastPick = t;
      const want = focusId ? lightIds.indexOf(focusId) : -1;
      pickUp(want >= 0 ? want : Math.floor(hash('pick' + Math.floor(t)) * lightIds.length), t);
    }
    for (let i = arcs.length - 1; i >= 0; i--) {
      const a = arcs[i], k = (t - a.born) / 2.4;
      if (k > 1) { links.remove(a.line); a.line.geometry.dispose(); a.line.material.dispose(); arcs.splice(i, 1); if (lightMat.uniforms.hot.value === a.idx) lightMat.uniforms.hot.value = -1; continue; }
      const head = Math.min(81, Math.floor(k * 1.6 * 81)), tail = Math.max(0, Math.floor((k * 1.6 - 0.45) * 81));
      a.line.geometry.setDrawRange(tail, Math.max(0, head - tail));
      a.line.material.opacity = 0.95 * (1 - Math.max(0, k - 0.7) / 0.3);
    }
    renderer.render(scene, camera);
  }

  function run(on) {
    if (on === running) return;
    running = on;
    if (on) raf = requestAnimationFrame(frame); else cancelAnimationFrame(raf);
  }
  const sync = () => run(visible && !document.hidden);

  new IntersectionObserver(([e]) => { visible = e.isIntersecting; sync(); }).observe(hero);
  document.addEventListener('visibilitychange', sync);
  new ResizeObserver(() => layout()).observe(hero);
  hero.addEventListener('pointermove', e => {
    const b = hero.getBoundingClientRect();
    pointer.tx = (e.clientX - b.left) / b.width - 0.5; pointer.ty = (e.clientY - b.top) / b.height - 0.5;
  });
  hero.addEventListener('pointerleave', () => { pointer.tx = pointer.ty = 0; });
  addEventListener('radar:data', () => { buildLights(); lastPick = 0; });
  addEventListener('radar:theme', () => { buildLights(); buildMist(); });
  addEventListener('radar:focus', e => {
    focusId = e.detail || null;
    const i = focusId ? lightIds.indexOf(focusId) : -1;
    if (i >= 0 && running) { lastPick = last; pickUp(i, last); }
  });

  layout();
  sync();
  requestAnimationFrame(() => canvas.classList.add('on'));
}

if (hero && motionOK && !saveData) {
  const go = () => start();
  if (document.readyState === 'complete') go(); else addEventListener('load', go, { once: true });
}
