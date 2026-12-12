/* Wisteria Canopy — Lilac Arbor 同款点云紫藤树冠
 * 1) 地形图决定花池位置与高度  2) 1500×1312 精灵图集做 billboard 点云
 * 3) 摄像机沿闭合样条前进，滚动驱动  4) bloom / 暗角 / 颗粒 / 落花
 * 交互完全照原件：指针推开并点亮花朵、滚动飞入花棚、圆箭头 hover 整场炸成浮光
 */
import * as THREE from './vendor/three.module.min.js';

const A = window.ASSETS || {};
const host = document.querySelector('#valley .js-canvas-container');
const petalCanvas = document.getElementById('petals');
const goBtn = document.getElementById('go');
if (!host) throw new Error('#valley .js-canvas-container missing');

const DEBUG = location.search.includes('wdbg');
const STILL = location.search.includes('wstill');
const FORCE_HOVER = location.search.includes('whover');  // 预览：直接看炸开态   // 截图用：直接进稳定态
const coarse = matchMedia('(max-width: 820px), (pointer: coarse)').matches;
const reduced = matchMedia('(prefers-reduced-motion: reduce)').matches;
const DPR = Math.min(window.devicePixelRatio || 1, 1.5);

/* ---------------- 渲染器 ---------------- */
const renderer = new THREE.WebGLRenderer({ antialias: false, alpha: false, powerPreference: 'high-performance' });
renderer.setPixelRatio(DPR);
renderer.setSize(innerWidth, innerHeight);
renderer.setClearColor(0x09090b, 1);
renderer.outputColorSpace = THREE.SRGBColorSpace;
host.appendChild(renderer.domElement);

const scene = new THREE.Scene();
const camera = new THREE.PerspectiveCamera(32.4, innerWidth / innerHeight, 1, 160);

/* ---------------- 贴图 ---------------- */
const texLoader = new THREE.TextureLoader();
function loadTex(url, srgb = true) {
  return new Promise((res) => {
    texLoader.load(url, (t) => {
      t.colorSpace = srgb ? THREE.SRGBColorSpace : THREE.NoColorSpace;
      t.minFilter = THREE.LinearFilter;
      t.magFilter = THREE.LinearFilter;
      t.generateMipmaps = false;
      t.wrapS = t.wrapT = THREE.ClampToEdgeWrapping;
      res(t);
    }, undefined, () => res(null));
  });
}
const [texA, texB, texTerrain] = await Promise.all([
  loadTex(A.atlas), loadTex(A.atlasB), loadTex(A.terrain, false)
]);

/* ---------------- 地形 → 花朵分布 ---------------- */
const TW = 100, TH = 129;
const terrainData = (() => {
  try {
    const c = document.createElement('canvas');
    c.width = TW; c.height = TH;
    const g = c.getContext('2d', { willReadFrequently: true });
    g.drawImage(texTerrain.image, 0, 0, TW, TH);
    return g.getImageData(0, 0, TW, TH).data;
  } catch (e) { return null; }
})();

const COUNT = coarse ? 80000 : 190000;
const FIELD_X = 150, FIELD_Z = 250, HEIGHT = 22;
const rnd = (a, b) => a + Math.random() * (b - a);

const pos = new Float32Array(COUNT * 3);
const seed = new Float32Array(COUNT * 3);
const pool = new Float32Array(COUNT);
const dispOff = new Float32Array(COUNT * 3);
const sizeMul = new Float32Array(COUNT);

function terrainAt(u, v) {
  if (!terrainData) return 0.65;
  const x = Math.min(TW - 1, Math.max(0, (u * TW) | 0));
  const y = Math.min(TH - 1, Math.max(0, (v * TH) | 0));
  const i = (y * TW + x) * 4;
  return (terrainData[i] * 0.32 + terrainData[i + 1] * 0.5 + terrainData[i + 2] * 0.18) / 255;
}

// 花簇成团：先撒簇心，再在簇心周围长点，才有成片花幕与黑缝
const CLUMPS = coarse ? 900 : 2200;
const clumps = [];
for (let c = 0; c < CLUMPS; c++) {
  let u, v;
  do { u = Math.random(); v = Math.random(); }
  while (Math.random() > 0.28 + 0.9 * Math.abs(u - 0.5) * 2);
  const lum = terrainAt(u, v);
  const edge = Math.abs(u - 0.5) * 2;
  clumps.push({
    x: (u - 0.5) * FIELD_X,
    z: (v - 0.5) * FIELD_Z,
    y: rnd(3, 6) + Math.pow(Math.random(), 0.9) * HEIGHT * (0.45 + 0.9 * lum),
    r: rnd(1.6, 4.6),
    edge,
    lum
  });
}

for (let i = 0; i < COUNT; i++) {
  // 花池：2 丁香紫（主色）、1 粉、0 桃色葡萄、3 叶、4 顶棚层
  const r = Math.random();
  let p;
  if (r < 0.40) p = 2;
  else if (r < 0.68) p = 1;
  else if (r < 0.73) p = 0;
  else if (r < 0.96) p = 3;
  else p = 4;

  const cl = clumps[(Math.random() * CLUMPS) | 0];
  const rr = Math.cbrt(Math.random()) * cl.r;
  const th = Math.random() * Math.PI * 2;
  const ph = Math.acos(rnd(-1, 1));

  const x = cl.x + Math.sin(ph) * Math.cos(th) * rr * 1.1;
  const y = Math.max(0.3, cl.y + Math.cos(ph) * rr * 0.85);
  const z = cl.z + Math.sin(ph) * Math.sin(th) * rr * 1.1;

  pos[i * 3] = x;
  pos[i * 3 + 1] = p === 4 ? rnd(0.2, 2.2) : y;
  pos[i * 3 + 2] = z;

  seed[i * 3] = Math.random();
  seed[i * 3 + 1] = Math.random();
  seed[i * 3 + 2] = Math.random();
  pool[i] = p;

  const a2 = Math.random() * Math.PI * 2, b2 = Math.acos(rnd(-1, 1)), r2 = rnd(14, 52);
  dispOff[i * 3] = Math.sin(b2) * Math.cos(a2) * r2 * 1.33;
  dispOff[i * 3 + 1] = Math.cos(b2) * r2 * 0.62;
  dispOff[i * 3 + 2] = Math.sin(b2) * Math.sin(a2) * r2 * 0.82 - 16;

  sizeMul[i] = p === 0 ? rnd(0.3, 0.62) : p === 3 ? rnd(0.35, 0.95) : rnd(0.5, 1.35);
}

const geo = new THREE.BufferGeometry();
geo.setAttribute('position', new THREE.BufferAttribute(pos, 3));
geo.setAttribute('aSeed', new THREE.BufferAttribute(seed, 3));
geo.setAttribute('aPool', new THREE.BufferAttribute(pool, 1));
geo.setAttribute('aDisp', new THREE.BufferAttribute(dispOff, 3));
geo.setAttribute('aSize', new THREE.BufferAttribute(sizeMul, 1));

const uniforms = {
  uTime: { value: 0 },
  uIntro: { value: 0 },
  uViewHeight: { value: 900 },
  uMouse: { value: new THREE.Vector2(0, 0) },
  uPress: { value: 0 },
  uDisp: { value: 0 },
  uDispTarget: { value: new THREE.Vector3() },
  uForward: { value: new THREE.Vector3(0, 0, -1) },
  uAtlasA: { value: texA },
  uAtlasB: { value: texB }
};

const material = new THREE.ShaderMaterial({
  uniforms,
  transparent: true,
  depthWrite: false,
  depthTest: false,
  blending: THREE.NormalBlending,
  vertexShader: /* glsl */`
    attribute vec3 aSeed;
    attribute float aPool;
    attribute vec3 aDisp;
    attribute float aSize;
    uniform float uTime, uIntro, uViewHeight, uPress, uDisp;
    uniform vec2 uMouse;
    uniform vec3 uDispTarget, uForward;
    varying vec2 vCell;
    varying float vAlpha, vHover, vPool, vDisp, vMirror;

    void main(){
      vec3 p = position;
      float isLeaf  = step(2.5, aPool) * step(aPool, 3.5);
      float isFloor = step(3.5, aPool);

      float d0 = length(p - cameraPosition);
      float grow = clamp(1.0 - (d0 - 5.0) / 75.0, 0.0, 1.0);
      grow *= smoothstep(0.0, 0.5, uIntro);

      float d = smoothstep(0.0, 1.0, uDisp);
      p = mix(p, uDispTarget + uForward * 36.0 + aDisp, d);

      float r = 0.86 * aSize * (1.0 + 0.3 * aSeed.z);
      r *= mix(0.35, 1.0, grow);
      r *= mix(1.0, 1.45, d);
      r *= 1.0 - 0.5 * isLeaf * d;

      vec4 mv = modelViewMatrix * vec4(p, 1.0);
      float dcam = max(0.4, -mv.z);

      vec4 clip = projectionMatrix * mv;
      vec2 ndc = clip.xy / max(0.001, abs(clip.w));
      vec2 delta = ndc - uMouse;
      float md = length(delta);
      float push = (1.0 - smoothstep(0.0, 0.26, md)) * uPress * (1.0 - isLeaf * d);
      mv.xy += normalize(delta + vec2(1e-4)) * push * dcam * 0.05;

      gl_Position = projectionMatrix * mv;
      gl_PointSize = clamp(uViewHeight * r / dcam, 0.0, 640.0) * (1.0 + push * 0.95);

      vHover = (1.0 - smoothstep(0.0, 0.19, md)) * uPress * (1.0 - isLeaf);
      vPool = aPool;
      vDisp = d;
      vAlpha = grow * (1.0 - smoothstep(62.0, 118.0, dcam)) * (1.0 - 0.55 * isLeaf * d);
      vAlpha *= smoothstep(6.0, 16.0, dcam);   // 炸开时别糊在脸上

      float col, row;
      if (isFloor > 0.5)      { row = 6.0; col = floor(aSeed.x * 8.0); }
      else if (isLeaf > 0.5)  { row = 5.0; col = floor(aSeed.y * 8.0); }
      else if (aPool < 0.5)   { row = aSeed.x < 0.5 ? 0.0 : 1.0; col = floor(aSeed.y * 8.0); }
      else if (aPool < 1.5)   { row = 1.0; col = floor(aSeed.y * 8.0); }
      else                    { row = aSeed.z < 0.26 ? 3.0 : 2.0; col = floor(aSeed.y * 8.0); }

      vCell = vec2(col, row);
      vMirror = step(0.52, aSeed.x);
    }
  `,
  fragmentShader: /* glsl */`
    uniform sampler2D uAtlasA, uAtlasB;
    uniform float uTime;
    varying vec2 vCell;
    varying float vAlpha, vHover, vPool, vDisp, vMirror;

    float hash(vec2 p){ return fract(sin(dot(p, vec2(41.3, 289.1))) * 43758.5453); }

    void main(){
      vec2 cellSize = vec2(1.0 / 8.0, 1.0 / 7.0);
      vec2 local = gl_PointCoord - 0.5;

      float isLeaf  = step(2.5, vPool) * step(vPool, 3.5);
      float isFloor = step(3.5, vPool);
      float free = max(isLeaf, isFloor);

      float ang = hash(vCell + vPool) * 6.2831 * free;
      ang += sin(uTime * 0.5 + vCell.x * 3.1 + vCell.y) * 0.012 * (1.0 - free);
      float c = cos(ang), s = sin(ang);
      local = mat2(c, -s, s, c) * local;
      if (abs(local.x) > 0.5 || abs(local.y) > 0.5) discard;

      vec2 uv = (vCell + 0.5) * cellSize + local * cellSize;
      uv.y = 1.0 - uv.y;
      vec4 col = vMirror > 0.5 ? texture2D(uAtlasB, uv) : texture2D(uAtlasA, uv);

      if (col.a < 0.03) discard;

      // 点亮：指针附近的花发光
      vec3 rgb = col.rgb * 1.45 * (1.0 + vHover * 1.15);
      // 压一点灰、提一点饱和，颜色才像原件那样浓
      float lum = dot(rgb, vec3(0.299, 0.587, 0.114));
      rgb = mix(vec3(lum), rgb, 1.35);
      rgb *= mix(1.0, 1.35, vDisp);

      gl_FragColor = vec4(rgb, col.a * vAlpha * (1.0 + vHover * 0.2));
    }
  `
});

if (DEBUG) {
  material.fragmentShader = `varying vec2 vCell; varying float vAlpha, vHover, vPool, vDisp, vMirror;
    void main(){ if (vAlpha < 0.02) discard; gl_FragColor = vec4(1.0, 0.2, 0.8, 1.0); }`;
}
const points = new THREE.Points(geo, material);
points.frustumCulled = false;
scene.add(points);

/* ---------------- 后期：bloom / 暗角 / 颗粒 ---------------- */
const rtScene = new THREE.WebGLRenderTarget(1, 1, { type: THREE.HalfFloatType, depthBuffer: false });
const rtBlurA = new THREE.WebGLRenderTarget(1, 1, { type: THREE.HalfFloatType, depthBuffer: false });
const rtBlurB = new THREE.WebGLRenderTarget(1, 1, { type: THREE.HalfFloatType, depthBuffer: false });

const quadGeo = new THREE.PlaneGeometry(2, 2);
const quadCam = new THREE.OrthographicCamera(-1, 1, 1, -1, 0, 1);
const quadMesh = new THREE.Mesh(quadGeo);
const quadScene = new THREE.Scene();
quadScene.add(quadMesh);

const brightMat = new THREE.ShaderMaterial({
  uniforms: { tMap: { value: null }, uThreshold: { value: 0.22 } },
  vertexShader: 'varying vec2 vUv; void main(){ vUv = uv; gl_Position = vec4(position.xy, 0.0, 1.0); }',
  fragmentShader: /* glsl */`
    uniform sampler2D tMap; uniform float uThreshold; varying vec2 vUv;
    void main(){
      vec3 c = texture2D(tMap, vUv).rgb;
      float l = dot(c, vec3(0.299, 0.587, 0.114));
      float w = smoothstep(uThreshold, uThreshold + 0.35, l);
      gl_FragColor = vec4(c * w, 1.0);
    }`
});
const blurMat = new THREE.ShaderMaterial({
  uniforms: { tMap: { value: null }, uDir: { value: new THREE.Vector2(1, 0) }, uRes: { value: new THREE.Vector2(1, 1) } },
  vertexShader: 'varying vec2 vUv; void main(){ vUv = uv; gl_Position = vec4(position.xy, 0.0, 1.0); }',
  fragmentShader: /* glsl */`
    uniform sampler2D tMap; uniform vec2 uDir, uRes; varying vec2 vUv;
    void main(){
      vec2 px = uDir / uRes;
      vec3 sum = texture2D(tMap, vUv).rgb * 0.227027;
      sum += texture2D(tMap, vUv + px * 1.3846).rgb * 0.316216;
      sum += texture2D(tMap, vUv - px * 1.3846).rgb * 0.316216;
      sum += texture2D(tMap, vUv + px * 3.2308).rgb * 0.070270;
      sum += texture2D(tMap, vUv - px * 3.2308).rgb * 0.070270;
      gl_FragColor = vec4(sum, 1.0);
    }`
});
const compMat = new THREE.ShaderMaterial({
  uniforms: {
    tScene: { value: null }, tBloom: { value: null },
    uTime: { value: 0 }, uVignette: { value: 1 }, uChroma: { value: 1 }, uRes: { value: new THREE.Vector2(1, 1) }
  },
  vertexShader: 'varying vec2 vUv; void main(){ vUv = uv; gl_Position = vec4(position.xy, 0.0, 1.0); }',
  fragmentShader: /* glsl */`
    uniform sampler2D tScene, tBloom; uniform float uTime, uVignette, uChroma; uniform vec2 uRes;
    varying vec2 vUv;
    float hash(vec2 p){ return fract(sin(dot(p, vec2(12.9898, 78.233))) * 43758.5453); }
    void main(){
      vec2 uv = vUv;
      vec2 d = uv - 0.5;
      // 轻微色散
      float ca = 0.0016 * uChroma;
      vec3 col;
      col.r = texture2D(tScene, uv + d * ca).r;
      col.g = texture2D(tScene, uv).g;
      col.b = texture2D(tScene, uv - d * ca).b;
      vec3 bloom = texture2D(tBloom, uv).rgb;
      col += bloom * 1.15;
      // 暗角
      float v = smoothstep(1.18 * uVignette, 0.30 * uVignette, length(d * vec2(1.06, 1.0)) * 1.42);
      col *= mix(0.45, 1.0, v);
      // 颗粒
      float g = hash(uv * uRes + fract(uTime) * 133.0) - 0.5;
      col += g * 0.032;
      // 线性 → sRGB（合成在 ShaderMaterial 里，three 不会自动转换）
      col = pow(max(col, 0.0), vec3(0.4545));
      gl_FragColor = vec4(col, 1.0);
    }`
});

function blit(mat, target) {
  quadMesh.material = mat;
  renderer.setRenderTarget(target);
  renderer.render(quadScene, quadCam);
}

/* ---------------- 摄像机路径 ---------------- */
// 直线推进：滚多少走多少，没有左右摇摆
const path = new THREE.CatmullRomCurve3([
  new THREE.Vector3(0.0, 5.2, 78),
  new THREE.Vector3(-0.8, 5.4, 52),
  new THREE.Vector3(0.6, 5.0, 26),
  new THREE.Vector3(-0.5, 5.3, 0),
  new THREE.Vector3(0.7, 5.1, -26),
  new THREE.Vector3(-0.6, 5.4, -52),
  new THREE.Vector3(0.4, 5.2, -76)
], false, 'catmullrom', 0.2);

const pathLen = path.getLength();
const camPos = new THREE.Vector3();
const camLook = new THREE.Vector3();
const tmpA = new THREE.Vector3();
const tmpB = new THREE.Vector3();

let progress = 0;          // 0..1 路径进度
let progressSmooth = 0;
let scrollN = 0;           // 页面滚动 0..1
let idle = 0;              // 自漂移
let intro = 0;
let hover = 0;
let hoverTarget = 0;
let disp = 0;
const mouse = { x: 0, y: 0, ax: 0, ay: 0 };

/* ---------------- 落花 ---------------- */
let petals = null;
function initPetals() {
  if (!petalCanvas) return;
  const ctx = petalCanvas.getContext('2d');
  const COLORS = [
    ['#c93a7c', '#ffc2de'], ['#d8466e', '#ffd0d9'], ['#7c4ad0', '#e0cbff'],
    ['#e2804a', '#ffdcb4'], ['#b0378f', '#ffb3e0']
  ];
  const BLURS = [0, 1.5, 4, 8];

  function makeSprite(deep, light, blur) {
    const S = 64, P = 20, size = S + P * 2;
    const c = document.createElement('canvas');
    c.width = c.height = size;
    const g = c.getContext('2d');
    g.translate(size / 2, size / 2);
    if (blur) g.filter = `blur(${blur}px)`;
    const grd = g.createLinearGradient(0, -S / 2, 0, S / 2);
    grd.addColorStop(0, light);
    grd.addColorStop(1, deep);
    g.fillStyle = grd;
    g.beginPath();
    g.moveTo(0, -0.48 * S);
    g.bezierCurveTo(0.42 * S, -0.2 * S, 0.3 * S, 0.42 * S, 0, 0.5 * S);
    g.bezierCurveTo(-0.3 * S, 0.42 * S, -0.42 * S, -0.2 * S, 0, -0.48 * S);
    g.closePath();
    g.fill();
    return c;
  }

  const sprites = COLORS.map(([d, l]) => BLURS.map((b) => makeSprite(d, l, b)));
  const n = Math.round(Math.min(84, Math.max(32, innerWidth * innerHeight / 18000)));
  const list = [];
  for (let i = 0; i < n; i++) list.push(spawn(true));

  function spawn(init) {
    const z = Math.random();
    return {
      x: Math.random() * innerWidth,
      y: init ? Math.random() * innerHeight : -60 - Math.random() * 270,
      z,
      size: 9 + z * z * 44,
      vy: 12 + z * 30 + Math.random() * 8,
      vx: 0,
      swayA: 8 + Math.random() * 16,
      swayF: 0.5 + Math.random() * 0.9,
      phase: Math.random() * 6.28,
      spin: (Math.random() - 0.5) * 1.6,
      rot: Math.random() * 6.28,
      flip: 1.2 + Math.random() * 2.2,
      flipP: Math.random() * 6.28,
      ci: (Math.random() * COLORS.length) | 0,
      alpha: (0.6 + z * 0.4) * (reduced ? 1 : 1)
    };
  }

  return {
    resize() {
      petalCanvas.width = innerWidth * Math.min(2, devicePixelRatio || 1);
      petalCanvas.height = innerHeight * Math.min(2, devicePixelRatio || 1);
      petalCanvas.style.width = innerWidth + 'px';
      petalCanvas.style.height = innerHeight + 'px';
      ctx.setTransform(petalCanvas.width / innerWidth, 0, 0, petalCanvas.height / innerHeight, 0, 0);
    },
    draw(dt, t, gust) {
      ctx.clearRect(0, 0, innerWidth, innerHeight);
      const mx = mouse.ax, my = mouse.ay;
      for (const p of list) {
        // 指针视差
        const px = -(mx - 0.5) * 60 * (0.2 + p.z);
        const py = -(my - 0.5) * 34 * (0.2 + p.z);
        // 阵风（hover 圆箭头时向外吹）
        const cx = innerWidth / 2, cy = innerHeight / 2;
        const dx = p.x - cx, dy = p.y - cy;
        const dl = Math.max(1, Math.hypot(dx, dy));
        p.vx += (dx / dl) * 260 * gust * dt * (0.4 + p.z);
        p.vy += (dy / dl) * 160 * gust * dt * (0.4 + p.z);
        p.vx *= 1 - Math.min(1, dt * 2.2);
        p.vy *= 1 - Math.min(1, dt * 2.2);

        p.y += (p.vy * (1 + gust * 0.6) * dt);
        p.x += (p.vx + Math.sin(t * p.swayF + p.phase) * p.swayA * dt * 2.2) * 1;
        p.rot += p.spin * dt;
        p.flipP += p.flip * dt;

        if (p.y > innerHeight + 80 || p.x < -120 || p.x > innerWidth + 120) {
          Object.assign(p, spawn(false));
          continue;
        }

        const fl = Math.abs(Math.cos(p.flipP));
        const blur = p.z > 0.88 ? 3 : p.z > 0.72 ? 2 : p.z < 0.12 ? 1 : 0;
        const img = sprites[p.ci][blur];
        const sx = p.size * (0.25 + 0.75 * fl);
        ctx.save();
        ctx.globalAlpha = p.alpha * (0.55 + 0.45 * fl) * Math.min(1, intro * 1.2);
        ctx.translate(p.x + px, p.y + py);
        ctx.rotate(p.rot);
        ctx.drawImage(img, -sx / 2, -p.size / 2, sx, p.size);
        ctx.restore();
      }
    }
  };
}
petals = initPetals();
if (petals) petals.resize();

/* ---------------- 尺寸 ---------------- */
function resize() {
  const w = innerWidth, h = innerHeight;
  renderer.setSize(w, h);
  camera.aspect = w / h;
  camera.updateProjectionMatrix();
  rtScene.setSize(w * DPR * 0.92, h * DPR * 0.92);
  const bw = Math.max(64, (w * DPR) / 4), bh = Math.max(64, (h * DPR) / 4);
  rtBlurA.setSize(bw, bh);
  rtBlurB.setSize(bw, bh);
  uniforms.uViewHeight.value = h * DPR / (2 * Math.tan(camera.fov * Math.PI / 360));
  compMat.uniforms.uRes.value.set(w * DPR, h * DPR);
  blurMat.uniforms.uRes.value.set(bw, bh);
  petals && petals.resize();
}
addEventListener('resize', resize);
resize();

/* ---------------- 输入 ---------------- */
const setMouse = (cx, cy) => {
  mouse.x = cx / innerWidth;
  mouse.y = cy / innerHeight;
};
let press = 0, pressTarget = 0;
addEventListener('pointermove', (e) => { setMouse(e.clientX, e.clientY); pressTarget = 1; }, { passive: true });
addEventListener('pointerleave', () => { pressTarget = 0; });
addEventListener('blur', () => { pressTarget = 0; });

// 预览钩子：?wpush=0.5,0.4 把指针钉在某个位置，看推开+点亮
const wpush = new URLSearchParams(location.search).get('wpush');
if (wpush) {
  const [px, py] = wpush.split(',').map(Number);
  mouse.x = mouse.ax = px; mouse.y = mouse.ay = py;
  press = pressTarget = 1;
}

function onScroll() {
  const max = Math.max(1, document.documentElement.scrollHeight - innerHeight);
  scrollN = Math.min(1, Math.max(0, scrollY / max));
}
addEventListener('scroll', onScroll, { passive: true });
onScroll();

if (goBtn) {
  const on = () => { hoverTarget = 1; };
  const off = () => { hoverTarget = 0; };
  goBtn.addEventListener('pointerenter', on);
  goBtn.addEventListener('pointerleave', off);
  goBtn.addEventListener('focus', on);
  goBtn.addEventListener('blur', off);
}

/* ---------------- 主循环 ---------------- */
const clock = new THREE.Clock();

function frame() {
  requestAnimationFrame(frame);
  const dt = Math.min(0.05, clock.getDelta());
  const t = clock.elapsedTime;

  intro = STILL ? 1 : Math.min(1, intro + dt / (reduced ? 0.4 : 1.8));
  uniforms.uIntro.value = intro * intro * (3 - 2 * intro);

  if (FORCE_HOVER) hoverTarget = 1;
  hover += (hoverTarget - hover) * Math.max(STILL ? 1 : 0, Math.min(1, dt * 2.5));
  press += (pressTarget - press) * Math.min(1, dt * 3);
  uniforms.uPress.value = press;
  disp += (hover - disp) * Math.max(STILL ? 1 : 0, Math.min(1, dt * 3));
  uniforms.uDisp.value = disp * disp * (3 - 2 * disp);

  mouse.ax += (mouse.x - mouse.ax) * Math.min(1, dt * 9);
  mouse.ay += (mouse.y - mouse.ay) * Math.min(1, dt * 9);
  // 画布被 CSS 上下翻转，屏幕 y 要反着传给 shader
  uniforms.uMouse.value.set(mouse.ax * 2 - 1, mouse.ay * 2 - 1);

  // 滚动推进 + 自漂移
  progress = Math.min(0.999, scrollN);
  progressSmooth += (progress - progressSmooth) * Math.min(1, dt * 4);
  const s = ((progressSmooth % 1) + 1) % 1;

  path.getPointAt(s, camPos);
  path.getPointAt(Math.min(0.999, s + 0.03), camLook);
  if (STILL) camera.position.copy(camPos); else camera.position.lerp(camPos, Math.min(1, dt * 6));
  if (STILL) tmpA.copy(camLook); else tmpA.lerp(camLook, Math.min(1, dt * 5));
  camera.lookAt(tmpA.x, tmpA.y + 1.2, tmpA.z);
  camera.fov = 32.4 * (1 + disp * 0.5);
  camera.updateProjectionMatrix();

  uniforms.uDispTarget.value.copy(camera.position);
  camera.getWorldDirection(uniforms.uForward.value);
  uniforms.uTime.value = t;

  if (DEBUG) {
    if (!window.__dbg) {
      window.__dbg = 0;
    }
    window.__dbg++;
    if (window.__dbg === 200) {
      let nin = 0, near = 0;
      const v = new THREE.Vector3();
      for (let i = 0; i < COUNT; i++) {
        v.set(pos[i*3], pos[i*3+1], pos[i*3+2]);
        const d = v.distanceTo(camera.position);
        if (d < 60) near++;
        v.project(camera);
        if (Math.abs(v.x) < 1 && Math.abs(v.y) < 1 && v.z > -1 && v.z < 1) nin++;
      }
      console.log('DBG cam', camera.position.toArray().map(n=>n.toFixed(1)).join(','));
      console.log('DBG inFrustum', nin, 'near60', near, 'count', COUNT, 'intro', uniforms.uIntro.value.toFixed(2));
    }
    renderer.setRenderTarget(null);
    renderer.clear();
    renderer.render(scene, camera);
    return;
  }
  // 场景 → bloom
  renderer.setRenderTarget(rtScene);
  renderer.clear();
  renderer.render(scene, camera);

  brightMat.uniforms.tMap.value = rtScene.texture;
  blit(brightMat, rtBlurA);
  blurMat.uniforms.tMap.value = rtBlurA.texture;
  blurMat.uniforms.uDir.value.set(1, 0);
  blit(blurMat, rtBlurB);
  blurMat.uniforms.tMap.value = rtBlurB.texture;
  blurMat.uniforms.uDir.value.set(0, 1);
  blit(blurMat, rtBlurA);

  compMat.uniforms.tScene.value = rtScene.texture;
  compMat.uniforms.tBloom.value = rtBlurA.texture;
  compMat.uniforms.uTime.value = t;
  compMat.uniforms.uChroma.value = Math.min(1, Math.max(0.4, 1 - (1 - (innerWidth - 768) / 672) * 0.6));
  compMat.uniforms.uVignette.value = 1 + Math.min(0.5, disp * 0.4);
  blit(compMat, null);

  petals && petals.draw(dt, t, disp);
}

frame();