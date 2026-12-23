// Vinderkortet. Al tekst indsættes med textContent.

export function formaterSpilletid(min) {
  if (!Number.isFinite(min) || min <= 0) return '';
  const t = Math.floor(min / 60);
  const m = min % 60;
  if (t === 0) return m + ' min';
  return m === 0 ? t + ' t' : t + ' t ' + m + ' min';
}

export function formaterKarakter(film) {
  if (film.karakter == null) return '';
  const tal = Number(film.karakter).toFixed(1).replace('.', ',');
  const kilde = { imdb: 'IMDb', tmdb: 'TMDB', test: 'Testdata' }[film.karakterKilde];
  return kilde ? kilde + ' ' + tal : tal;
}

const $ = (id) => document.getElementById(id);

function saet(id, tekst) {
  const el = $(id);
  el.textContent = tekst || '';
  el.hidden = !tekst;
}

export function visVinder(film) {
  const kort = $('vinder');
  kort.dataset.filmId = film.id;
  $('vinder-titel').textContent = film.titel;
  const orig = film.originalTitel && film.originalTitel !== film.titel ? film.originalTitel : '';
  saet('vinder-original', orig);
  saet('vinder-aar', film.aar ? String(film.aar) : '');
  saet('vinder-tid', formaterSpilletid(film.spilletid));
  saet('vinder-karakter', formaterKarakter(film));
  saet('vinder-handling', film.handling);

  const genrer = $('vinder-genrer');
  genrer.textContent = '';
  for (const g of film.genrer || []) {
    const li = document.createElement('li');
    li.textContent = g;
    genrer.appendChild(li);
  }

  const link = $('vinder-imdb');
  if (film.imdbUrl) {
    link.href = film.imdbUrl;
    link.hidden = false;
  } else {
    link.removeAttribute('href');
    link.hidden = true;
  }

  const ramme = $('vinder-plakat-ramme');
  const img = $('vinder-plakat');
  const pladsholder = $('vinder-pladsholder');
  pladsholder.textContent = film.titel;
  ramme.classList.remove('vendt');
  img.onerror = () => {
    img.hidden = true;
    pladsholder.hidden = false;
  };
  if (film.plakat) {
    img.hidden = false;
    pladsholder.hidden = true;
    img.alt = 'Plakat for ' + film.titel;
    img.src = film.plakat;
  } else {
    img.hidden = true;
    img.removeAttribute('src');
    pladsholder.hidden = false;
  }
  kort.hidden = false;
  // Tving gentegning, så vendeanimationen kører hver gang.
  void ramme.offsetWidth;
  ramme.classList.add('vendt');
  $('spin-igen').focus();
}

export function skjulVinder() {
  $('vinder').hidden = true;
}
