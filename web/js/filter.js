// Rene funktioner til genrefilter. Ingen DOM.

export function genreOversigt(film) {
  const tael = new Map();
  for (const f of film) {
    for (const g of new Set(f.genrer || [])) tael.set(g, (tael.get(g) || 0) + 1);
  }
  return Array.from(tael, ([navn, antal]) => ({ navn, antal })).sort(
    (a, b) => b.antal - a.antal || a.navn.localeCompare(b.navn, 'da')
  );
}

export function filtrer(film, { genrer = new Set(), tilstand = 'mindst-en', udelukkede = new Set() } = {}) {
  return film.filter((f) => {
    if (udelukkede.has(f.id)) return false;
    if (genrer.size === 0) return true;
    const fg = f.genrer || [];
    if (tilstand === 'alle') return Array.from(genrer).every((g) => fg.includes(g));
    return Array.from(genrer).some((g) => fg.includes(g));
  });
}
