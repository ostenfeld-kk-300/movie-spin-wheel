// Rene funktioner til udtræk af vinder og opbygning af hjulets felter. Ingen DOM.

function tilfaeldigeBytes32() {
  const buf = new Uint32Array(1);
  globalThis.crypto.getRandomValues(buf);
  return buf[0];
}

// Ligeligt fordelt heltal 0..n-1 (afvisningsmetoden, ingen modulo-skævhed).
export function tilfaeldigtHeltal(n) {
  if (!Number.isInteger(n) || n < 1) throw new Error('n skal være et positivt heltal');
  if (n === 1) return 0;
  const rum = 4294967296;
  const graense = rum - (rum % n);
  let x = tilfaeldigeBytes32();
  while (x >= graense) x = tilfaeldigeBytes32();
  return x % n;
}

export function vaelgVinder(pulje) {
  if (!pulje || pulje.length === 0) return null;
  return pulje[tilfaeldigtHeltal(pulje.length)];
}

function bland(liste) {
  const a = liste.slice();
  for (let i = a.length - 1; i > 0; i--) {
    const j = tilfaeldigtHeltal(i + 1);
    [a[i], a[j]] = [a[j], a[i]];
  }
  return a;
}

export function tilFelt(f) {
  return { id: f.id, tekst: f.titel, plakat: f.plakat || null };
}

// Vinderen plus tilfældige andre fra puljen, højst `maks` felter, vinderen på tilfældig plads.
export function bygFelter(pulje, vinder, maks = 16) {
  const andre = bland(pulje.filter((f) => f.id !== vinder.id)).slice(0, Math.max(0, maks - 1));
  const valgte = andre.concat([vinder]);
  return bland(valgte).map(tilFelt);
}

// Tilfældigt udsnit til visning før første spin.
export function udsnit(pulje, maks = 16) {
  return bland(pulje).slice(0, maks).map(tilFelt);
}
