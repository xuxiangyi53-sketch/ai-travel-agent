/* 地球航行图 —— three.js 实时 3D 地球
   用法：DPGlobe.init({canvas, labels, from:{lat,lng,name}, to:{lat,lng,name}, points:[{lat,lng,name}]}) */
import * as THREE from './vendor/three.module.min.js';

const TEX = {
  day: '/static/journey/earth/earth-blue-marble.jpg',
  night: '/static/journey/earth/earth-night.jpg',
  topo: '/static/journey/earth/earth-topology.png'
};

const SUN = new THREE.Vector3(0.52, 0.50, 0.70).normalize();
const R = 1;

function ll2v(lat, lng, r = R) {
  const phi = (90 - lat) * Math.PI / 180;
  const theta = (lng + 180) * Math.PI / 180;
  return new THREE.Vector3(
    -r * Math.sin(phi) * Math.cos(theta),
    r * Math.cos(phi),
    r * Math.sin(phi) * Math.sin(theta)
  );
}

function glowSprite(color = '#ffd98a', size = 64) {
  const c = document.createElement('canvas');
  c.width = c.height = size;
  const g = c.getContext('2d');
  const grad = g.createRadialGradient(size / 2, size / 2, 0, size / 2, size / 2, size / 2);
  grad.addColorStop(0, 'rgba(255,255,255,1)');
  grad.addColorStop(0.35, color);
  grad.addColorStop(1, 'rgba(0,0,0,0)');
  g.fillStyle = grad;
  g.fillRect(0, 0, size, size);
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  return t;
}

const globeVert = `
varying vec2 vUv;
varying vec3 vN;
varying vec3 vV;
void main(){
  vUv = uv;
  vN = normalize(normalMatrix * normal);
  vec4 mv = modelViewMatrix * vec4(position, 1.0);
  vV = normalize(-mv.xyz);
  gl_Position = projectionMatrix * mv;
}`;

const globeFrag = `
precision highp float;
uniform sampler2D uDay;
uniform sampler2D uNight;
uniform sampler2D uTopo;
uniform vec3 uSun;
uniform float uTime;
uniform float uIntro;
varying vec2 vUv;
varying vec3 vN;
varying vec3 vV;

void main(){
  vec3 n = normalize(vN);
  vec3 v = normalize(vV);
  vec3 sun = normalize(uSun);
  float ndl = dot(n, sun);
  float dayAmt = smoothstep(-0.22, 0.26, ndl);

  vec3 day = texture2D(uDay, vUv).rgb;
  vec3 night = texture2D(uNight, vUv).rgb;
  float lum = dot(day, vec3(0.299, 0.587, 0.114));
  day = mix(vec3(lum), day, 1.12) * vec3(0.97, 1.00, 1.03);

  float lit = clamp(ndl, 0.0, 1.0);
  vec3 col = mix(night * 1.10, day * (0.42 + 0.80 * lit), dayAmt);

  float water = smoothstep(0.03, 0.15, day.b - day.r);
  vec3 hv = normalize(sun + v);
  col += vec3(0.46, 0.68, 0.94) * pow(max(dot(n, hv), 0.0), 60.0) * water * dayAmt * 1.0;

  float topo = texture2D(uTopo, vUv).r;
  col *= 0.95 + 0.09 * topo;

  col *= mix(0.50, 1.0, smoothstep(-0.34, 0.18, ndl));

  float fres = pow(1.0 - max(dot(n, v), 0.0), 3.0);
  col += vec3(0.34, 0.64, 0.92) * fres * 0.55;
  col += vec3(0.64, 0.92, 0.82) * pow(fres, 7.0) * 0.50;

  col = col / (col + vec3(0.90)) * 1.70;
  gl_FragColor = vec4(col, smoothstep(0.0, 1.0, uIntro));
}`;

const atmoVert = `
varying vec3 vNv;
void main(){
  vNv = normalize(normalMatrix * normal);
  gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
}`;

const atmoFrag = `
precision highp float;
varying vec3 vNv;
uniform float uIntro;
void main(){
  float d = 1.0 - dot(vNv, vec3(0.0, 0.0, 1.0));
  float i = pow(clamp(d, 0.0, 1.0), 22.0);
  vec3 c = mix(vec3(0.42, 0.72, 0.98), vec3(0.68, 0.94, 0.86), smoothstep(0.0, 0.3, d));
  gl_FragColor = vec4(c, i * 0.95 * uIntro);
}`;

const atmoFragWide = `
precision highp float;
varying vec3 vNv;
uniform float uIntro;
void main(){
  float d = 1.0 - dot(vNv, vec3(0.0, 0.0, 1.0));
  float i = pow(clamp(d, 0.0, 1.0), 5.0);
  vec3 c = mix(vec3(0.28, 0.50, 0.92), vec3(0.42, 0.78, 0.86), smoothstep(0.0, 0.6, d));
  gl_FragColor = vec4(c, i * 0.62 * uIntro);
}`;

const arcVert = `
varying vec2 vUv;
void main(){
  vUv = uv;
  gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
}`;

const arcFrag = `
precision highp float;
uniform float uTime;
uniform vec3 uColor;
uniform float uIntro;
varying vec2 vUv;
void main(){
  // 沿管线的流动光点
  float t = fract(vUv.x * 2.0 - uTime * 0.28);
  float head = smoothstep(0.0, 0.03, t) * smoothstep(0.16, 0.02, t);
  float base = 0.22 + 0.12 * sin(vUv.x * 26.0 - uTime * 2.2);
  float a = (base + head * 1.5) * uIntro;
  gl_FragColor = vec4(uColor * (0.7 + head * 1.6), a);
}`;

function init(opts) {
  const canvas = opts.canvas;
  const labelLayer = opts.labels;
  const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true, powerPreference: 'high-performance' });
  renderer.setClearAlpha(0);
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  renderer.outputColorSpace = THREE.SRGBColorSpace;

  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(32, 1, 0.1, 100);
  const world = new THREE.Group();
  scene.add(world);

  const loader = new THREE.TextureLoader();
  const texDay = loader.load(TEX.day);
  texDay.colorSpace = THREE.SRGBColorSpace;
  texDay.anisotropy = 4;
  const texNight = loader.load(TEX.night);
  texNight.colorSpace = THREE.SRGBColorSpace;
  const texTopo = loader.load(TEX.topo);

  // 标准 PBR 材质：白天贴图 + 夜景自发光，光照由平行光给出昼夜交界
  const mat = new THREE.MeshStandardMaterial({
    map: texDay,
    roughness: 0.88,
    metalness: 0.0,
    emissiveMap: texNight,
    emissive: new THREE.Color(0xffffff),
    emissiveIntensity: 1.5,
    transparent: true,
    opacity: 0
  });
  const globe = new THREE.Mesh(new THREE.SphereGeometry(R, 128, 128), mat);
  world.add(globe);

  const sunLight = new THREE.DirectionalLight(0xfff2df, 2.6);
  sunLight.position.set(-1.9, 1.15, 2.1);
  scene.add(sunLight);
  const fill = new THREE.DirectionalLight(0x4a6fa8, 0.35);
  fill.position.set(1.6, -1.0, -1.2);
  scene.add(fill);
  scene.add(new THREE.AmbientLight(0x1b2734, 1.0));

  // 外发光：屏幕空间径向渐变（放在球心，球体天然遮住中间，只留边缘光晕）
  function glowTexture(stops) {
    const size = 512, c = document.createElement('canvas');
    c.width = c.height = size;
    const g = c.getContext('2d');
    const grad = g.createRadialGradient(size / 2, size / 2, size * 0.30, size / 2, size / 2, size / 2);
    stops.forEach(st => grad.addColorStop(st[0], st[1]));
    g.fillStyle = grad;
    g.fillRect(0, 0, size, size);
    const t = new THREE.CanvasTexture(c);
    t.colorSpace = THREE.SRGBColorSpace;
    return t;
  }
  const haloTex = glowTexture([
    [0.00, 'rgba(90,150,200,0)'],
    [0.28, 'rgba(96,168,214,0.55)'],
    [0.44, 'rgba(72,132,196,0.34)'],
    [0.72, 'rgba(40,74,140,0.10)'],
    [1.00, 'rgba(0,0,0,0)']
  ]);
  const halo = new THREE.Sprite(new THREE.SpriteMaterial({
    map: haloTex, color: 0xffffff, transparent: true, opacity: 0,
    blending: THREE.AdditiveBlending, depthWrite: false, depthTest: false
  }));
  halo.scale.setScalar(3.05);
  halo.renderOrder = -2;
  scene.add(halo);

  const atmoU = { uIntro: { value: 0 } };
  const atmoInner = new THREE.Mesh(
    new THREE.SphereGeometry(R * 1.006, 96, 96),
    new THREE.ShaderMaterial({
      uniforms: atmoU, vertexShader: atmoVert, fragmentShader: atmoFrag,
      transparent: true, blending: THREE.AdditiveBlending, side: THREE.BackSide, depthWrite: false
    })
  );
  scene.add(atmoInner);

  // 航线层
  const routeGroup = new THREE.Group();
  world.add(routeGroup);
  const markerGroup = new THREE.Group();
  world.add(markerGroup);

  const glowTexGold = glowSprite('rgba(255,217,138,.85)', 96);
  const glowTexTeal = glowSprite('rgba(154,217,201,.8)', 96);

  let state = { from: null, to: null, points: [] };
  let labels = [];
  let arcMesh = null, arcMat = null, pulseRings = [];

  function clearRoute() {
    while (routeGroup.children.length) {
      const o = routeGroup.children.pop();
      o.geometry && o.geometry.dispose();
      o.material && o.material.dispose && o.material.dispose();
    }
    markerGroup.clear();
    pulseRings = [];
    labels.forEach(l => l.el.remove());
    labels = [];
    arcMesh = null; arcMat = null;
  }

  function addMarker(pt, kind) {
    const v = ll2v(pt.lat, pt.lng, R * 1.004);
    const isMain = kind !== 'way';

    const spr = new THREE.Sprite(new THREE.SpriteMaterial({
      map: kind === 'to' ? glowTexGold : glowTexTeal,
      color: 0xffffff, transparent: true, depthWrite: false,
      blending: THREE.AdditiveBlending, opacity: isMain ? 0.95 : 0.6
    }));
    spr.position.copy(v);
    spr.scale.setScalar(isMain ? 0.075 : 0.028);
    markerGroup.add(spr);

    if (isMain) {
      const ring = new THREE.Mesh(
        new THREE.RingGeometry(R * 0.011, R * 0.0155, 32),
        new THREE.MeshBasicMaterial({ color: kind === 'to' ? 0xffd98a : 0x9ad9c9, transparent: true, opacity: 0.9, side: THREE.DoubleSide, depthWrite: false })
      );
      ring.position.copy(v);
      ring.lookAt(v.clone().multiplyScalar(2));
      ring.userData.base = 1;
      markerGroup.add(ring);
      pulseRings.push({ mesh: ring, offset: Math.random() * 2 });
    }

    if (labelLayer && pt.name && kind !== 'way') {
      const el = document.createElement('span');
      el.className = 'dp-globe-label dp-globe-label-' + kind;
      el.innerHTML = '<i></i><b>' + pt.name + '</b><small>' +
        Math.abs(pt.lat).toFixed(1) + '°' + (pt.lat >= 0 ? 'N' : 'S') + ' ' +
        Math.abs(pt.lng).toFixed(1) + '°' + (pt.lng >= 0 ? 'E' : 'W') + '</small>';
      labelLayer.appendChild(el);
      labels.push({ el, v: v.clone(), kind });
    }
    return v;
  }

  function buildArc(a, b) {
    const v1 = ll2v(a.lat, a.lng, R);
    const v2 = ll2v(b.lat, b.lng, R);
    const ang = v1.angleTo(v2);
    const lift = 0.24 + 0.26 * (ang / Math.PI);
    const pts = [];
    const N = 96;
    for (let i = 0; i <= N; i++) {
      const t = i / N;
      const q = new THREE.Quaternion().setFromUnitVectors(v1, v2);
      const p = v1.clone().applyQuaternion(new THREE.Quaternion().slerp(q, t));
      const k = 1 + lift * Math.sin(Math.PI * t);
      pts.push(p.multiplyScalar(k));
    }
    const curve = new THREE.CatmullRomCurve3(pts);
    const geo = new THREE.TubeGeometry(curve, 160, R * 0.0060, 8, false);
    arcMat = new THREE.ShaderMaterial({
      uniforms: { uTime: { value: 0 }, uColor: { value: new THREE.Color(0xffd98a) }, uIntro: { value: 0 } },
      vertexShader: arcVert, fragmentShader: arcFrag,
      transparent: true, blending: THREE.AdditiveBlending, depthWrite: false
    });
    arcMesh = new THREE.Mesh(geo, arcMat);
    routeGroup.add(arcMesh);
  }

  function setData(d) {
    state = { from: null, to: null, points: [], ...d };
    clearRoute();
    const pts = (state.points || []).filter(p => p && isFinite(p.lat) && isFinite(p.lng));
    // 航点先放，主线后放，保证层级
    pts.slice(0, 40).forEach(p => addMarker(p, 'way'));
    if (state.from) addMarker(state.from, 'from');
    if (state.to) addMarker(state.to, 'to');
    if (state.from && state.to) buildArc(state.from, state.to);
    // 让路线正面朝向镜头
    if (state.from && state.to) {
      const mid = ll2v((state.from.lat + state.to.lat) / 2, (state.from.lng + state.to.lng) / 2, 1);
      targetY = Math.atan2(-mid.x, mid.z);
      targetX = 0.18;
      moveT0 = performance.now();
      moveFromY = rotY;
      moveFromX = rotX;
      rotY = moveFromY;
    }
  }

  // ---------- 视角控制 ----------
  let rotY = 0, rotX = 0.16, targetY = null, targetX = null;
  let velY = 0, velX = 0;
  let dragging = false, lastX = 0, lastY = 0, idle = 0, dollyRef = 4.25, userZoomed = false;
  let zoom = 4.25, zoomTarget = 4.25;

  canvas.addEventListener('pointerdown', e => {
    dragging = true; lastX = e.clientX; lastY = e.clientY;
    canvas.setPointerCapture(e.pointerId);
    canvas.style.cursor = 'grabbing';
    idle = 0;
  });
  canvas.addEventListener('pointermove', e => {
    if (!dragging) return;
    const dx = e.clientX - lastX, dy = e.clientY - lastY;
    lastX = e.clientX; lastY = e.clientY;
    velY = dx * 0.0045;
    velX = dy * 0.0032;
    rotY += velY;
    rotX = Math.max(-0.85, Math.min(0.85, rotX + velX));
    idle = 0;
  });
  const endDrag = e => {
    dragging = false;
    canvas.style.cursor = 'grab';
    try { canvas.releasePointerCapture(e.pointerId); } catch (_) { }
  };
  canvas.addEventListener('pointerup', endDrag);
  canvas.addEventListener('pointercancel', endDrag);
  canvas.addEventListener('wheel', e => {
    e.preventDefault();
    userZoomed = true;
    zoomTarget = Math.max(2.6, Math.min(6.0, zoomTarget + e.deltaY * 0.0022));
  }, { passive: false });

  function resize() {
    const w = canvas.clientWidth || canvas.parentElement.clientWidth;
    const h = canvas.clientHeight || canvas.parentElement.clientHeight;
    if (!w || !h) return;
    renderer.setSize(w, h, false);
    camera.aspect = w / h;
    camera.fov = 32;
    camera.updateProjectionMatrix();
    // 让整颗地球（含大气 1.2）稳稳落在框内：竖向按 fov，横向按 aspect
    const halfV = Math.tan((camera.fov * Math.PI / 180) / 2);
    const needV = 1.34 / halfV;
    const needH = 1.30 / (halfV * camera.aspect);
    const fitD = Math.max(needV, needH);
    dollyRef = fitD;
    if (!userZoomed) { zoomTarget = fitD; zoom = zoomTarget; }
  }

  let raf = 0, running = true, t0 = 0, tStart = 0, intro = 0;
  let moveT0 = 0, moveFromY = 0, moveFromX = 0;
  const proj = new THREE.Vector3();
  const camRot = new THREE.Matrix3();

  function frame(now) {
    raf = requestAnimationFrame(frame);
    if (!t0) { t0 = now; tStart = now; }
    const dt = Math.max(0, Math.min(0.05, (now - t0) / 1000));
    t0 = now;
    if (!running) return;

    intro = Math.min(1, (now - tStart) / 1100);
    const ease = intro * intro * (3 - 2 * intro);
    mat.opacity = ease;
    atmoU.uIntro.value = ease;
    halo.material.opacity = 0.85 * ease;

    if (targetY !== null && !dragging) {
      const p = Math.min(1, (now - moveT0) / 1500);
      const e = p * p * (3 - 2 * p);
      let dY = ((targetY - moveFromY + Math.PI) % (Math.PI * 2) + Math.PI * 2) % (Math.PI * 2) - Math.PI;
      rotY = moveFromY + dY * e;
      rotX = moveFromX + (targetX - moveFromX) * e;
      if (p >= 1) { targetY = null; targetX = null; }
    } else if (!dragging) {
      idle += dt;
      rotY += velY; velY *= 0.94;
      rotX += velX; velX *= 0.9;
      rotX = Math.max(-0.85, Math.min(0.85, rotX));
      if (idle > 5.0) rotY += dt * 0.022; // 静止一会儿后缓慢自转
    }

    world.rotation.y = rotY;
    world.rotation.x = rotX;
    zoom += (zoomTarget - zoom) * Math.min(1, dt * 3.2);
    camera.position.set(0, 0, zoom);
    camera.lookAt(0, 0, 0);
    camera.updateMatrixWorld();
    camRot.setFromMatrix4(camera.matrixWorldInverse);

    if (arcMat) { arcMat.uniforms.uTime.value = now / 1000; arcMat.uniforms.uIntro.value = ease; }

    // 脉冲环
    const tsec = now / 1000;
    pulseRings.forEach(p => {
      const k = (tsec * 0.7 + p.offset) % 1;
      p.mesh.scale.setScalar(1 + k * 2.4);
      p.mesh.material.opacity = 0.85 * (1 - k);
    });

    // 标签投影
    const camDir = new THREE.Vector3(0, 0, 1);
    labels.forEach(l => {
      proj.copy(l.v).applyMatrix4(world.matrixWorld);
      const n = proj.clone().normalize();
      const facing = n.dot(camDir) - (zoom - 1) / zoom * 0.06;
      const p = proj.clone().project(camera);
      const x = (p.x * 0.5 + 0.5) * renderer.domElement.clientWidth;
      const y = (-p.y * 0.5 + 0.5) * renderer.domElement.clientHeight;
      const show = facing > 0.06 && intro > 0.6;
      l.el.style.opacity = show ? '1' : '0';
      l.el.style.transform = 'translate3d(' + x.toFixed(1) + 'px,' + y.toFixed(1) + 'px,0)';
    });

    renderer.render(scene, camera);
    if (opts.onFrame) opts.onFrame({ rotY, rotX, zoom });
  }

  if (window.IntersectionObserver) {
    const io = new IntersectionObserver(es => {
      es.forEach(e => { running = e.isIntersecting; if (running) t0 = 0; });
    }, { threshold: 0.05 });
    io.observe(canvas.parentElement);
  }
  window.addEventListener('resize', resize);
  if (window.ResizeObserver) {
    const ro = new ResizeObserver(resize);
    ro.observe(canvas.parentElement);
  }
  resize();
  raf = requestAnimationFrame(frame);

  return {
    setData,
    resize,
    reset() { userZoomed = false; zoomTarget = dollyRef; rotX = 0.16; targetY = null; },
    pause() { running = false; },
    resume() { running = true; t0 = 0; tStart = 0; intro = intro; },
    zoomBy(d) { userZoomed = true; zoomTarget = Math.max(2.6, Math.min(6.0, zoomTarget + d)); },
    destroy() { cancelAnimationFrame(raf); renderer.dispose(); }
  };
}

window.DPGlobe = { init, ll2v };