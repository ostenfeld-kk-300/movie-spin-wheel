#!/usr/bin/env python3
"""Afprøvning af siden omkring hjulet (FLADE). Kør med .venv/bin/python tests/proev_flade.py"""
import functools
import http.server
import json
import re
import sys
import threading
from pathlib import Path
from urllib.parse import unquote

from playwright.sync_api import sync_playwright

ROD = Path(__file__).resolve().parent.parent
WEB = ROD / "web"
SKAERM = ROD / "tests" / "skaermbilleder"
TESTDATA = json.loads((ROD / "testdata" / "film.json").read_text(encoding="utf-8"))["film"]

STUBBE = {
    "js/hjul.js": ("text/javascript", """
export class Hjul {
  constructor(canvas, { lyd = null } = {}) { this.c = canvas; this.felter = []; this._s = false; this.lyd = lyd; this.v = null; this.tilpas(); }
  saetFelter(f) { this.felter = f; this.tilpas(); }
  get spinner() { return this._s; }
  tilpas() {
    const r = this.c.getBoundingClientRect(); const d = window.devicePixelRatio || 1;
    this.c.width = Math.max(1, Math.round((r.width || 300) * d)); this.c.height = this.c.width;
    const x = this.c.getContext('2d'); const w = this.c.width; x.clearRect(0, 0, w, w);
    const n = this.felter.length; if (!n) return;
    for (let i = 0; i < n; i++) {
      x.beginPath(); x.moveTo(w / 2, w / 2); x.arc(w / 2, w / 2, w * 0.48, (i / n) * 2 * Math.PI, ((i + 1) / n) * 2 * Math.PI);
      x.fillStyle = i % 2 ? '#b3122b' : '#16110f'; x.fill();
    }
  }
  spin(id, { varighedMs = 1000 } = {}) {
    if (this._s) return Promise.reject(new Error('Hjulet drejer allerede'));
    if (!this.felter.some((f) => f.id === id)) return Promise.reject(new Error('Ukendt vinder'));
    this._s = true; this.v = id;
    return new Promise((ok) => setTimeout(() => { this._s = false; ok(); }, varighedMs));
  }
  stop() { this._s = false; }
  feltVedViser() { return this.v; }
}"""),
    "js/lyd.js": ("text/javascript", """
export class Lyd {
  constructor() { this._l = false; }
  aktiver() {} tik() {} spinStart() {} fanfare() {} klik() {}
  get lydloes() { return this._l; }
  set lydloes(v) { this._l = !!v; }
}"""),
    "js/effekter.js": ("text/javascript", "export function konfetti() {}\nexport function glimt() {}\n"),
    "css/hjul.css": ("text/css", ".hjul-scene{width:100%}#hjul{display:block;width:100%;aspect-ratio:1/1;background:#222;border-radius:50%}"),
}

SVG = '<svg xmlns="http://www.w3.org/2000/svg" width="200" height="300"><rect width="200" height="300" fill="#7a1626"/><text x="100" y="150" fill="#f6dc8a" text-anchor="middle" font-size="20">Plakat</text></svg>'


def lav_film():
    ud = []
    for i, f in enumerate(TESTDATA):
        status = "klar"
        plakat = "/api/plakat/" + f["imdbId"]
        # Variation, så robusthed afprøves: nogle film uden plakat eller opslag.
        if i == 3:
            plakat, status = None, "ikke-fundet"
        if i == 5:
            plakat, status = None, "afventer"
        ud.append({
            "id": f["imdbId"], "imdbId": f["imdbId"], "titel": f["titel"], "originalTitel": f["originalTitel"],
            "aar": f["aar"], "genrer": f["genrer"], "spilletid": f["spilletid"], "handling": f["handling"],
            "karakter": f["karakter"], "karakterKilde": "test", "plakat": plakat,
            "imdbUrl": "https://www.imdb.com/title/%s/" % f["imdbId"], "status": status,
        })
    return ud


FILM = lav_film()
fejl = []


def tjek(betingelse, tekst):
    if not betingelse:
        fejl.append(tekst)
        print("FEJL: " + tekst)


class Stille(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()


def start_server():
    h = functools.partial(Stille, directory=str(WEB))
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), h)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


class Api:
    def __init__(self):
        self.liste = None
        self.kald = []

    def haandter(self, route):
        req = route.request
        sti = re.sub(r"^https?://[^/]+", "", req.url)
        self.kald.append((req.method, sti))
        def js(data, status=200):
            route.fulfill(status=status, content_type="application/json; charset=utf-8", body=json.dumps(data))
        fr = {"klar": len(FILM) if self.liste else 0, "total": len(FILM) if self.liste else 0, "aktiv": False}
        if sti.startswith("/api/tilstand"):
            js({"ok": True, "kilde": "testdata", "liste": self.liste, "fremdrift": fr})
        elif sti.startswith("/api/film"):
            js({"ok": True, "version": 1 if self.liste else 0, "film": FILM if self.liste else [], "fremdrift": fr})
        elif sti.startswith("/api/liste/fil") and req.method == "POST":
            navn = unquote(req.headers.get("x-filnavn", ""))
            self.liste = {"navn": navn, "format": "tekst", "antal": len(FILM)}
            js({"ok": True, "liste": self.liste, "sprungetOver": 2, "dubletter": 1})
        elif sti.startswith("/api/plakat/"):
            route.fulfill(status=200, content_type="image/svg+xml", body=SVG)
        else:
            js({"ok": False, "fejl": "Ukendt kald i test."}, 404)


def pas_stubbe(context):
    for rel, (mime, krop) in STUBBE.items():
        if not (WEB / rel).exists():
            context.route("**/" + rel, (lambda m, k: lambda r: r.fulfill(status=200, content_type=m, body=k))(mime, krop))
            if rel not in stubbet:
                stubbet.append(rel)


stubbet = []  # udfyldes af pas_stubbe


def ny_side(browser, api, **kw):
    ctx = browser.new_context(device_scale_factor=1, **kw)
    ctx.route("**/api/**", api.haandter)
    # Eksterne adresser (TMDB-logo) besvares lokalt; der går ingen trafik ud.
    ctx.route(re.compile(r"^https://(?!127\.0\.0\.1).*"), lambda r: r.fulfill(
        status=200, content_type="image/svg+xml", body='<svg xmlns="http://www.w3.org/2000/svg" width="40" height="12"><rect width="40" height="12" fill="#01b4e4"/></svg>'))
    pas_stubbe(ctx)
    side = ctx.new_page()
    side.on("console", lambda m: m.type == "error" and fejl.append("konsolfejl: " + m.text))
    side.on("pageerror", lambda e: fejl.append("sidefejl: " + str(e)))
    return ctx, side


def kun_tal(side):
    return int(re.search(r"\d+", side.inner_text("#pulje-antal")).group())


def indlaes(side, base):
    side.goto(base + "/?hurtig=1")
    side.wait_for_selector("#spin-knap")
    side.set_input_files("#fil-input", {"name": "liste.txt", "mimeType": "text/plain", "buffer": b"En verden udenfor\n"})
    side.wait_for_function("() => window.filmhjul.film.length > 0")


def main():
    SKAERM.mkdir(parents=True, exist_ok=True)
    srv = start_server()
    base = "http://127.0.0.1:%d" % srv.server_address[1]
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch()
            try:
                forloeb(browser, base)
                mobil(browser, base)
            finally:
                browser.close()
    finally:
        srv.shutdown()
        srv.server_close()
    if fejl:
        print("FEJLEDE:")
        for f in fejl:
            print(" - " + f)
        return 1
    print("(hjulmoduler: %s)" % ("stubbe for " + ", ".join(stubbet) if stubbet else "rigtige filer"))
    print("OK")
    return 0


def forloeb(browser, base):
    api = Api()
    ctx, side = ny_side(browser, api, viewport={"width": 1280, "height": 850})
    side.goto(base + "/?hurtig=1")
    side.wait_for_selector("#spin-knap")
    side.wait_for_timeout(300)
    tjek(side.is_disabled("#spin-knap"), "spin-knappen skal være slået fra uden liste")
    tjek(side.is_hidden("#vinder"), "vinderkortet skal være skjult ved start")
    tjek(side.is_visible("#tom-tilstand"), "tom tilstand skal vises")
    side.screenshot(path=str(SKAERM / "flade-tom.png"))

    # Liste ind
    side.set_input_files("#fil-input", {"name": "min liste æøå.txt", "mimeType": "text/plain", "buffer": b"En verden udenfor\n"})
    side.wait_for_function("() => window.filmhjul.film.length > 0")
    tjek(kun_tal(side) == len(FILM), "pulje-antal skal være %d, er %s" % (len(FILM), side.inner_text("#pulje-antal")))
    tjek("min liste æøå.txt" in side.inner_text("#liste-navn"), "listens navn vises ikke")
    tjek("1 dublet" in side.inner_text("#liste-detaljer") or "dublet" in side.inner_text("#liste-detaljer"), "dubletter vises ikke")
    tjek("sprunget over" in side.inner_text("#besked"), "sprunget over vises ikke i besked")

    drama = [f for f in FILM if "Drama" in f["genrer"]]
    krimi = [f for f in FILM if "Krimi" in f["genrer"]]
    begge = [f for f in FILM if "Drama" in f["genrer"] and "Krimi" in f["genrer"]]
    mindst = [f for f in FILM if "Drama" in f["genrer"] or "Krimi" in f["genrer"]]
    chip = side.locator('#genre-liste .genre-chip[data-genre="Drama"]')
    tjek("%d" % len(drama) in chip.inner_text(), "Drama-chip viser ikke antal %d: %s" % (len(drama), chip.inner_text()))
    side.screenshot(path=str(SKAERM / "flade-liste.png"))

    # Genrefilter, både mindst-en og alle
    chip.click()
    tjek(chip.get_attribute("aria-pressed") == "true", "Drama-chip skal være trykket")
    tjek(kun_tal(side) == len(drama), "pulje efter Drama skal være %d, er %d" % (len(drama), kun_tal(side)))
    side.click('#genre-liste .genre-chip[data-genre="Krimi"]')
    tjek(kun_tal(side) == len(mindst), "mindst-en Drama+Krimi skal give %d, er %d" % (len(mindst), kun_tal(side)))
    side.click("#genre-tilstand")
    tjek(kun_tal(side) == len(begge), "alle Drama+Krimi skal give %d, er %d" % (len(begge), kun_tal(side)))
    side.click("#genre-tilstand")
    side.click('#genre-liste .genre-chip[data-genre="Krimi"]')
    tjek(kun_tal(side) == len(drama), "tilbage til Drama skal give %d" % len(drama))
    ls = side.evaluate("() => localStorage.getItem('filmhjul.genrer')")
    tjek(ls is not None and "Drama" in ls, "valgte genrer huskes ikke i localStorage")

    # Spin
    foer = kun_tal(side)
    side.click("#spin-knap")
    side.wait_for_timeout(100)
    tjek(side.is_disabled("#spin-knap") and side.is_disabled('#genre-liste .genre-chip[data-genre="Drama"]'),
         "knapper skal være låst mens hjulet drejer")
    side.wait_for_selector("#vinder:not([hidden])", timeout=10000)
    vid = side.get_attribute("#vinder", "data-film-id")
    tjek(vid in {f["id"] for f in drama}, "vinderen %s hører ikke til puljen med Drama" % vid)
    tjek(side.inner_text("#vinder-titel").strip() != "", "vinderens titel er tom")
    tjek(side.locator("#vinder-plakat").get_attribute("src") is not None or side.is_visible("#vinder-pladsholder"),
         "hverken plakat eller pladsholder")
    side.wait_for_timeout(1100)
    side.screenshot(path=str(SKAERM / "flade-vinder.png"))

    # Escape lukker, og historikken har en post
    side.keyboard.press("Escape")
    tjek(side.is_hidden("#vinder"), "Escape skal lukke vinderkortet")
    tjek(side.locator("#historik li").count() == 1, "historik skal have 1 vinder")

    # Spin igen via mellemrum, derefter fjern
    side.evaluate("() => document.activeElement && document.activeElement.blur()")
    side.keyboard.press("Space")
    side.wait_for_selector("#vinder:not([hidden])", timeout=10000)
    vid = side.get_attribute("#vinder", "data-film-id")
    side.click("#fjern-vinder")
    tjek(kun_tal(side) == foer - 1, "puljen skal være %d efter fjern, er %d" % (foer - 1, kun_tal(side)))
    tjek(vid not in {f["id"] for f in side.evaluate("() => window.filmhjul.pulje")}, "fjernet film er stadig i puljen")
    tjek(side.is_visible("#nulstil-udelukkede"), "nulstil-knappen skal vises")
    side.click("#nulstil-udelukkede")
    tjek(kun_tal(side) == foer, "nulstil skal give puljen tilbage")

    # Rene funktioner i siden
    res = side.evaluate("""async () => {
      const u = await import('/js/udtraek.js'); const f = await import('/js/filter.js');
      const t = new Array(16).fill(0);
      for (let i = 0; i < 32000; i++) t[u.tilfaeldigtHeltal(16)]++;
      const mk = (n) => Array.from({length: n}, (_, i) => ({id: 'tt' + String(1000000 + i), titel: 'F' + i, plakat: null, genrer: ['A']}));
      const p28 = mk(28), v = p28[7];
      const a = u.bygFelter(p28, v);
      const p5 = mk(5);
      const b = u.bygFelter(p5, p5[2]);
      const ids = (x) => x.map((e) => e.id);
      const film = [
        {id: 'a', genrer: ['Drama', 'Krimi']}, {id: 'b', genrer: ['Drama']}, {id: 'c', genrer: ['Krimi']}, {id: 'd', genrer: []}];
      return {
        min: Math.min(...t), maks: Math.max(...t), sum: t.reduce((x, y) => x + y, 0),
        antalA: a.length, dubA: new Set(ids(a)).size, harV: ids(a).includes(v.id),
        antalB: b.length, dubB: new Set(ids(b)).size, harB: ids(b).includes(p5[2].id),
        mindst: f.filtrer(film, {genrer: new Set(['Drama', 'Krimi']), tilstand: 'mindst-en', udelukkede: new Set()}).length,
        alle: f.filtrer(film, {genrer: new Set(['Drama', 'Krimi']), tilstand: 'alle', udelukkede: new Set()}).length,
        ingen: f.filtrer(film, {genrer: new Set(), tilstand: 'alle', udelukkede: new Set()}).length,
        udel: f.filtrer(film, {genrer: new Set(), tilstand: 'alle', udelukkede: new Set(['a'])}).length,
        oversigt: f.genreOversigt(film).map((g) => g.navn + g.antal).join(','),
      };
    }""")
    tjek(res["sum"] == 32000, "sum af 32.000 trækninger")
    tjek(1700 <= res["min"] and res["maks"] <= 2300, "tilfaeldigtHeltal(16) uden for 1700-2300: %s-%s" % (res["min"], res["maks"]))
    tjek(res["antalA"] == 16 and res["dubA"] == 16 and res["harV"], "bygFelter(28) forkert: %s" % res)
    tjek(res["antalB"] == 5 and res["dubB"] == 5 and res["harB"], "bygFelter(5) forkert: %s" % res)
    tjek(res["mindst"] == 3 and res["alle"] == 1 and res["ingen"] == 4 and res["udel"] == 3, "filtrer forkert: %s" % res)
    tjek(res["oversigt"] == "Drama2,Krimi2", "genreOversigt forkert: %s" % res["oversigt"])

    # Vinderens plads er jævnt fordelt blandt felterne (grov kontrol)
    pladser = side.evaluate("""async () => {
      const u = await import('/js/udtraek.js');
      const p = Array.from({length: 20}, (_, i) => ({id: 'tt' + (2000000 + i), titel: 'F' + i, plakat: null}));
      const t = new Array(16).fill(0);
      for (let i = 0; i < 8000; i++) t[u.bygFelter(p, p[0]).findIndex((f) => f.id === p[0].id)]++;
      return t;
    }""")
    tjek(min(pladser) > 350 and max(pladser) < 650, "vinderens plads er skæv: %s" % pladser)
    ctx.close()

    # Netværksfejl giver en besked, ikke en død side
    foer_fejl = len(fejl)
    ctx2, s2 = ny_side(browser, Api(), viewport={"width": 1280, "height": 850})
    ctx2.unroute("**/api/**")
    ctx2.route("**/api/**", lambda r: r.fulfill(status=502, content_type="application/json", body=json.dumps({"ok": False, "fejl": "Serveren kunne ikke nå TMDB."})))
    s2.goto(base + "/")
    s2.wait_for_selector("#besked:not([hidden])")
    tjek("TMDB" in s2.inner_text("#besked"), "serverens fejltekst vises ikke i #besked")
    ctx2.close()
    # Den bevidste 502 giver en forventet "Failed to load resource" i konsollen.
    fejl[foer_fejl:] = [f for f in fejl[foer_fejl:] if "status of 502" not in f]


def mobil(browser, base):
    api = Api()
    ctx, side = ny_side(browser, api, viewport={"width": 390, "height": 844})
    indlaes(side, base)
    side.wait_for_timeout(400)
    sw = side.evaluate("() => [document.documentElement.scrollWidth, document.documentElement.clientWidth]")
    tjek(sw[0] <= sw[1], "vandret rulning på mobil: %s" % sw)
    side.screenshot(path=str(SKAERM / "flade-mobil.png"), full_page=True)
    ctx.close()
    ctx, side = ny_side(browser, api, viewport={"width": 360, "height": 740})
    indlaes(side, base)
    side.click("#spin-knap")
    side.wait_for_selector("#vinder:not([hidden])", timeout=10000)
    sw = side.evaluate("() => [document.documentElement.scrollWidth, document.documentElement.clientWidth]")
    tjek(sw[0] <= sw[1], "vandret rulning med vinderkort på 360 px: %s" % sw)
    side.screenshot(path=str(SKAERM / "flade-mobil-vinder.png"))
    ctx.close()


if __name__ == "__main__":
    sys.exit(main())
