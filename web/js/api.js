// Tynd klient til serverens API. Alle fejl bliver til Error med en dansk tekst.

async function kald(url, valg) {
  let svar;
  try {
    svar = await fetch(url, valg);
  } catch (e) {
    throw new Error('Kunne ikke nå serveren. Kører filmhjul.py stadig?');
  }
  let data = null;
  try {
    data = await svar.json();
  } catch (e) {
    if (!svar.ok) throw new Error('Serveren svarede med fejl (' + svar.status + ').');
    throw new Error('Serveren gav et svar, som siden ikke kunne læse.');
  }
  if (!svar.ok || !data || data.ok === false) {
    throw new Error((data && data.fejl) || 'Noget gik galt (' + svar.status + ').');
  }
  return data;
}

export const tilstand = () => kald('/api/tilstand');
export const film = (version) => kald('/api/film' + (version != null ? '?version=' + encodeURIComponent(version) : ''));
export const sendFil = (fil) =>
  kald('/api/liste/fil', {
    method: 'POST',
    headers: { 'X-Filnavn': encodeURIComponent(fil.name) },
    body: fil,
  });
export const sendLink = (url) =>
  kald('/api/liste/link', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ url }),
  });
export const sletListe = () => kald('/api/liste', { method: 'DELETE' });
export const gemNoegle = (tmdb) =>
  kald('/api/noegle', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ tmdb }),
  });
