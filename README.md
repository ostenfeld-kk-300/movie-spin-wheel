# Filmhjulet

Et lokalt kasinohjul, der vælger aftenens film. Du indlæser en filmliste, vælger dagens genrer og drejer hjulet. Privat hobbyprojekt.

## Start

Kræver kun Python 3.9 eller nyere. Ingen installation.

```
cd filmhjul
python3 filmhjul.py
```

Åbn derefter `http://127.0.0.1:8765` i browseren. Serveren lytter kun på din egen maskine.

| Valg | Betydning |
|---|---|
| `--port N` | anden port (eller miljøvariablen `FILMHJUL_PORT`); `0` vælger en ledig |
| `--testdata` | kør uden net og nøgle med de 28 testfilm i `testdata/` |
| `--data STI` | anden mappe til nøgle, liste og cache (standard: `data/`) |

Prøv uden nøgle: `python3 filmhjul.py --testdata`, og upload `testdata/liste-tekst.txt`.

## Plakater og data: TMDB-nøgle

Plakater, danske titler og handling hentes fra TMDB (The Movie Database). IMDb tillader ikke automatisk hentning fra imdb.com, så siden henter ikke derfra; IMDb-id'et bruges til opslaget og til linket på vinderkortet.

1. Opret en gratis konto på themoviedb.org, og bed om en API-nøgle under kontoens indstillinger (API). Til privat, ikke-kommercielt brug er den gratis.
2. Indsæt nøglen i feltet på siden, eller start med `TMDB_API_KEY=<nøgle> python3 filmhjul.py`.

Både den korte nøgle (API Key) og den lange (API Read Access Token) kan bruges. Nøglen gemmes kun lokalt i `data/indstillinger.json`.

Uden nøgle virker hjulet stadig, men kun med det, der står i din liste.

Fejler opslagene (forkert nøgle eller ingen forbindelse), viser siden det, og du kan indsætte nøglen igen for at prøve en gang til. Vil du skifte nøgle uden om siden, så slet `data/indstillinger.json`. En nøgle i `TMDB_API_KEY` går forud for den gemte.

## Lister

Upload en fil, eller indsæt et direkte link til en fil.

- **IMDb-eksport (CSV):** åbn din liste eller watchlist på IMDb, vælg Export, og hent filen. Genrer, år, spilletid og IMDb-karakter læses direkte fra filen.
- **Tekstfil:** én film pr. linje, gerne med årstal: `Festen (1998)`. Linjer med `#` foran springes over.
- **IMDb-id'er eller IMDb-links:** `tt0154420` eller `https://www.imdb.com/title/tt0154420/`, én pr. linje.
- **CSV med egne kolonner** (fx `titel;år;genrer`) og **JSON-lister** virker også.

Et link skal pege direkte på en fil (fx en rå fil på GitHub eller et Google-regneark). Et link til en liste-side på imdb.com afvises; brug eksporten.

## Sådan trækkes vinderen

Alle film, der passer til de valgte genrer, har samme chance. Vinderen trækkes først, og derefter bygges hjulet omkring den med højst 16 felter, så titlerne kan læses.

## Test

```
python3 -m unittest tests.test_lister tests.test_api -v      # server og listeparser, kun standardbiblioteket
<python med Playwright> -m unittest tests.test_browser -v     # hele forløbet i en browser mod --testdata
<python med Playwright> tests/proev_hjul.py                   # hjulet for sig
<python med Playwright> tests/proev_flade.py                  # siden for sig, med efterlignet server
```

De tre sidste kræver Playwright for Python med Chromium. Ingen af testene går på nettet.

## Mapper

- `filmhjul.py`, `server/`: den lokale server (kun standardbiblioteket)
- `web/`: siden (HTML, CSS og JavaScript uden byggetrin)
- `testdata/`: testfilm og eksempellister
- `tests/`: test
- `data/`: oprettes ved kørsel (nøgle, liste, cache); er ikke i git
- `KONTRAKT.md`: aftalen mellem delene (datamodel, API og moduler)

## Kreditering og vilkår

This product uses the TMDB API but is not endorsed or certified by TMDB.

TMDB's API er gratis til ikke-kommercielt brug med kreditering. Cachen udløber efter 180 dage, fordi TMDB's vilkår højst tillader 6 måneder.

