// Filmhjulet: lyd. Alt syntetiseres med WebAudio; ingen lydfiler.
// Alle metoder kan kaldes før aktiver() og kaster aldrig fejl.

const NOEGLE = 'filmhjul.lydloes';

export class Lyd {
  constructor() {
    this._ctx = null;
    this._master = null;
    this._stoej = null;
    this._sidsteTik = 0;
    this._aktiveretVed = -Infinity;
    this._lydloes = false;
    try {
      this._lydloes = window.localStorage.getItem(NOEGLE) === '1';
    } catch (e) { /* localStorage kan være spærret */ }
  }

  get lydloes() { return this._lydloes; }

  set lydloes(v) {
    this._lydloes = !!v;
    try { window.localStorage.setItem(NOEGLE, this._lydloes ? '1' : '0'); } catch (e) { /* ignorer */ }
    try {
      if (this._master && this._ctx) {
        this._master.gain.cancelScheduledValues(this._ctx.currentTime);
        this._master.gain.setTargetAtTime(this._lydloes ? 0 : 0.6, this._ctx.currentTime, 0.02);
      }
    } catch (e) { /* ignorer */ }
  }

  // Kaldes i et brugerklik: opretter eller genoptager AudioContext.
  aktiver() {
    try {
      if (!this._ctx) {
        const AC = window.AudioContext || window.webkitAudioContext;
        if (!AC) return;
        const c = new AC();
        const master = c.createGain();
        master.gain.value = this._lydloes ? 0 : 0.6;
        const komp = c.createDynamicsCompressor();
        komp.threshold.value = -18;
        komp.ratio.value = 4;
        master.connect(komp);
        komp.connect(c.destination);
        const buf = c.createBuffer(1, c.sampleRate, c.sampleRate);
        const d = buf.getChannelData(0);
        for (let i = 0; i < d.length; i++) d[i] = Math.random() * 2 - 1;
        this._ctx = c;
        this._master = master;
        this._stoej = buf;
      }
      this._aktiveretVed = performance.now();
      if (this._ctx.state === 'suspended') {
        const p = this._ctx.resume();
        if (p && p.catch) p.catch(() => {});
      }
    } catch (e) { /* ingen lyd */ }
  }

  _klar() {
    if (this._lydloes || !this._ctx) return null;
    const s = this._ctx.state;
    // Lige efter aktiver() kan tilstanden stadig være 'suspended', mens browseren starter lyden.
    // Lyde, der planlægges i det korte vindue, afspilles, så snart lyden kører.
    const ligeAktiveret = s === 'suspended' && performance.now() - this._aktiveretVed < 1500;
    return s === 'running' || ligeAktiveret ? this._ctx : null;
  }

  // Enkelt tone med hurtig attack og blød udklingning.
  _tone({ t = 0, f = 440, f2 = null, dur = 0.2, type = 'sine', vol = 0.15, attack = 0.005, filter = null }) {
    const c = this._ctx;
    const t0 = c.currentTime + t;
    const osc = c.createOscillator();
    const g = c.createGain();
    osc.type = type;
    osc.frequency.setValueAtTime(f, t0);
    if (f2) osc.frequency.exponentialRampToValueAtTime(f2, t0 + dur);
    g.gain.setValueAtTime(0.0001, t0);
    g.gain.exponentialRampToValueAtTime(vol, t0 + attack);
    g.gain.exponentialRampToValueAtTime(0.0001, t0 + dur);
    let ud = osc;
    if (filter) {
      const lp = c.createBiquadFilter();
      lp.type = 'lowpass';
      lp.frequency.value = filter;
      osc.connect(lp);
      ud = lp;
    }
    ud.connect(g);
    g.connect(this._master);
    osc.start(t0);
    osc.stop(t0 + dur + 0.05);
  }

  // Filtreret støj (klik, susen).
  _stoejStod({ t = 0, dur = 0.05, vol = 0.1, f = 2000, f2 = null, q = 1.2 }) {
    const c = this._ctx;
    const t0 = c.currentTime + t;
    const src = c.createBufferSource();
    src.buffer = this._stoej;
    const bp = c.createBiquadFilter();
    bp.type = 'bandpass';
    bp.Q.value = q;
    bp.frequency.setValueAtTime(f, t0);
    if (f2) bp.frequency.exponentialRampToValueAtTime(f2, t0 + dur);
    const g = c.createGain();
    g.gain.setValueAtTime(0.0001, t0);
    g.gain.exponentialRampToValueAtTime(vol, t0 + Math.min(0.01, dur / 3));
    g.gain.exponentialRampToValueAtTime(0.0001, t0 + dur);
    src.connect(bp);
    bp.connect(g);
    g.connect(this._master);
    src.start(t0, Math.random() * 0.5);
    src.stop(t0 + dur + 0.05);
  }

  // Kort klik, når et felt passerer viseren. fart: 0 (næsten stille) til 1 (hurtigst).
  tik(fart = 0.5) {
    try {
      const c = this._klar();
      if (!c) return;
      const nu = c.currentTime;
      if (nu - this._sidsteTik < 0.018) return;
      this._sidsteTik = nu;
      const k = Math.max(0, Math.min(1, Number.isFinite(fart) ? fart : 0.5));
      const variation = 1 + (Math.random() - 0.5) * 0.06;
      const f = (1250 + k * 500) * variation;
      const vol = 0.16 - 0.08 * k;
      this._tone({ f, f2: f * 0.55, dur: 0.035, vol, attack: 0.002 });
      this._stoejStod({ dur: 0.02, vol: vol * 0.7, f: 2400, q: 0.8 });
    } catch (e) { /* ignorer */ }
  }

  // Lyd, når hjulet sættes i gang: blød susen og en stigende tone.
  spinStart() {
    try {
      if (!this._klar()) return;
      this._stoejStod({ dur: 0.7, vol: 0.09, f: 350, f2: 2200, q: 0.9 });
      this._tone({ f: 170, f2: 440, dur: 0.5, type: 'triangle', vol: 0.09, attack: 0.03 });
      this._tone({ t: 0.05, f: 340, f2: 880, dur: 0.45, type: 'sine', vol: 0.035, attack: 0.03 });
    } catch (e) { /* ignorer */ }
  }

  // Vinderlyd på cirka 1,5 sekund: tre hurtige toner og en klang med klokkeglimt.
  fanfare() {
    try {
      if (!this._klar()) return;
      const horn = (t, f, dur, vol) => {
        this._tone({ t, f: f * 0.997, dur, type: 'sawtooth', vol, attack: 0.02, filter: 1700 });
        this._tone({ t, f: f * 1.003, dur, type: 'sawtooth', vol, attack: 0.02, filter: 1700 });
      };
      const klokke = (t, f, vol) => {
        this._tone({ t, f: f * 2, dur: 0.9, vol: vol, attack: 0.003 });
        this._tone({ t, f: f * 3.01, dur: 0.6, vol: vol * 0.5, attack: 0.003 });
      };
      // opløb: G4, C5, E5
      horn(0.00, 392.0, 0.16, 0.05);
      horn(0.14, 523.25, 0.16, 0.05);
      horn(0.28, 659.25, 0.16, 0.05);
      // slutakkord: C5, E5, G5, C6
      const t = 0.44;
      [523.25, 659.25, 783.99, 1046.5].forEach((f, i) => {
        horn(t, f, 1.05, i === 3 ? 0.035 : 0.045);
        klokke(t + 0.02 * i, f, 0.025);
      });
    } catch (e) { /* ignorer */ }
  }

  // Diskret knapklik.
  klik() {
    try {
      if (!this._klar()) return;
      this._tone({ f: 900, f2: 560, dur: 0.05, vol: 0.08, attack: 0.002 });
      this._stoejStod({ dur: 0.02, vol: 0.05, f: 3000, q: 0.7 });
    } catch (e) { /* ignorer */ }
  }
}
