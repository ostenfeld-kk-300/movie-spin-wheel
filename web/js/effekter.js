// Filmhjulet: konfetti og guldglimt.

function reduceretBevaegelse() {
  try {
    return !!(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches);
  } catch (e) {
    return false;
  }
}

function temafarver() {
  const cs = getComputedStyle(document.documentElement);
  const v = (n, f) => cs.getPropertyValue(n).trim() || f;
  return {
    guld: v('--farve-guld', 'goldenrod'),
    guldLys: v('--farve-guld-lys', 'khaki'),
    roed: v('--farve-roed', 'firebrick'),
    roedLys: v('--farve-roed-lys', 'crimson'),
    creme: v('--farve-creme', 'bisque'),
  };
}

const rnd = (a, b) => a + Math.random() * (b - a);

// Konfetti i guld, rød og creme på et canvas over hele siden. Fjerner sig selv.
// Returnerer en funktion, der afbryder med det samme (kan ignoreres).
export function konfetti({ varighedMs = 3500, antal = 180 } = {}) {
  if (reduceretBevaegelse() || typeof document === 'undefined' || !document.body) return () => {};
  const farver = (() => {
    const t = temafarver();
    return [t.guld, t.guldLys, t.guld, t.roed, t.roedLys, t.creme, t.creme];
  })();

  const cv = document.createElement('canvas');
  cv.setAttribute('aria-hidden', 'true');
  cv.className = 'konfetti-lag';
  cv.style.cssText = 'position:fixed;left:0;top:0;width:100vw;height:100vh;pointer-events:none;z-index:2147483000;';
  document.body.appendChild(cv);
  const g = cv.getContext('2d');
  let B = 0, H = 0, dpr = 1;
  const maal = () => {
    dpr = window.devicePixelRatio || 1;
    B = window.innerWidth;
    H = window.innerHeight;
    cv.width = Math.round(B * dpr);
    cv.height = Math.round(H * dpr);
  };
  maal();
  window.addEventListener('resize', maal);

  const start = performance.now();
  const slut = start + Math.max(300, varighedMs);
  const dele = [];
  const n = Math.max(0, Math.min(1000, Math.floor(antal)));
  for (let i = 0; i < n; i++) {
    const kilde = Math.random();
    const p = {
      farve: farver[Math.floor(Math.random() * farver.length)],
      bredde: rnd(6, 11),
      vinkel: rnd(0, Math.PI * 2),
      drej: rnd(-6, 6),
      vend: rnd(0, Math.PI * 2),
      vendFart: rnd(4, 11),
      svaj: rnd(0, Math.PI * 2),
      svajFart: rnd(1.5, 3.5),
      svajStyrke: rnd(10, 40),
      modstand: rnd(1.1, 2.0),
      forsink: 0,
      vx: 0, vy: 0, x: 0, y: 0,
    };
    p.hoejde = p.bredde * rnd(1.4, 2.0);
    if (kilde < 0.6) {
      // to kanoner nederst i hjørnerne, skudt opad og ind mod midten
      const venstre = i % 2 === 0;
      const vink = rnd(Math.PI * 0.30, Math.PI * 0.47); // fra vandret
      const fart = rnd(700, 1500) * Math.min(1.2, Math.max(0.6, H / 800));
      p.x = venstre ? -10 : B + 10;
      p.y = H + 10;
      p.vx = Math.cos(vink) * fart * (venstre ? 1 : -1) * 0.7;
      p.vy = -Math.sin(vink) * fart;
      p.forsink = rnd(0, 0.15);
    } else {
      // drysser ned fra oven, spredt over bredden
      p.x = rnd(0, B);
      p.y = rnd(-60, -10);
      p.vx = rnd(-60, 60);
      p.vy = rnd(30, 140);
      p.forsink = rnd(0.1, 0.9);
    }
    dele.push(p);
  }

  let raf = 0;
  let sidste = start;
  let faerdig = false;
  const rydOp = () => {
    if (faerdig) return;
    faerdig = true;
    cancelAnimationFrame(raf);
    window.removeEventListener('resize', maal);
    clearTimeout(nodtimer);
    if (cv.parentNode) cv.parentNode.removeChild(cv);
  };
  // Nødudgang, hvis fanen er skjult og rAF står stille.
  const nodtimer = setTimeout(rydOp, Math.max(300, varighedMs) + 1500);

  const tegn = (nu) => {
    if (faerdig) return;
    const dt = Math.min(0.05, Math.max(0, (nu - sidste) / 1000));
    sidste = nu;
    const tid = (nu - start) / 1000;
    if (nu >= slut) { rydOp(); return; }
    g.setTransform(1, 0, 0, 1, 0, 0);
    g.clearRect(0, 0, cv.width, cv.height);
    g.setTransform(dpr, 0, 0, dpr, 0, 0);
    const alfa = Math.min(1, (slut - nu) / 700);
    let levende = 0;
    for (const p of dele) {
      if (tid < p.forsink) { levende++; continue; }
      const d = Math.exp(-dt * p.modstand);
      p.vx *= d;
      p.vy = p.vy * d + 330 * dt; // tyngde mod luftmodstand giver en rolig faldfart
      p.svaj += p.svajFart * dt;
      p.x += (p.vx + Math.sin(p.svaj) * p.svajStyrke) * dt;
      p.y += p.vy * dt;
      p.vinkel += p.drej * dt;
      p.vend += p.vendFart * dt;
      if (p.y > H + 40) continue;
      levende++;
      g.save();
      g.globalAlpha = alfa;
      g.translate(p.x, p.y);
      g.rotate(p.vinkel);
      g.scale(1, Math.cos(p.vend)); // flagrer, mens den vender
      g.fillStyle = p.farve;
      g.fillRect(-p.bredde / 2, -p.hoejde / 2, p.bredde, p.hoejde);
      g.restore();
    }
    if (levende === 0) { rydOp(); return; }
    raf = requestAnimationFrame(tegn);
  };
  raf = requestAnimationFrame(tegn);
  return rydOp;
}

// Kort guldskær om et element.
export function glimt(element) {
  try {
    if (!element || typeof element.animate !== 'function' || reduceretBevaegelse()) return;
    const t = temafarver();
    element.animate(
      [
        { boxShadow: '0 0 0 0 rgba(0,0,0,0)', filter: 'brightness(1)' },
        { boxShadow: `0 0 18px 4px ${t.guldLys}, 0 0 56px 12px ${t.guld}`, filter: 'brightness(1.3)', offset: 0.3 },
        { boxShadow: '0 0 0 0 rgba(0,0,0,0)', filter: 'brightness(1)' },
      ],
      { duration: 800, easing: 'ease-out' }
    );
  } catch (e) { /* ignorer */ }
}
