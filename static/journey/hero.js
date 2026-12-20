/* 旅程卡片叙事 · 首屏（海岸卡机制，接入真实 cards_json） */
(function () {
  var hero = document.getElementById('jHero');
  if (!hero) return;
  var stage = hero.querySelector('.j-stage');
  var cardsEl = hero.querySelector('#jCards');
  var headlineEl = hero.querySelector('.j-headline');
  var textEl = hero.querySelector('#jText');
  var cueEl = hero.querySelector('.j-cue');

  var W = 0, H = 0, cw = 190, step = 0;
  var cards = [];
  var DATA = [];

  var reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  /* ---------- 静态片单：全国城市景点，与查询无关 ---------- */
  var SITES = [
    { city: '北京', name: '故宫',     tag: '中轴线 · 雪后',      img: '/static/journey/sights/gugong.jpg' },
    { city: '杭州', name: '西湖',     tag: '雷峰塔 · 晨雾',      img: '/static/journey/sights/xihu.jpg' },
    { city: '西安', name: '兵马俑',   tag: '一号坑 · 陶俑',      img: '/static/journey/sights/bingmayong.jpg' },
    { city: '敦煌', name: '鸣沙山',   tag: '月牙泉 · 沙丘',      img: '/static/journey/sights/mingshashan.jpg' },
    { city: '张家界', name: '武陵源', tag: '石英砂岩峰林',       img: '/static/journey/sights/zhangjiajie.jpg' },
    { city: '厦门', name: '鼓浪屿',   tag: '红顶 · 海',          img: '/static/journey/sights/gulangyu.jpg' },
    { city: '重庆', name: '洪崖洞',   tag: '吊脚楼 · 夜景',      img: '/static/journey/sights/hongyadong.jpg' },
    { city: '桂林', name: '漓江',     tag: '竹筏 · 喀斯特',      img: '/static/journey/sights/lijiang.jpg' },
    { city: '拉萨', name: '布达拉宫', tag: '红宫 · 白宫',        img: '/static/journey/sights/budala.jpg' },
    { city: '上海', name: '外滩',     tag: '陆家嘴 · 夜色',      img: '/static/journey/sights/waitan.jpg' },
    { city: '成都', name: '宽窄巷子', tag: '老城 · 天际线',      img: '/static/journey/city/chengdu.jpg' },
    { city: '大理', name: '洱海',     tag: '环海西路 · 苍山',    img: '/static/journey/city/dali.jpg' }
  ];

  /* ---------- 建卡 ---------- */
  function build() {
    cardsEl.innerHTML = '';
    cards = [];
    DATA.forEach(function (d, i) {
      var el = document.createElement('article');
      el.className = 'j-card' + (d.city === '上海' || d.city === '重庆' || d.city === '拉萨' ? ' is-night' : '');
      var ph = document.createElement('div');
      ph.className = 'j-ph';
      if (d.img) ph.style.backgroundImage = 'url("' + d.img.replace(/"/g, '') + '")';
      else ph.style.background = 'linear-gradient(150deg,#4A4E5A,#2B2F39)';
      var sh = document.createElement('div'); sh.className = 'j-shade';
      var bd = document.createElement('div'); bd.className = 'j-badge'; bd.textContent = d.city;
      var meta = document.createElement('div'); meta.className = 'j-meta';
      var nm = document.createElement('div'); nm.className = 'j-name'; nm.textContent = d.name;
      var sb = document.createElement('div'); sb.className = 'j-sub'; sb.textContent = d.tag || '';
      meta.appendChild(nm); meta.appendChild(sb);
      el.appendChild(ph); el.appendChild(sh); el.appendChild(bd); el.appendChild(meta);
      el.addEventListener('click', function () {
        var t = document.getElementById('planner');
        if (t) t.scrollIntoView({ behavior: 'smooth', block: 'start' });
      });
      cardsEl.appendChild(el);
      cards.push({ el: el, x: 0, y: 0, r: 0, op: 0, w: .055 + (i % 4) * .008 });
    });
    measure();
    if (reduce) return;
    var f = poseFan(0);
    for (var i = 0; i < cards.length; i++) {
      var t = poseFan(i);
      cards[i].x = t.x; cards[i].y = t.y; cards[i].r = t.r; cards[i].op = t.op;
    }
  }

  function measure() {
    W = window.innerWidth; H = window.innerHeight;
    var mobile = W < 820 && W < H * 1.1;
    cw = mobile ? Math.min(W * .26, H * .19) : Math.min(W / 1440, H / 780) * 190;
    document.documentElement.style.setProperty('--j-cw', cw.toFixed(2));
  }

  /* ---------- 姿态 ---------- */
  function poseFan(i) {
    var mobile = W < 820 && W < H * 1.1;
    var R = mobile ? W * 1.35 : 1250 * W / 1440;
    var st = 2 * Math.asin(Math.min(1, 1.05 * cw / (2 * R)));
    var th = (i - 2.5) * st;
    var cx = mobile ? W * .5 : W * .55;
    var cy = H * .85 + R;
    var x = cx + R * Math.sin(th) - (mobile ? 0 : W * .02);
    var y = cy - R * Math.cos(th) + (mobile ? cw * .2 : 0);
    return { x: x, y: y, r: th * 180 / Math.PI, op: 1, sc: mobile ? .94 : .9 };
  }
  var SC_D = [[.05, .30, -19], [.15, .74, -11], [.94, .26, 13], [.85, .74, 11],
              [.30, .96, -8], [.70, .98, 7], [.06, .58, -14], [.96, .52, 15],
              [.22, .15, -9], [.80, .13, 8], [.40, 1.08, -5], [.58, .04, 4]];
  var SC_M = [[.04, .40, -18], [.42, .50, 9], [.96, .38, 15], [.16, .70, -12], [.78, .78, 8], [.50, .96, 0],
              [.06, .92, -14], [.52, .14, 0], [.70, .26, 8], [.94, .86, 12], [.20, .24, -12], [.66, .62, 6]];
  function poseScatter(i) {
    var mobile = W < 820 && W < H * 1.1;
    var s = (mobile ? SC_M : SC_D)[i % 12];
    return { x: s[0] * W, y: s[1] * H, r: s[2], op: 1, sc: mobile ? .86 : .8 };
  }
  function posePile(i) {
    return {
      x: W * .5 + ((i % 3) - 1) * cw * .08,
      y: H * .60 + (((i * 7) % 5) - 2) * cw * .04,
      r: (i % 2 ? 1 : -1) * (4 + i * 1.3), op: 1
    };
  }
  function poseWheel(i, rot) {
    var mobile = W < 820 && W < H * 1.1;
    var R = mobile ? W * 1.05 : W * 1.3;
    var slot = (((i + rot) % 12) + 12) % 12 - 5.5;
    var st = 2 * Math.asin(Math.min(1, 1.05 * cw / (2 * R)));
    var a = slot * st;
    var cx = W * .5, cy = (mobile ? H * .58 : H * .57) + R;
    var deg = a * 180 / Math.PI;
    return { x: cx + R * Math.sin(a), y: cy - R * Math.cos(a), r: deg, op: Math.abs(deg) < (mobile ? 46 : 62) ? 1 : 0 };
  }
  function poseGrid(i) {
    var mobile = W < 820 && W < H * 1.1;
    var cols = mobile ? 3 : 6, rows = mobile ? 4 : 2, sc = mobile ? .8 : .95;
    var gx = mobile ? W * .315 : Math.min(W / cols, cw * 1.18);
    var gy = cw * 1.42 * sc * (mobile ? 1.12 : 1.02);
    var c = i % cols, r = Math.floor(i / cols);
    return {
      x: W * .5 - (cols - 1) * gx / 2 + c * gx,
      y: (mobile ? H * .55 : H * .58) - (rows - 1) * gy / 2 + r * gy,
      r: 0, op: 1, sc: sc
    };
  }
  function lerp(a, b, t) {
    var sa = a.sc || 1, sb = b.sc || 1;
    return { x: a.x + (b.x - a.x) * t, y: a.y + (b.y - a.y) * t, r: a.r + (b.r - a.r) * t,
             op: a.op + (b.op - a.op) * t, sc: sa + (sb - sa) * t };
  }
  function target(i, p) {
    var fan = poseFan(i), sc = poseScatter(i), pi = posePile(i);
    if (p <= .004) return fan;
    if (p < .095) return lerp(fan, sc, ease(p, .004, .091));
    if (p < .22) return sc;
    if (p < .34) { var a = lerp(sc, pi, ease(p, .22, .12)); if (i > 7) a.op = Math.min(1, (p - .22) / .12); return a; }
    if (p < .46) return lerp(pi, poseWheel(i, 0), ease(p, .34, .12));
    if (p < .62) return poseWheel(i, -2 * ease(p, .46, .16));
    if (p < .86) return poseWheel(i, -2);
    if (p < .98) return lerp(poseWheel(i, -2), poseGrid(i), ease(p, .84, .11));
    return poseGrid(i);
  }
  function ease(p, from, span) {
    var t = Math.min(1, Math.max(0, (p - from) / span));
    return t < .5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2;
  }

  /* ---------- 主循环 ---------- */
  var TEXTS = [
    { a: .20, b: .25, h: '十二个地方<br><em>摊开在一条弧线上</em>', s: '从故宫的雪到洱海的风，先挑一处' },
    { a: .27, b: .45, h: '先收拢<br><em>再按季节排开</em>', s: '冬天往南走，夏天往高处走' },
    { a: .47, b: .85, h: '沿弧线走一遍<br><em>挑一个你想去的地方</em>', s: '点任意一张，直接开始排行程' },
    { a: .86, b: .93, h: '落成十二格<br><em>开始排第一天</em>', s: '目的地定了，剩下的交给它' }
  ];
  var lastText = -1;
  var raf = 0;
  var FIXED = (function () {
    var m = /[?&]jp=([\d.]+)/.exec(location.search);
    return m ? Math.min(1, Math.max(0, parseFloat(m[1]))) : null;
  })();
  function heroInView() {
    if (!H) measure();
    var rect = hero.getBoundingClientRect();
    return rect.bottom > 0 && rect.top < H;
  }

  function frame() {
    if (!heroInView()) {
      raf = 0;
      return;
    }
    var rect = hero.getBoundingClientRect();
    var total = hero.offsetHeight - H;
    var p = FIXED !== null ? FIXED : (total > 0 ? Math.min(1, Math.max(0, -rect.top / total)) : 0);
    var instant = FIXED !== null;

    var fade = 1 - Math.min(1, Math.max(0, (p - .01) / .06));
    if (headlineEl) {
      headlineEl.style.opacity = fade.toFixed(3);
      headlineEl.style.transform = 'translateY(' + (-p * H * .6).toFixed(1) + 'px)';
    }
    if (textEl) {
      var best = 0, bestScore = -1;
      for (var t2 = 0; t2 < TEXTS.length; t2++) {
        var T = TEXTS[t2];
        var s2 = Math.min(1, Math.max(0, (p - T.a) / .045)) * (T.b >= 1 ? 1 : Math.min(1, Math.max(0, (T.b - p) / .045)));
        if (s2 > bestScore) { bestScore = s2; best = t2; }
      }
      if (best !== lastText) {
        lastText = best;
        textEl.innerHTML = '<h2>' + TEXTS[best].h + '</h2><p class="j-sub">' + TEXTS[best].s + '</p>';
      }
      textEl.style.opacity = Math.max(0, bestScore).toFixed(3);
      textEl.style.transform = 'translateY(' + ((1 - Math.max(0, bestScore)) * 16).toFixed(1) + 'px)';
    }
    if (cueEl) cueEl.style.display = p > .03 ? 'none' : 'block';

    for (var i = 0; i < cards.length; i++) {
      var c = cards[i], t = target(i, p);
      var k = instant ? 1 : (p < .002 ? 1 : c.w);
      c.x += (t.x - c.x) * k; c.y += (t.y - c.y) * k; c.r += (t.r - c.r) * k;
      c.op += (t.op - c.op) * k;
      var sc2 = t.sc || 1;
      c.el.style.transform = 'translate3d(' + (c.x - cw / 2).toFixed(2) + 'px,' + (c.y - cw * 1.32 / 2).toFixed(2) + 'px,0) rotate(' + c.r.toFixed(2) + 'deg) scale(' + sc2.toFixed(3) + ')';
      c.el.style.opacity = c.op.toFixed(3);
    }
    raf = requestAnimationFrame(frame);
  }

  function start() {
    if (reduce) return;
    if (!raf) raf = requestAnimationFrame(frame);
  }

  /* ---------- 对外 ---------- */
  window.jHero = {
    debug: function () { return {W: W, H: H, cw: cw, dpr: window.devicePixelRatio, mobile: (W < 820 && W < H * 1.1)}; }
  };
  if (/[?&]jdebug=1/.test(location.search)) document.title = JSON.stringify(window.jHero.debug());

  var cta = document.getElementById('jStart');
  if (cta) cta.addEventListener('click', function (e) {
    var t = document.getElementById('planner');
    if (!t) return;
    e.preventDefault();
    t.scrollIntoView({ behavior: reduce ? 'auto' : 'smooth', block: 'start' });
  });

  window.addEventListener('resize', function () { measure(); if (!raf && heroInView()) start(); });
  window.addEventListener('scroll', function () { if (!raf && heroInView()) start(); }, { passive: true });

  DATA = SITES.slice(0, 12);
  build();
  // 某些内嵌浏览器/后台标签会冻结第一帧 rAF；先同步渲染一次，避免卡片堆在左上角。
  try { frame(); } catch (err) {}
  start();
})();