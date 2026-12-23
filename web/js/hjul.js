// Filmhjulet: kasinohjulet. Tegnes live på et canvas (skarpt ved enhver rotation).
// Farver og skrift læses fra CSS-variablerne i css/tema.css.

const TAU = Math.PI * 2;
const MAKS_FELTER = 24;
const mod = (a, m) => ((a % m) + m) % m;
const klem = (x, a, b) => Math.max(a, Math.min(b, x));
const lette = (t) => 1 - Math.pow(1 - t, 4); // hurtig start, lang blød opbremsning

export class Hjul {
  constructor(canvas, { lyd = null } = {}) {
    this.canvas = canvas;
    this.ctx = canvas.getContext('2d');
    this.lyd = lyd;
    this.felter = [];
    this.vinkel = 0;            // hjulets drejning (radianer, med uret)
    this._spin = null;
    this._vinder = -1;          // index på fremhævet vinderfelt
    this._landet = 0;
    this._kick = 0;             // viserens udslag (0..1)
    this._fart = 0;             // 0..1
    this._lysFase = 0;
    this._sidsteIdx = null;
    this._sidsteTik = 0;
    this._sidste = 0;
    this._raf = 0;
    this._dirty = true;
    this._temaOk = false;
    this._billeder = new Map();
    this._m = null;
    this._rm = (typeof window !== 'undefined' && window.matchMedia)
      ? window.matchMedia('(prefers-reduced-motion: reduce)')
      : { matches: false };
    this.S = 300;
    this.dpr = 1;
    this._laesTema();
    this.tilpas();
    if (typeof ResizeObserver !== 'undefined') {
      this._ro = new ResizeObserver(() => this.tilpas());
      this._ro.observe(canvas);
    }
    this._start();
  }

  get spinner() { return !!this._spin; }

  // ---------- offentlig API ----------

  saetFelter(felter) {
    if (this._spin) this.stop();
    const liste = Array.isArray(felter) ? felter.slice(0, MAKS_FELTER) : [];
    this.felter = liste.map((f, i) => ({
      id: f && f.id != null ? f.id : 'felt-' + i,
      tekst: f && f.tekst != null ? String(f.tekst).replace(/\s+/g, ' ').trim().slice(0, 200) : '',
      plakat: f && typeof f.plakat === 'string' ? f.plakat : null,
    }));
    this._vinder = -1;
    this._sidsteIdx = null;
    this._laesTema();
    this._byg();
    this._dirty = true;
    this._start();
    this._tegn(performance.now());
  }

  spin(vinderId, { varighedMs } = {}) {
    if (this._spin) return Promise.reject(new Error('Hjulet drejer allerede.'));
    const w = this.felter.findIndex((f) => f.id === vinderId);
    if (w < 0) return Promise.reject(new Error('Ukendt felt: ' + String(vinderId)));
    const n = this.felter.length;
    const seg = TAU / n;
    const rm = this._rm.matches;
    let varighed;
    if (Number.isFinite(varighedMs) && varighedMs > 0) varighed = varighedMs;
    else if (rm) varighed = 1100 + Math.random() * 300;
    else varighed = 6500 + Math.random() * 1500;
    // Land et tilfældigt sted inde i vinderens felt, ikke i yderste 10 % ved kanterne.
    const f = 0.1 + 0.8 * Math.random();
    const maal = mod(-(w + f) * seg, TAU);
    const omgange = rm ? 1 : 4;
    const delta = mod(maal - this.vinkel, TAU) + TAU * omgange;
    this._start();
    return new Promise((resolve, reject) => {
      this._spin = {
        fra: this.vinkel,
        delta,
        slut: this.vinkel + delta,
        start: performance.now(),
        varighed,
        omega0: (4 * delta) / (varighed / 1000),
        vinder: w,
        resolve,
        reject,
      };
      this._vinder = -1;
      this._sidsteIdx = Math.floor(-this.vinkel / seg);
      this._fart = 1;
      this._dirty = true;
    });
  }

  tilpas() {
    const c = this.canvas;
    const r = c.getBoundingClientRect();
    const w = c.clientWidth || r.width;
    const h = c.clientHeight || r.height || w;
    let S = Math.floor(Math.min(w || 280, h || w || 280));
    if (!(S >= 40)) S = 280;
    const dpr = window.devicePixelRatio || 1;
    const px = Math.round(S * dpr);
    if (c.width !== px || c.height !== px) {
      c.width = px;
      c.height = px;
    }
    this.S = S;
    this.dpr = dpr;
    this._laesTema();
    this._byg();
    this._dirty = true;
    this._tegn(performance.now());
  }

  stop() {
    const s = this._spin;
    if (!s) return;
    this._spin = null;
    this._fart = 0;
    this._dirty = true;
    const fejl = new Error('Spinnet blev afbrudt.');
    fejl.afbrudt = true;
    s.reject(fejl);
  }

  feltVedViser() {
    const n = this.felter.length;
    if (!n) return null;
    const u = mod(-this.vinkel, TAU);
    const idx = Math.min(n - 1, Math.floor(u / (TAU / n)));
    return this.felter[idx].id;
  }

  // ---------- opsætning ----------

  _laesTema() {
    const cs = getComputedStyle(this.canvas);
    const v = (n, f) => cs.getPropertyValue(n).trim() || f;
    this._tema = {
      roed: v('--farve-roed', 'firebrick'),
      roedLys: v('--farve-roed-lys', 'crimson'),
      sort: v('--farve-sort', 'black'),
      groen: v('--farve-groen', 'darkgreen'),
      guld: v('--farve-guld', 'goldenrod'),
      guldLys: v('--farve-guld-lys', 'khaki'),
      guldMoerk: v('--farve-guld-moerk', 'darkgoldenrod'),
      creme: v('--farve-creme', 'bisque'),
      daempet: v('--farve-daempet', 'tan'),
      floejl: v('--farve-floejl', 'maroon'),
      taendt: v('--farve-paere-taendt', 'lightyellow'),
      slukket: v('--farve-paere-slukket', 'saddlebrown'),
      skrift: v('--skrift-tekst', 'sans-serif'),
    };
    this._temaOk = !!cs.getPropertyValue('--farve-guld').trim();
  }

  _billede(url) {
    if (!url) return null;
    let img = this._billeder.get(url);
    if (!img) {
      try {
        img = new Image();
        img.decoding = 'async';
        img.onload = () => { this._byg(); this._dirty = true; };
        img.onerror = () => { img._fejl = true; };
        this._billeder.set(url, img);
        img.src = url;
      } catch (e) {
        return null;
      }
      return null;
    }
    return img.complete && img.naturalWidth > 0 && !img._fejl ? img : null;
  }

  // Beregner mål og tekstopsætning for den aktuelle størrelse og de aktuelle felter.
  _byg() {
    const g = this.ctx;
    const S = this.S;
    const R = (S / 2) * 0.95;
    const n = this.felter.length;
    const m = {
      S, R, Rf: R * 0.89, Rh: R * 0.17, n,
      seg: n ? TAU / n : TAU,
      rb: R * 0.031,
      B: S >= 520 ? 32 : 24,
      felter: [],
    };
    const t = this._tema;
    if (n) {
      const seg = m.seg;
      const halvSin = Math.sin(Math.min(seg / 2, Math.PI / 2));
      const fs = klem(R * 0.62 * 2 * Math.sin(Math.min(seg / 2, Math.PI / 6)) * 0.5, 8, m.Rf * 0.085);
      const x1 = m.Rf * 0.95;
      const x0 = Math.max(m.Rh + R * 0.05, (fs * 0.7) / halvSin);
      const medPlakat = n <= 8 && S >= 480;
      g.font = `700 ${fs}px ${t.skrift}`;
      for (let i = 0; i < n; i++) {
        const f = this.felter[i];
        const img = medPlakat ? this._billede(f.plakat) : null;
        let pw = 0, ph = 0;
        if (img) {
          pw = Math.min(m.Rf * 0.16, x1 * 0.85 * 2 * Math.sin(Math.min(seg / 2, Math.PI / 4)) * 0.78);
          ph = pw * 1.5;
        }
        const xt = x1 - (img ? ph + R * 0.03 : 0);
        // Mindsk skriften op til 28 % for at få titlen med, og afkort så resten med "…".
        const maxB = xt - x0;
        g.font = `700 ${fs}px ${t.skrift}`;
        const bredde = g.measureText(f.tekst).width || 1;
        const fsF = klem(fs * (maxB / bredde), fs * 0.72, fs);
        g.font = `700 ${fsF}px ${t.skrift}`;
        m.felter.push({ tekst: afkort(g, f.tekst, maxB), xt, img, pw, ph, x1, fs: fsF });
      }
      m.fs = fs;
    }
    this._m = m;
    // Pærer som færdige billeder (tændt/slukket), så glød ikke koster pr. billede.
    const d = Math.ceil(m.rb * 10);
    const lav = (taendt) => {
      const c = document.createElement('canvas');
      c.width = c.height = Math.max(1, Math.ceil(d * this.dpr));
      const x = c.getContext('2d');
      x.scale(this.dpr, this.dpr);
      x.translate(d / 2, d / 2);
      if (taendt) {
        x.shadowColor = t.taendt;
        x.shadowBlur = m.rb * 3.2 * this.dpr;
      }
      const gr = x.createRadialGradient(-m.rb * 0.3, -m.rb * 0.3, 0, 0, 0, m.rb);
      gr.addColorStop(0, taendt ? t.taendt : t.daempet);
      gr.addColorStop(taendt ? 0.55 : 0.2, taendt ? t.taendt : t.slukket);
      gr.addColorStop(1, taendt ? t.guldLys : t.slukket);
      x.fillStyle = gr;
      x.beginPath();
      x.arc(0, 0, m.rb, 0, TAU);
      x.fill();
      x.shadowBlur = 0;
      x.strokeStyle = t.guldMoerk;
      x.lineWidth = Math.max(0.8, m.rb * 0.18);
      x.stroke();
      return c;
    };
    this._sp = { on: lav(true), off: lav(false), d };
  }

  // ---------- løkken ----------

  _start() {
    if (this._raf) return;
    const trin = (nu) => {
      this._raf = 0;
      if (!this.canvas.isConnected) return; // genstartes af saetFelter, tilpas eller spin
      this._raf = requestAnimationFrame(trin);
      this._ramme(nu);
    };
    this._raf = requestAnimationFrame(trin);
  }

  _ramme(nu) {
    const dt = this._sidste ? klem((nu - this._sidste) / 1000, 0, 0.1) : 0.016;
    this._sidste = nu;
    if (!this._temaOk) { this._laesTema(); if (this._temaOk) { this._byg(); this._dirty = true; } }
    if (this._spin) this._trinSpin(nu, dt);
    this._kick *= Math.exp(-dt * 12);
    if (this._kick < 0.003) this._kick = 0;
    const rm = this._rm.matches;
    if (!rm || this._dirty || this._spin || this._kick > 0) {
      this._tegn(nu);
      this._dirty = false;
    }
  }

  _trinSpin(nu, dt) {
    const s = this._spin;
    const n = this.felter.length;
    const seg = TAU / n;
    const t = klem((nu - s.start) / s.varighed, 0, 1);
    const foer = this.vinkel;
    this.vinkel = t >= 1 ? s.slut : s.fra + s.delta * lette(t);
    this._fart = klem(Math.abs(this.vinkel - foer) / Math.max(dt, 0.004) / s.omega0, 0, 1);
    this._lysFase += dt * (5 + 16 * this._fart);
    const idx = Math.floor(-this.vinkel / seg);
    if (idx !== this._sidsteIdx) {
      this._sidsteIdx = idx;
      this._kick = Math.min(1, this._kick + 0.75);
      if (nu - this._sidsteTik > 35) {
        this._sidsteTik = nu;
        try { if (this.lyd) this.lyd.tik(this._fart); } catch (e) { /* ignorer */ }
      }
    }
    if (t >= 1) {
      this._spin = null;
      this._fart = 0;
      this._vinder = s.vinder;
      this._landet = nu;
      this._dirty = true;
      this._tegn(nu);
      s.resolve();
    }
  }

  // ---------- tegning ----------

  _tegn(nu) {
    const m = this._m;
    if (!m) return;
    const g = this.ctx;
    const t = this._tema;
    const { S, R, Rf, Rh, n, seg } = m;
    const rm = this._rm.matches;
    g.setTransform(1, 0, 0, 1, 0, 0);
    g.clearRect(0, 0, this.canvas.width, this.canvas.height);
    g.setTransform(this.dpr, 0, 0, this.dpr, 0, 0);
    g.translate(S / 2, S / 2);

    // Guldkant
    const rim = g.createLinearGradient(-R, -R, R, R);
    rim.addColorStop(0, t.guldLys);
    rim.addColorStop(0.45, t.guld);
    rim.addColorStop(1, t.guldMoerk);
    g.lineWidth = R - Rf;
    g.strokeStyle = rim;
    g.beginPath();
    g.arc(0, 0, (R + Rf) / 2, 0, TAU);
    g.stroke();
    g.lineWidth = Math.max(1, R * 0.012);
    g.strokeStyle = t.guldMoerk;
    g.beginPath(); g.arc(0, 0, R - g.lineWidth / 2, 0, TAU); g.stroke();
    g.beginPath(); g.arc(0, 0, Rf + g.lineWidth / 2, 0, TAU); g.stroke();

    if (n === 0) {
      this._tegnTom(g, m, t);
    } else {
      this._tegnFelter(g, m, t, nu);
    }

    // Skygge og dybde (drejer ikke med)
    const sk = g.createRadialGradient(0, 0, 0, 0, 0, Rf);
    sk.addColorStop(0, 'rgba(0,0,0,0.55)');
    sk.addColorStop(0.5, 'rgba(0,0,0,0.08)');
    sk.addColorStop(0.85, 'rgba(0,0,0,0)');
    sk.addColorStop(1, 'rgba(0,0,0,0.32)');
    g.fillStyle = sk;
    g.beginPath(); g.arc(0, 0, Rf, 0, TAU); g.fill();

    // Fremhævning af vinderfeltet og nav (drejer med)
    g.save();
    g.rotate(this.vinkel);
    if (n > 0 && this._vinder >= 0) this._tegnVinder(g, m, t, nu, rm);
    this._tegnNav(g, m, t);
    g.restore();

    this._tegnPaerer(g, m, t, nu, rm);
    this._tegnViser(g, m, t);
  }

  _farveFor(i, n, t) {
    if (n > 1 && n % 2 === 1 && i === n - 1) return t.groen;
    return i % 2 === 0 ? t.roed : t.sort;
  }

  _tegnTom(g, m, t) {
    const { Rf, R } = m;
    g.fillStyle = t.floejl;
    g.beginPath(); g.arc(0, 0, Rf, 0, TAU); g.fill();
    g.save();
    g.rotate(this.vinkel);
    g.setLineDash([R * 0.05, R * 0.04]);
    g.lineWidth = Math.max(1.5, R * 0.012);
    g.strokeStyle = t.guldMoerk;
    g.beginPath(); g.arc(0, 0, Rf * 0.8, 0, TAU); g.stroke();
    g.restore();
    g.font = `700 ${R * 0.09}px ${t.skrift}`;
    g.textAlign = 'center';
    g.textBaseline = 'middle';
    g.fillStyle = t.daempet;
    g.fillText('Ingen film', 0, R * 0.34);
  }

  _tegnFelter(g, m, t, nu) {
    const { R, Rf, n, seg } = m;
    g.save();
    g.rotate(this.vinkel);
    // felter
    for (let i = 0; i < n; i++) {
      const a0 = -Math.PI / 2 + i * seg;
      g.beginPath();
      g.moveTo(0, 0);
      g.arc(0, 0, Rf, a0, a0 + seg);
      g.closePath();
      g.fillStyle = this._farveFor(i, n, t);
      g.fill();
    }
    // guldskillelinjer
    g.strokeStyle = t.guld;
    g.lineWidth = Math.max(1.5, R * 0.012);
    g.lineCap = 'butt';
    g.beginPath();
    for (let i = 0; i < n; i++) {
      const a = -Math.PI / 2 + i * seg;
      g.moveTo(Math.cos(a) * Rh(m), Math.sin(a) * Rh(m));
      g.lineTo(Math.cos(a) * Rf, Math.sin(a) * Rf);
    }
    g.stroke();
    // små guldpinde ved feltgrænserne
    g.fillStyle = t.guldLys;
    for (let i = 0; i < n; i++) {
      const a = -Math.PI / 2 + i * seg;
      g.beginPath();
      g.arc(Math.cos(a) * (Rf - R * 0.02), Math.sin(a) * (Rf - R * 0.02), R * 0.015, 0, TAU);
      g.fill();
    }
    // plakater
    for (let i = 0; i < n; i++) {
      const l = m.felter[i];
      if (!l.img) continue;
      const a = -Math.PI / 2 + (i + 0.5) * seg;
      g.save();
      g.rotate(a);
      g.translate(l.x1 - l.ph / 2, 0);
      g.rotate(Math.PI / 2); // plakatens top peger udad
      try {
        g.drawImage(l.img, -l.pw / 2, -l.ph / 2, l.pw, l.ph);
      } catch (e) { /* billedet kunne ikke tegnes */ }
      g.strokeStyle = t.guld;
      g.lineWidth = Math.max(1, R * 0.006);
      g.strokeRect(-l.pw / 2, -l.ph / 2, l.pw, l.ph);
      g.restore();
    }
    // titler: radialt, vendt så de kan læses
    g.textBaseline = 'middle';
    g.lineJoin = 'round';
    for (let i = 0; i < n; i++) {
      const l = m.felter[i];
      if (!l.tekst) continue;
      const a = -Math.PI / 2 + (i + 0.5) * seg;
      const vend = Math.cos(a + this.vinkel) < 0;
      g.save();
      g.rotate(a + (vend ? Math.PI : 0));
      g.textAlign = vend ? 'left' : 'right';
      g.font = `700 ${l.fs}px ${t.skrift}`;
      g.lineWidth = Math.max(2, l.fs * 0.24);
      const x = vend ? -l.xt : l.xt;
      g.strokeStyle = 'rgba(0,0,0,0.6)';
      g.strokeText(l.tekst, x, 0);
      g.fillStyle = t.creme;
      g.fillText(l.tekst, x, 0);
      g.restore();
    }
    g.restore();
  }

  _tegnVinder(g, m, t, nu, rm) {
    const { Rf, R, n, seg } = m;
    const k = rm ? 1 : klem((nu - this._landet) / 400, 0, 1);
    const puls = rm ? 0.6 : 0.5 + 0.5 * Math.sin((nu - this._landet) / 240);
    const a0 = -Math.PI / 2 + this._vinder * seg;
    const kil = () => {
      g.moveTo(0, 0);
      g.arc(0, 0, Rf, a0, a0 + seg);
      g.closePath();
    };
    if (n > 1) {
      g.fillStyle = `rgba(0,0,0,${0.5 * k})`;
      g.beginPath();
      g.arc(0, 0, Rf, 0, TAU);
      kil();
      g.fill('evenodd');
      g.save();
      g.globalAlpha = k * (0.05 + 0.1 * puls);
      g.fillStyle = t.taendt;
      g.beginPath(); kil(); g.fill();
      g.restore();
    }
    g.save();
    g.globalAlpha = k;
    g.strokeStyle = t.guldLys;
    g.lineWidth = Math.max(2, R * (0.018 + 0.01 * puls));
    g.shadowColor = t.guldLys;
    g.shadowBlur = R * (0.05 + 0.05 * puls) * this.dpr;
    g.beginPath();
    if (n > 1) kil(); else g.arc(0, 0, Rf - g.lineWidth / 2, 0, TAU);
    g.stroke();
    g.restore();
  }

  // Nav med filmspole
  _tegnNav(g, m, t) {
    const { R, Rh } = m;
    g.save();
    g.shadowColor = 'rgba(0,0,0,0.6)';
    g.shadowBlur = R * 0.04 * this.dpr;
    const gr = g.createLinearGradient(0, -Rh, 0, Rh);
    gr.addColorStop(0, t.guldLys);
    gr.addColorStop(0.5, t.guld);
    gr.addColorStop(1, t.guldMoerk);
    g.fillStyle = gr;
    g.beginPath(); g.arc(0, 0, Rh, 0, TAU); g.fill();
    g.restore();
    g.strokeStyle = t.guldMoerk;
    g.lineWidth = Math.max(1, R * 0.01);
    g.beginPath(); g.arc(0, 0, Rh * 0.93, 0, TAU); g.stroke();
    // spolens skive
    g.fillStyle = t.sort;
    g.beginPath(); g.arc(0, 0, Rh * 0.78, 0, TAU); g.fill();
    g.fillStyle = t.floejl;
    g.beginPath(); g.arc(0, 0, Rh * 0.72, 0, TAU); g.fill();
    // seks huller
    g.fillStyle = t.sort;
    for (let i = 0; i < 6; i++) {
      const a = (i / 6) * TAU;
      g.beginPath();
      g.arc(Math.cos(a) * Rh * 0.44, Math.sin(a) * Rh * 0.44, Rh * 0.17, 0, TAU);
      g.fill();
    }
    // nav og aksel
    const ng = g.createRadialGradient(-Rh * 0.08, -Rh * 0.08, 0, 0, 0, Rh * 0.2);
    ng.addColorStop(0, t.guldLys);
    ng.addColorStop(1, t.guldMoerk);
    g.fillStyle = ng;
    g.beginPath(); g.arc(0, 0, Rh * 0.2, 0, TAU); g.fill();
  }

  _tegnPaerer(g, m, t, nu, rm) {
    const { R, Rf, B } = m;
    const Rb = (R + Rf) / 2;
    const sp = this._sp;
    const landetDt = this._vinder >= 0 ? nu - this._landet : Infinity;
    const blink = !rm && !this._spin && landetDt < 2600;
    const trin = Math.floor(landetDt / 170);
    for (let i = 0; i < B; i++) {
      const a = -Math.PI / 2 + ((i + 0.5) / B) * TAU;
      let alfa;
      if (rm) alfa = 0.95;
      else if (this._spin) alfa = (i - Math.floor(this._lysFase)) % 3 === 0 ? 1 : 0.12;
      else if (blink) alfa = (i + trin) % 2 === 0 ? 1 : 0.1;
      else alfa = 0.72 + 0.28 * Math.sin(nu / 650 + i * 0.5);
      const x = Math.cos(a) * Rb - sp.d / 2;
      const y = Math.sin(a) * Rb - sp.d / 2;
      g.globalAlpha = 1;
      g.drawImage(sp.off, x, y, sp.d, sp.d);
      g.globalAlpha = klem(alfa, 0, 1);
      g.drawImage(sp.on, x, y, sp.d, sp.d);
    }
    g.globalAlpha = 1;
  }

  _tegnViser(g, m, t) {
    const { R, Rf } = m;
    const w = R * 0.058;
    const L = R * 0.99 - Rf + R * 0.085;
    g.save();
    g.translate(0, -R * 0.99);
    g.rotate(-this._kick * 0.42);
    g.shadowColor = 'rgba(0,0,0,0.65)';
    g.shadowBlur = R * 0.04 * this.dpr;
    g.shadowOffsetY = R * 0.012 * this.dpr;
    const gr = g.createLinearGradient(-w, 0, w, 0);
    gr.addColorStop(0, t.guldMoerk);
    gr.addColorStop(0.35, t.guldLys);
    gr.addColorStop(1, t.guldMoerk);
    g.fillStyle = gr;
    g.beginPath();
    g.moveTo(0, L);
    g.bezierCurveTo(w * 0.35, L * 0.62, w, w * 1.1, w, 0);
    g.arc(0, 0, w, 0, Math.PI, true);
    g.bezierCurveTo(-w, w * 1.1, -w * 0.35, L * 0.62, 0, L);
    g.closePath();
    g.fill();
    g.shadowColor = 'transparent';
    g.lineWidth = Math.max(1, R * 0.008);
    g.strokeStyle = t.guldMoerk;
    g.stroke();
    g.fillStyle = t.roedLys;
    g.beginPath(); g.arc(0, 0, w * 0.46, 0, TAU); g.fill();
    g.strokeStyle = t.guldLys;
    g.stroke();
    g.restore();
  }
}

function Rh(m) { return m.Rh; }

// Afkort med "…", så teksten højst fylder maxB.
function afkort(g, tekst, maxB) {
  if (!tekst) return '';
  if (maxB <= 0) return '';
  if (g.measureText(tekst).width <= maxB) return tekst;
  let lo = 0;
  let hi = tekst.length;
  while (lo < hi) {
    const mid = (lo + hi + 1) >> 1;
    if (g.measureText(tekst.slice(0, mid).trimEnd() + '…').width <= maxB) lo = mid;
    else hi = mid - 1;
  }
  if (lo === 0) return g.measureText('…').width <= maxB ? '…' : '';
  return tekst.slice(0, lo).trimEnd() + '…';
}
