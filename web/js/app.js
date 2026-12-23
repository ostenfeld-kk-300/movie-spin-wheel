// Filmhjulet: sammenkobling af liste, filter, hjul og vinderkort.
import * as api from './api.js';
import { genreOversigt, filtrer } from './filter.js';
import { vaelgVinder, bygFelter, udsnit, tilFelt } from './udtraek.js';
import { visVinder, skjulVinder } from './vinder.js';
import { Hjul } from './hjul.js';
import { Lyd } from './lyd.js';
import { konfetti, glimt } from './effekter.js';

const $ = (id) => document.getElementById(id);
const hurtig = new URLSearchParams(location.search).get('hurtig') === '1';

function laesLager(noegle, standard) {
  try {
    const v = localStorage.getItem(noegle);
    return v == null ? standard : JSON.parse(v);
  } catch (e) {
    return standard;
  }
}
function gemLager(noegle, v) {
  try { localStorage.setItem(noegle, JSON.stringify(v)); } catch (e) { /* privat tilstand: ignorer */ }
}

const tilst = {
  film: [],
  version: null,
  kilde: 'ingen',
  liste: null,
  fremdrift: { klar: 0, total: 0, aktiv: false },
  genrer: new Set(laesLager('filmhjul.genrer', [])),
  genreTilstand: 'mindst-en',
  udelukkede: new Set(laesLager('filmhjul.udelukkede', [])),
  vinder: null,
  historik: [],
  spinner: false,
  pulje: [],
  visteFelter: [],
  visningsNoegle: null,
  poller: null,
};

const lyd = new Lyd();
const hjul = new Hjul($('hjul'), { lyd });
window.filmhjul = {
  get film() { return tilst.film; },
  get pulje() { return tilst.pulje; },
  hjul,
};

// ---------- Beskeder ----------
function besked(tekst, fejl = false) {
  const el = $('besked');
  el.textContent = tekst || '';
  el.hidden = !tekst;
  el.classList.toggle('fejl', !!fejl);
}
function fejlBesked(e) {
  besked(e && e.message ? e.message : 'Noget gik galt. Prøv igen.', true);
}

// ---------- Visning ----------
function opdaterPulje() {
  tilst.pulje = filtrer(tilst.film, {
    genrer: tilst.genrer,
    tilstand: tilst.genreTilstand,
    udelukkede: tilst.udelukkede,
  });
}

function tegnGenrer() {
  const boks = $('genre-liste');
  boks.textContent = '';
  const oversigt = genreOversigt(tilst.film);
  $('genre-tom').hidden = oversigt.length > 0;
  for (const { navn, antal } of oversigt) {
    const b = document.createElement('button');
    b.type = 'button';
    b.className = 'genre-chip';
    b.dataset.genre = navn;
    b.setAttribute('aria-pressed', tilst.genrer.has(navn) ? 'true' : 'false');
    b.append(navn + ' ');
    const s = document.createElement('span');
    s.className = 'chip-antal';
    s.textContent = String(antal);
    b.appendChild(s);
    boks.appendChild(b);
  }
  laasUdseende();
}

function tegnGenreTilstand() {
  const knap = $('genre-tilstand');
  knap.dataset.tilstand = tilst.genreTilstand;
  knap.textContent = tilst.genreTilstand === 'alle' ? 'Alle de valgte' : 'Mindst én af de valgte';
  knap.title = 'Skift mellem "mindst én af de valgte" og "alle de valgte"';
}

function tegnPuljeOgSpin() {
  opdaterPulje();
  const n = tilst.pulje.length;
  $('pulje-antal').textContent = n === 1 ? '1 film på hjulet' : n + ' film på hjulet';
  // Tæl kun fjernede film, der findes i den aktuelle liste.
  const ude = tilst.film.filter((f) => tilst.udelukkede.has(f.id)).length;
  $('udelukket-raekke').hidden = ude === 0;
  $('udelukket-antal').textContent = ude === 1 ? '1 film er fjernet fra hjulet.' : ude + ' film er fjernet fra hjulet.';

  let hjaelp = '';
  if (tilst.film.length === 0) hjaelp = 'Indlæs først en liste, så kan hjulet drejes.';
  else if (n === 0 && tilst.genrer.size > 0 && tilst.film.some((f) => f.status === 'afventer')) {
    hjaelp = 'Filmene bliver stadig slået op. Puljen fyldes, efterhånden som genrerne kommer ind.';
  } else if (n === 0) hjaelp = 'Ingen film passer til dit valg. Vælg andre genrer, ryd valget eller sæt fjernede film tilbage.';
  else hjaelp = 'Tip: Mellemrumstasten drejer også hjulet.';
  $('spin-hjaelp').textContent = hjaelp;
  laasUdseende();

  // Hjulet viser et tilfældigt udsnit. Der trækkes kun et nyt udsnit, når puljen er ændret.
  // Ellers bliver felterne stående, og kun titler og plakater opdateres, når opslagene kommer ind.
  if (!tilst.spinner) {
    const noegle = puljeNoegle();
    if (noegle !== tilst.visningsNoegle) {
      tilst.visningsNoegle = noegle;
      visFelter(udsnit(tilst.pulje));
    } else {
      const friske = friskeFelter();
      if (JSON.stringify(friske) !== JSON.stringify(tilst.visteFelter)) visFelter(friske);
    }
  }
}

function puljeNoegle() {
  return tilst.pulje.map((f) => f.id).join('|');
}

function visFelter(felter) {
  tilst.visteFelter = felter;
  hjul.saetFelter(felter);
}

// De viste felter i samme rækkefølge, med de nyeste titler og plakater fra puljen.
function friskeFelter() {
  const pr = new Map(tilst.pulje.map((f) => [f.id, f]));
  return tilst.visteFelter.filter((felt) => pr.has(felt.id)).map((felt) => tilFelt(pr.get(felt.id)));
}

function laasUdseende() {
  const laast = tilst.spinner;
  $('spin-knap').disabled = laast || tilst.pulje.length === 0;
  for (const k of document.querySelectorAll('#genre-liste .genre-chip, #genre-tilstand, #ryd-genrer, #nulstil-udelukkede, #fil-input, #link-knap, #link-input, #noegle-gem, #fjern-liste, #historik button')) {
    k.disabled = laast;
  }
  $('dropzone').classList.toggle('laast', laast);
  $('spin-knap').classList.toggle('drejer', laast);
}

function tegnListe() {
  const l = tilst.liste;
  $('tom-tilstand').hidden = !!l || tilst.film.length > 0;
  $('liste-info').hidden = !l;
  $('fjern-liste').hidden = !l;
  if (l) {
    $('liste-navn').textContent = l.navn;
    $('liste-antal').textContent = '(' + l.antal + (l.antal === 1 ? ' film)' : ' film)');
  }
}

function tegnFremdrift() {
  const f = tilst.fremdrift;
  const el = $('fremdrift');
  if (f && f.aktiv) {
    el.textContent = f.klar + ' af ' + f.total + ' film slået op';
    el.hidden = false;
  } else {
    el.textContent = '';
    el.hidden = true;
  }
}

const NOEGLE_TEKST = 'Plakater og handling kræver en gratis nøgle fra TMDB. Uden den kan hjulet stadig bruges med titlerne fra din liste. Nøglen gemmes kun på din egen computer, aldrig i browseren.';

function tegnNoegle() {
  const mangler = tilst.kilde === 'ingen' && tilst.film.length > 0;
  // Opslag, der fejlede hos TMDB (ugyldig nøgle eller ingen forbindelse), skal kunne ses og prøves igen.
  const fejl = tilst.film.filter((f) => f.status === 'fejl').length;
  const fejlet = tilst.kilde === 'tmdb' && !(tilst.fremdrift && tilst.fremdrift.aktiv) && fejl > 0;
  $('noegle-panel').hidden = !(mangler || fejlet);
  $('noegle-tekst').textContent = fejlet
    ? (fejl === 1 ? '1 film' : fejl + ' film') + ' kunne ikke slås op hos TMDB. Tjek din forbindelse, og indsæt nøglen igen for at prøve en gang til.'
    : NOEGLE_TEKST;
}

// Når opslag kommer ind, mens vinderkortet er åbent, vises de nye data (fx plakaten) med det samme.
function opfriskEfterData() {
  const pr = new Map(tilst.film.map((f) => [f.id, f]));
  tilst.historik = tilst.historik.map((f) => pr.get(f.id) || f);
  tegnHistorik();
  laasUdseende();
  const v = tilst.vinder && pr.get(tilst.vinder.id);
  if (!v) return;
  const aendret = JSON.stringify(v) !== JSON.stringify(tilst.vinder);
  tilst.vinder = v;
  if (aendret && !$('vinder').hidden) visVinder(v);
}

function tegnHistorik() {
  const liste = $('historik');
  liste.textContent = '';
  $('historik-panel').hidden = tilst.historik.length === 0;
  for (const f of tilst.historik) {
    const li = document.createElement('li');
    const b = document.createElement('button');
    b.type = 'button';
    b.className = 'historik-chip';
    b.dataset.filmId = f.id;
    b.textContent = f.titel + (f.aar ? ' (' + f.aar + ')' : '');
    li.appendChild(b);
    liste.appendChild(li);
  }
}

function tegnAlt() {
  tegnListe();
  tegnGenrer();
  tegnGenreTilstand();
  tegnPuljeOgSpin();
  tegnNoegle();
  tegnFremdrift();
}

// ---------- Hentning ----------
function gemGenrer() { gemLager('filmhjul.genrer', Array.from(tilst.genrer)); }
function gemUdelukkede() { gemLager('filmhjul.udelukkede', Array.from(tilst.udelukkede)); }

function anvendFilmSvar(svar) {
  if (svar.fremdrift) tilst.fremdrift = svar.fremdrift;
  if (svar.uaendret) return false;
  tilst.film = svar.film || [];
  tilst.version = svar.version;
  // Valgte genrer, som ikke findes i listen, ryddes først, når alle opslag er færdige.
  // Før det mangler genrerne måske bare, fordi filmene endnu ikke er slået op.
  const afventer = tilst.film.some((f) => f.status === 'afventer');
  if (tilst.film.length > 0 && !afventer) {
    const findes = new Set(genreOversigt(tilst.film).map((g) => g.navn));
    let ryddet = false;
    for (const g of Array.from(tilst.genrer)) {
      if (!findes.has(g)) { tilst.genrer.delete(g); ryddet = true; }
    }
    if (ryddet) gemGenrer();
  }
  return true;
}

async function hentFilm(forst = false) {
  const svar = await api.film(forst ? null : tilst.version);
  const aendret = anvendFilmSvar(svar);
  if (aendret) {
    tegnAlt();
    opfriskEfterData();
  } else {
    tegnFremdrift();
    tegnNoegle();
  }
  planlaegPoll();
}

function planlaegPoll() {
  clearTimeout(tilst.poller);
  tilst.poller = null;
  if (tilst.fremdrift && tilst.fremdrift.aktiv) {
    tilst.poller = setTimeout(async () => {
      try { await hentFilm(); } catch (e) { fejlBesked(e); }
    }, 1000);
  }
}

async function start() {
  try {
    const t = await api.tilstand();
    tilst.kilde = t.kilde;
    tilst.liste = t.liste;
    if (t.fremdrift) tilst.fremdrift = t.fremdrift;
    await hentFilm(true);
  } catch (e) {
    fejlBesked(e);
  }
  tegnAlt();
}

// ---------- Liste ind ----------
function listeBesked(svar) {
  const dele = [];
  const l = svar.liste;
  dele.push('Listen «' + l.navn + '» er indlæst med ' + l.antal + (l.antal === 1 ? ' film.' : ' film.'));
  if (svar.sprungetOver) dele.push(svar.sprungetOver + (svar.sprungetOver === 1 ? ' række blev sprunget over.' : ' rækker blev sprunget over.'));
  if (svar.dubletter) dele.push(svar.dubletter + (svar.dubletter === 1 ? ' dublet blev fjernet.' : ' dubletter blev fjernet.'));
  const detaljer = [];
  if (svar.sprungetOver) detaljer.push(svar.sprungetOver + ' sprunget over');
  detaljer.push((svar.dubletter || 0) + (svar.dubletter === 1 ? ' dublet' : ' dubletter'));
  $('liste-detaljer').textContent = detaljer.join(', ');
  besked(dele.join(' '));
}

async function efterListe(svar) {
  tilst.liste = svar.liste;
  tilst.version = null;
  tilst.visningsNoegle = null;
  // Et åbent vinderkort hører til den gamle liste.
  skjulVinder();
  tilst.vinder = null;
  tilst.historik = [];
  tegnHistorik();
  listeBesked(svar);
  await hentFilm(true);
}

async function indlaesFil(fil) {
  if (!fil || tilst.spinner) return;
  besked('Indlæser «' + fil.name + '» …');
  try {
    await efterListe(await api.sendFil(fil));
  } catch (e) { fejlBesked(e); }
}

async function indlaesLink() {
  const url = $('link-input').value.trim();
  if (!url) { besked('Indsæt først et link.', true); return; }
  besked('Henter listen …');
  try {
    await efterListe(await api.sendLink(url));
  } catch (e) { fejlBesked(e); }
}

// ---------- Spin ----------
async function spin() {
  if (tilst.spinner || tilst.pulje.length === 0) return;
  lyd.aktiver();
  skjulVinder();
  // Sørg for, at hjulet kan ses, når det drejer (på en smal skærm ligger det under panelerne).
  const scene = $('hjul-scene').getBoundingClientRect();
  if (scene.top < 0 || scene.bottom > window.innerHeight) {
    const rolig = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    $('hjul-scene').scrollIntoView({ block: 'center', behavior: rolig ? 'auto' : 'smooth' });
  }
  // Vinderen trækkes først og ligeligt blandt hele puljen. Hjulet bygges bagefter omkring den.
  const trukket = vaelgVinder(tilst.pulje);
  tilst.spinner = true;
  // Hjulet viser spinnets felter, indtil puljen ændres.
  tilst.visningsNoegle = puljeNoegle();
  laasUdseende();
  besked('');
  try {
    // Er hele puljen allerede på hjulet, bliver felterne stående, så hjulet ikke skifter udseende ved start.
    const viste = friskeFelter();
    const helePuljen = tilst.pulje.length <= 16 && viste.length === tilst.pulje.length;
    if (!helePuljen) visFelter(bygFelter(tilst.pulje, trukket, 16));
    else if (JSON.stringify(viste) !== JSON.stringify(tilst.visteFelter)) visFelter(viste);
    lyd.spinStart();
    await hjul.spin(trukket.id, hurtig ? { varighedMs: 600 } : {});
  } catch (e) {
    tilst.spinner = false;
    laasUdseende();
    if (!(e && e.afbrudt)) {
      fejlBesked(new Error('Hjulet kunne ikke drejes: ' + (e && e.message ? e.message : 'ukendt fejl')));
    }
    return;
  }
  tilst.spinner = false;
  // Opslag kan være kommet ind, mens hjulet drejede: brug de nyeste data for vinderen.
  const vinder = tilst.film.find((f) => f.id === trukket.id) || trukket;
  tilst.vinder = vinder;
  tilst.historik = [vinder].concat(tilst.historik.filter((f) => f.id !== vinder.id)).slice(0, 12);
  tegnHistorik();
  laasUdseende();
  lyd.fanfare();
  konfetti();
  visVinder(vinder);
  glimt($('vinder-titel'));
}

function lukVinder() {
  skjulVinder();
  $('spin-knap').focus();
}

function fjernVinder() {
  const v = tilst.vinder;
  if (!v) return;
  tilst.udelukkede.add(v.id);
  gemUdelukkede();
  skjulVinder();
  tilst.vinder = null;
  tegnPuljeOgSpin();
  besked('«' + v.titel + '» er fjernet fra hjulet.');
  $('spin-knap').focus();
}

// ---------- Hændelser ----------
function bind() {
  $('fil-input').addEventListener('change', async (e) => {
    const fil = e.target.files && e.target.files[0];
    await indlaesFil(fil);
    e.target.value = '';
  });
  $('link-knap').addEventListener('click', indlaesLink);
  $('link-input').addEventListener('keydown', (e) => { if (e.key === 'Enter') indlaesLink(); });

  for (const haendelse of ['dragenter', 'dragover']) {
    document.addEventListener(haendelse, (e) => {
      e.preventDefault();
      $('dropzone').classList.add('over');
    });
  }
  for (const haendelse of ['dragleave', 'drop']) {
    document.addEventListener(haendelse, (e) => {
      e.preventDefault();
      if (haendelse === 'drop' || e.target === document.documentElement) $('dropzone').classList.remove('over');
    });
  }
  document.addEventListener('drop', (e) => {
    const fil = e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files[0];
    if (fil) indlaesFil(fil);
  });

  $('fjern-liste').addEventListener('click', async () => {
    try {
      await api.sletListe();
      tilst.liste = null;
      tilst.film = [];
      tilst.version = null;
      tilst.fremdrift = { klar: 0, total: 0, aktiv: false };
      tilst.visningsNoegle = null;
      skjulVinder();
      tilst.vinder = null;
      tilst.historik = [];
      tegnHistorik();
      $('liste-detaljer').textContent = '';
      besked('Listen er fjernet.');
      tegnAlt();
      planlaegPoll();
    } catch (e) { fejlBesked(e); }
  });

  $('noegle-gem').addEventListener('click', async () => {
    const v = $('noegle-input').value.trim();
    if (!v) { besked('Indtast først din TMDB-nøgle.', true); return; }
    besked('Afprøver nøglen …');
    try {
      const svar = await api.gemNoegle(v);
      $('noegle-input').value = '';
      tilst.kilde = svar.kilde;
      besked('Nøglen er gemt. Plakater og handling hentes nu.');
      await hentFilm(true);
    } catch (e) { fejlBesked(e); }
  });

  $('genre-liste').addEventListener('click', (e) => {
    const chip = e.target.closest('.genre-chip');
    if (!chip || tilst.spinner) return;
    const g = chip.dataset.genre;
    if (tilst.genrer.has(g)) tilst.genrer.delete(g); else tilst.genrer.add(g);
    chip.setAttribute('aria-pressed', tilst.genrer.has(g) ? 'true' : 'false');
    gemGenrer();
    tegnPuljeOgSpin();
  });
  $('genre-tilstand').addEventListener('click', () => {
    tilst.genreTilstand = tilst.genreTilstand === 'alle' ? 'mindst-en' : 'alle';
    tegnGenreTilstand();
    tegnPuljeOgSpin();
  });
  $('ryd-genrer').addEventListener('click', () => {
    tilst.genrer.clear();
    gemGenrer();
    for (const c of document.querySelectorAll('.genre-chip')) c.setAttribute('aria-pressed', 'false');
    tegnPuljeOgSpin();
  });
  $('nulstil-udelukkede').addEventListener('click', () => {
    tilst.udelukkede.clear();
    gemUdelukkede();
    tegnPuljeOgSpin();
    besked('Alle film er sat tilbage på hjulet.');
  });

  $('spin-knap').addEventListener('click', spin);
  $('spin-igen').addEventListener('click', spin);
  $('fjern-vinder').addEventListener('click', fjernVinder);
  $('luk-vinder').addEventListener('click', lukVinder);
  $('vinder').addEventListener('click', (e) => { if (e.target === $('vinder')) lukVinder(); });
  $('historik').addEventListener('click', (e) => {
    const b = e.target.closest('button');
    if (!b || tilst.spinner) return;
    const f = tilst.film.find((x) => x.id === b.dataset.filmId);
    if (f) { tilst.vinder = f; visVinder(f); }
  });

  $('lyd-knap').addEventListener('click', () => {
    lyd.aktiver();
    lyd.lydloes = !lyd.lydloes;
    tegnLyd();
    lyd.klik();
  });

  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && !$('vinder').hidden) { lukVinder(); return; }
    if (e.key === ' ' || e.code === 'Space') {
      const t = e.target;
      const tag = t && t.tagName ? t.tagName.toLowerCase() : '';
      if (['input', 'textarea', 'select', 'button', 'a', 'summary'].includes(tag) || (t && t.isContentEditable)) return;
      e.preventDefault();
      spin();
    }
  });

  let tidspunkt = null;
  window.addEventListener('resize', () => {
    clearTimeout(tidspunkt);
    tidspunkt = setTimeout(() => hjul.tilpas(), 100);
  });

  const logo = $('tmdb-logo');
  const skjulLogo = () => { logo.hidden = true; };
  logo.addEventListener('error', skjulLogo);
  if (logo.complete && logo.naturalWidth === 0) skjulLogo();
}

function tegnLyd() {
  const til = !lyd.lydloes;
  const k = $('lyd-knap');
  k.setAttribute('aria-pressed', til ? 'true' : 'false');
  k.textContent = til ? 'Lyd: til' : 'Lyd: fra';
}

bind();
tegnLyd();
tegnAlt();
start();
