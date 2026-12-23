#!/usr/bin/env python3
"""Browsertest af hele Filmhjulet: rigtig server (--testdata) og rigtig Chromium.

Kør: cd filmhjul && ../.venv/bin/python -m unittest tests.test_browser -v
"""
import csv
import functools
import http.server
import json
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

from playwright.sync_api import sync_playwright

ROD = Path(__file__).resolve().parent.parent
TESTDATA = ROD / "testdata"
SKAERM = ROD / "tests" / "skaermbilleder"
FILM_JSON = {f["imdbId"]: f for f in json.loads((TESTDATA / "film.json").read_text(encoding="utf-8"))["film"]}
CSV_FIL = TESTDATA / "liste-imdb.csv"
TEKST_FIL = TESTDATA / "liste-tekst.txt"

GENRE_DA = {
    "Action": "Action", "Adventure": "Eventyr", "Animation": "Animation", "Biography": "Biografi",
    "Comedy": "Komedie", "Crime": "Krimi", "Documentary": "Dokumentar", "Drama": "Drama",
    "Family": "Familie", "Fantasy": "Fantasy", "Film-Noir": "Film noir", "History": "Historie",
    "Horror": "Gyser", "Music": "Musik", "Musical": "Musical", "Mystery": "Mysterie",
    "Romance": "Romantik", "Sci-Fi": "Science fiction", "Short": "Kortfilm", "Sport": "Sport",
    "Thriller": "Thriller", "War": "Krig", "Western": "Western",
}

LOGO_SVG = '<svg xmlns="http://www.w3.org/2000/svg" width="40" height="10"><rect width="40" height="10" fill="#01b4e4"/></svg>'


def laes_csv():
    """Film fra liste-imdb.csv uden dubletter: [{id, titel, aar, genrer(da), karakter, tid}]."""
    set_id, ud = set(), []
    with open(CSV_FIL, encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            if r["Const"] in set_id:
                continue
            set_id.add(r["Const"])
            ud.append({
                "id": r["Const"], "karakter": float(r["IMDb Rating"]), "tid": int(r["Runtime (mins)"]),
                "genrer": [GENRE_DA[g.strip()] for g in r["Genres"].split(",")],
            })
    return ud


CSV_FILM = laes_csv()


def tekst_antal():
    linjer = [l.strip() for l in TEKST_FIL.read_text(encoding="utf-8").splitlines()]
    return len([l for l in linjer if l and not l.startswith("#")])


def forventet_tid(min_):
    t, m = divmod(min_, 60)
    return f"{m} min" if t == 0 else (f"{t} t" if m == 0 else f"{t} t {m} min")


class Basis(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = tempfile.mkdtemp(prefix="filmhjul-test-")
        cls.fejllog = open(Path(cls.data) / "server-stderr.log", "w+")
        cls.server = subprocess.Popen(
            ["python3", str(ROD / "filmhjul.py"), "--port", "0", "--testdata",
             "--data", str(Path(cls.data) / "data")],
            stdout=subprocess.PIPE, stderr=cls.fejllog, text=True, cwd=str(ROD),
        )
        linje = cls.server.stdout.readline()
        m = re.search(r"http://127\.0\.0\.1:(\d+)", linje)
        if not m:
            cls.server.kill()
            raise RuntimeError("Serveren startede ikke: " + repr(linje))
        cls.port = int(m.group(1))
        cls.url = f"http://127.0.0.1:{cls.port}"
        # lille filserver til link-testen
        handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(TESTDATA))
        handler.log_message = lambda *a, **k: None
        cls.fil_server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        cls.fil_port = cls.fil_server.server_address[1]
        threading.Thread(target=cls.fil_server.serve_forever, daemon=True).start()
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        try:
            cls.browser.close()
            cls.pw.stop()
        finally:
            cls.fil_server.shutdown()
            cls.fil_server.server_close()
            cls.server.terminate()
            try:
                cls.server.wait(5)
            except subprocess.TimeoutExpired:
                cls.server.kill()
            cls.fejllog.close()
            shutil.rmtree(cls.data, ignore_errors=True)

    def setUp(self):
        self.fejl = []
        self.eksterne = []
        self.kontekster = []
        # serveren husker listen mellem tests: start hver test tom
        req = urllib.request.Request(self.url + "/api/liste", method="DELETE")
        urllib.request.urlopen(req).read()
        SKAERM.mkdir(parents=True, exist_ok=True)

    def tearDown(self):
        for k in self.kontekster:
            try:
                k.close()
            except Exception:
                pass

    def tjek_fejl(self):
        self.assertEqual(self.eksterne, [], "kald til andet end 127.0.0.1")
        self.assertEqual(self.fejl, [], "konsol- eller sidefejl")

    # ---------- hjælpere ----------
    def ny_side(self, hurtig=True, bredde=1280, hoejde=850, mobil=False, sti="/"):
        k = self.browser.new_context(
            viewport={"width": bredde, "height": hoejde}, device_scale_factor=1,
            is_mobile=mobil, has_touch=mobil,
        )
        self.kontekster.append(k)

        def rute(route):
            u = urlparse(route.request.url)
            if u.hostname == "www.themoviedb.org":
                route.fulfill(status=200, content_type="image/svg+xml", body=LOGO_SVG)
            elif u.hostname == "127.0.0.1":
                route.continue_()
            else:
                self.eksterne.append(route.request.url)
                route.abort()

        k.route("**/*", rute)
        side = k.new_page()
        side.on("console", lambda m: self.fejl.append("console." + m.type + ": " + m.text) if m.type == "error" else None)
        side.on("pageerror", lambda e: self.fejl.append("pageerror: " + str(e)))
        side.set_default_timeout(15000)
        side.goto(self.url + sti + ("?hurtig=1" if hurtig else ""))
        side.wait_for_function("window.filmhjul !== undefined")
        side.wait_for_timeout(300)
        return side

    def upload(self, side, fil, antal):
        side.set_input_files("#fil-input", str(fil))
        side.wait_for_function(f"window.filmhjul.film.length === {antal}")

    def opslag_faerdige(self, side):
        side.wait_for_function(
            "window.filmhjul.film.length>0 && window.filmhjul.film.every(f=>f.status!=='afventer')", timeout=20000)
        side.wait_for_selector("#fremdrift", state="hidden", timeout=20000)

    def puljetal(self, side):
        return int(re.search(r"\d+", side.inner_text("#pulje-antal")).group())

    def genre(self, side, navn):
        side.click(f'#genre-liste .genre-chip[data-genre="{navn}"]')

    def chip_antal(self, side):
        return side.evaluate(
            "Object.fromEntries([...document.querySelectorAll('#genre-liste .genre-chip')]"
            ".map(c=>[c.dataset.genre, parseInt(c.querySelector('.chip-antal').textContent)]))")

    def felt_ids(self, side):
        return side.evaluate("window.filmhjul.hjul.felter.map(f=>f.id)")

    def spin(self, side, knap="#spin-knap"):
        side.click(knap)
        side.wait_for_selector("#vinder", state="visible")
        side.wait_for_function("!window.filmhjul.hjul.spinner")
        return side.get_attribute("#vinder", "data-film-id")

    # ---------- 1 ----------
    def test_01_tom_start(self):
        side = self.ny_side()
        self.assertTrue(side.is_visible("#tom-tilstand"))
        self.assertIn("Velkommen", side.inner_text("#tom-tilstand"))
        self.assertTrue(side.is_disabled("#spin-knap"))
        self.assertGreater(len(side.inner_text("#spin-hjaelp").strip()), 5, "ingen forklaring på slået-fra spin-knap")
        self.assertTrue(side.is_hidden("#vinder"))
        self.assertEqual(self.puljetal(side), 0)
        side.screenshot(path=str(SKAERM / "samlet-tom.png"))
        self.tjek_fejl()

    # ---------- 2 ----------
    def test_02_upload_csv(self):
        side = self.ny_side()
        side.set_input_files("#fil-input", str(CSV_FIL))
        side.wait_for_function("window.filmhjul.film.length === 12")
        self.assertEqual(self.puljetal(side), 12)
        self.assertRegex(side.inner_text("#besked"), r"(?i)dublet")
        self.opslag_faerdige(side)
        self.assertTrue(side.is_hidden("#fremdrift"))
        forv = {}
        for f in CSV_FILM:
            for g in f["genrer"]:
                forv[g] = forv.get(g, 0) + 1
        self.assertEqual(self.chip_antal(side), forv)
        self.assertEqual(forv["Gyser"], 2)
        self.assertIn("Science fiction", forv)
        self.assertTrue(side.is_hidden("#tom-tilstand"))
        self.assertTrue(side.is_enabled("#spin-knap"))
        self.tjek_fejl()

    # ---------- 3 ----------
    def test_03_genrefilter(self):
        side = self.ny_side()
        self.upload(side, CSV_FIL, 12)
        self.opslag_faerdige(side)
        e_gy = {f["id"] for f in CSV_FILM if "Gyser" in f["genrer"]}
        e_sf = {f["id"] for f in CSV_FILM if "Science fiction" in f["genrer"]}
        self.genre(side, "Gyser")
        self.assertEqual(self.puljetal(side), len(e_gy))
        self.assertEqual(len(e_gy), 2)
        self.assertEqual(side.get_attribute('.genre-chip[data-genre="Gyser"]', "aria-pressed"), "true")
        self.genre(side, "Science fiction")
        self.assertEqual(self.puljetal(side), len(e_gy | e_sf))
        self.assertEqual(side.evaluate("window.filmhjul.pulje.length"), len(e_gy | e_sf))
        side.click("#genre-tilstand")
        self.assertEqual(side.get_attribute("#genre-tilstand", "data-tilstand"), "alle")
        self.assertEqual(self.puljetal(side), len(e_gy & e_sf))
        self.assertEqual(len(e_gy & e_sf), 1)
        # tom pulje: Gyser og Western med "alle"
        self.genre(side, "Science fiction")
        self.genre(side, "Western")
        self.assertEqual(self.puljetal(side), 0)
        self.assertTrue(side.is_disabled("#spin-knap"))
        self.assertGreater(len(side.inner_text("#spin-hjaelp").strip()), 5)
        side.click("#ryd-genrer")
        self.assertEqual(self.puljetal(side), 12)
        self.assertTrue(side.is_enabled("#spin-knap"))
        for c in side.query_selector_all("#genre-liste .genre-chip"):
            self.assertEqual(c.get_attribute("aria-pressed"), "false")
        self.tjek_fejl()

    # ---------- 4 ----------
    def test_04_spin_og_vinderkort(self):
        side = self.ny_side()
        self.upload(side, CSV_FIL, 12)
        self.opslag_faerdige(side)
        self.genre(side, "Gyser")
        felter_foer = self.felt_ids(side)
        vinder = self.spin(side)
        self.assertIn(vinder, {"tt0081505", "tt0078748"})
        self.assertEqual(side.evaluate("window.filmhjul.hjul.feltVedViser()"), vinder)
        self.assertEqual(sorted(felter_foer), sorted(self.felt_ids(side)))
        side.wait_for_function(
            "(()=>{const i=document.getElementById('vinder-plakat');return i.complete&&i.naturalWidth>0})()")
        self.assertTrue(side.is_visible("#vinder-plakat"))
        film = FILM_JSON[vinder]
        self.assertEqual(side.inner_text("#vinder-titel"), film["titel"])
        if vinder == "tt0081505":
            self.assertEqual(side.inner_text("#vinder-titel"), "Ondskabens hotel")
        csvf = next(f for f in CSV_FILM if f["id"] == vinder)
        self.assertEqual(side.inner_text("#vinder-karakter").strip(), "IMDb " + f"{csvf['karakter']:.1f}".replace(".", ","))
        self.assertEqual(side.inner_text("#vinder-tid").strip(), forventet_tid(csvf["tid"]))
        self.assertIn(str(film["aar"]), side.inner_text("#vinder-aar"))
        self.assertIn("Gyser", side.inner_text("#vinder-genrer"))
        self.assertEqual(side.get_attribute("#vinder-imdb", "href"), f"https://www.imdb.com/title/{vinder}/")
        self.assertEqual(side.get_attribute("#vinder-imdb", "target"), "_blank")
        self.assertIn("noopener", side.get_attribute("#vinder-imdb", "rel"))
        self.assertTrue(side.is_hidden("#vinder-pladsholder"))
        self.assertEqual(side.inner_text("#vinder-handling").strip(), film["handling"])
        side.wait_for_timeout(1200)
        side.screenshot(path=str(SKAERM / "samlet-vinder.png"))
        self.tjek_fejl()

    # ---------- 5 ----------
    def test_05_fjern_fra_hjulet(self):
        side = self.ny_side()
        self.upload(side, CSV_FIL, 12)
        self.opslag_faerdige(side)
        self.genre(side, "Gyser")
        self.assertEqual(self.puljetal(side), 2)
        vinder = self.spin(side)
        side.click("#fjern-vinder")
        self.assertTrue(side.is_hidden("#vinder"))
        self.assertEqual(self.puljetal(side), 1)
        self.assertNotIn(vinder, side.evaluate("window.filmhjul.pulje.map(f=>f.id)"))
        self.assertTrue(side.is_visible("#nulstil-udelukkede"))
        side.reload()
        side.wait_for_function("window.filmhjul && window.filmhjul.film.length === 12")
        side.wait_for_timeout(300)
        self.assertEqual(self.puljetal(side), 1)
        self.assertEqual(side.get_attribute('.genre-chip[data-genre="Gyser"]', "aria-pressed"), "true")
        self.assertNotIn(vinder, self.felt_ids(side))
        side.click("#nulstil-udelukkede")
        self.assertEqual(self.puljetal(side), 2)
        self.assertTrue(side.is_hidden("#nulstil-udelukkede"))
        self.assertEqual(side.evaluate("localStorage.getItem('filmhjul.udelukkede')"), "[]")
        self.tjek_fejl()

    # ---------- 6 ----------
    def test_06_stor_pulje(self):
        side = self.ny_side()
        n = tekst_antal() - 1  # én dublet (tt0068646 optræder to gange)
        self.assertEqual(n, 29)
        self.upload(side, TEKST_FIL, n)
        self.opslag_faerdige(side)
        self.assertEqual(self.puljetal(side), 29)
        self.assertEqual(len(self.felt_ids(side)), 16)
        for i in range(8):
            vinder = self.spin(side, "#spin-knap" if i == 0 else "#spin-igen")
            felter = side.evaluate("window.filmhjul.hjul.felter.map(f=>({id:f.id,tekst:f.tekst}))")
            ids = [f["id"] for f in felter]
            self.assertEqual(len(ids), 16, f"spin {i}")
            self.assertEqual(len(set(ids)), 16, f"dubletter på hjulet, spin {i}")
            self.assertIn(vinder, ids, f"spin {i}: vinderen er ikke på hjulet")
            self.assertEqual(side.evaluate("window.filmhjul.hjul.feltVedViser()"), vinder, f"spin {i}")
            for f in felter:
                self.assertNotRegex(f["tekst"], r"^(tt\d+|x[0-9a-f]{10})$", f"id som titel på hjulet: {f}")
        self.tjek_fejl()

    # ---------- 7 ----------
    def test_07_film_uden_data(self):
        side = self.ny_side()
        self.upload(side, TEKST_FIL, 29)
        self.opslag_faerdige(side)
        andre = side.evaluate(
            "window.filmhjul.film.filter(f=>f.status!=='ikke-fundet').map(f=>f.id)")
        self.assertEqual(len(andre), 28)
        side.evaluate("(ids)=>localStorage.setItem('filmhjul.udelukkede', JSON.stringify(ids))", andre)
        side.reload()
        side.wait_for_function("window.filmhjul && window.filmhjul.film.length === 29")
        side.wait_for_timeout(300)
        self.assertEqual(self.puljetal(side), 1)
        vinder = self.spin(side)
        film = side.evaluate("window.filmhjul.film.find(f=>f.status==='ikke-fundet')")
        self.assertEqual(vinder, film["id"])
        self.assertTrue(side.is_hidden("#vinder-plakat"))
        self.assertTrue(side.is_visible("#vinder-pladsholder"))
        self.assertTrue(side.is_hidden("#vinder-imdb"))
        self.assertIn("ikke findes", side.inner_text("#vinder-titel"))
        side.wait_for_timeout(1200)
        side.screenshot(path=str(SKAERM / "samlet-uden-plakat.png"))
        self.tjek_fejl()

    # ---------- 8 ----------
    def test_08_lige_chancer(self):
        side = self.ny_side()
        self.upload(side, CSV_FIL, 12)
        self.opslag_faerdige(side)
        forv = {f["id"] for f in CSV_FILM if "Komedie" in f["genrer"]}
        self.assertEqual(len(forv), 3)
        self.genre(side, "Komedie")
        self.assertEqual(self.puljetal(side), 3)
        vindere = []
        for i in range(30):
            vindere.append(self.spin(side, "#spin-knap" if i == 0 else "#spin-igen"))
        self.assertEqual(set(vindere), forv, f"fordeling: { {v: vindere.count(v) for v in set(vindere)} }")
        self.tjek_fejl()

    # ---------- 9 ----------
    def test_09_lille_pulje_samme_felter(self):
        side = self.ny_side()
        self.upload(side, CSV_FIL, 12)
        self.opslag_faerdige(side)
        self.genre(side, "Komedie")
        for i in range(3):
            foer = self.felt_ids(side)
            self.assertEqual(len(foer), 3)
            self.spin(side, "#spin-knap" if i == 0 else "#spin-igen")
            self.assertEqual(self.felt_ids(side), foer, "felter ændret af spin (pulje 3)")
        side.click("#luk-vinder")
        side.click("#ryd-genrer")
        self.assertEqual(self.puljetal(side), 12)
        foer = self.felt_ids(side)
        self.assertEqual(len(foer), 12)
        for i in range(3):
            self.spin(side, "#spin-knap" if i == 0 else "#spin-igen")
            self.assertEqual(self.felt_ids(side), foer, "felter ændret af spin (pulje 12)")
        self.tjek_fejl()

    # ---------- 10 ----------
    def test_10_link(self):
        side = self.ny_side()
        side.fill("#link-input", f"http://127.0.0.1:{self.fil_port}/liste-tekst.txt")
        side.click("#link-knap")
        side.wait_for_function("window.filmhjul.film.length === 29")
        self.assertEqual(self.puljetal(side), 29)
        self.opslag_faerdige(side)
        side.fill("#link-input", "https://www.imdb.com/list/ls123/")
        side.click("#link-knap")
        side.wait_for_function("document.getElementById('besked').textContent.includes('Export')")
        self.assertIn("IMDb tillader ikke automatisk hentning af lister", side.inner_text("#besked"))
        self.assertEqual(self.puljetal(side), 29)
        self.assertEqual(side.evaluate("window.filmhjul.film.length"), 29)
        # tomt link og enter-tast
        side.fill("#link-input", "")
        side.click("#link-knap")
        self.assertRegex(side.inner_text("#besked"), r"(?i)link")
        # det forventede 400-svar logges af Chromium som konsolfejl; fjern kun det
        self.fejl = [f for f in self.fejl if "400" not in f]
        self.tjek_fejl()

    # ---------- 11 ----------
    def test_11_fuld_spin(self):
        side = self.ny_side(hurtig=False)
        self.upload(side, TEKST_FIL, 29)
        self.opslag_faerdige(side)
        self.genre(side, "Drama")
        side.screenshot(path=str(SKAERM / "samlet-liste.png"))
        t0 = time.monotonic()
        side.click("#spin-knap")
        side.wait_for_timeout(2000 - int((time.monotonic() - t0) * 1000))
        side.screenshot(path=str(SKAERM / "samlet-midt-i-spin.png"))
        self.assertTrue(side.evaluate("window.filmhjul.hjul.spinner"))
        self.assertTrue(side.is_disabled("#spin-knap"))
        chips = side.query_selector_all("#genre-liste .genre-chip")
        self.assertGreater(len(chips), 0)
        for c in chips:
            self.assertTrue(c.is_disabled(), "genreknap ikke slået fra under spin")
        self.assertTrue(side.is_disabled("#genre-tilstand"))
        self.assertTrue(side.is_hidden("#vinder"))
        side.wait_for_selector("#vinder", state="visible", timeout=15000)
        varighed = time.monotonic() - t0
        self.assertTrue(6.0 <= varighed <= 9.5, f"spin varede {varighed:.2f} s")
        side.wait_for_function("!window.filmhjul.hjul.spinner")
        self.assertTrue(side.is_enabled("#spin-igen"))
        vinder = side.get_attribute("#vinder", "data-film-id")
        self.assertEqual(side.evaluate("window.filmhjul.hjul.feltVedViser()"), vinder)
        self.assertIn("Drama", side.inner_text("#vinder-genrer"))
        side.click("#luk-vinder")
        self.assertTrue(side.is_enabled("#spin-knap"))
        for c in side.query_selector_all("#genre-liste .genre-chip"):
            self.assertTrue(c.is_enabled())
        self.tjek_fejl()

    # ---------- 12 ----------
    def test_12_tastatur(self):
        side = self.ny_side()
        self.upload(side, CSV_FIL, 12)
        self.opslag_faerdige(side)
        side.evaluate("document.activeElement && document.activeElement.blur()")
        side.keyboard.press("Space")
        side.wait_for_selector("#vinder", state="visible")
        side.wait_for_function("!window.filmhjul.hjul.spinner")
        side.keyboard.press("Escape")
        self.assertTrue(side.is_hidden("#vinder"))
        # mellemrum i linkfeltet drejer ikke
        side.click("#link-input")
        side.keyboard.type("a b")
        side.keyboard.press("Space")
        side.wait_for_timeout(1200)
        self.assertTrue(side.is_hidden("#vinder"))
        self.assertFalse(side.evaluate("window.filmhjul.hjul.spinner"))
        self.assertEqual(side.input_value("#link-input"), "a b ")
        # mellemrum igen på siden uden fokus: virker stadig
        side.evaluate("document.activeElement.blur()")
        side.keyboard.press("Space")
        side.wait_for_selector("#vinder", state="visible")
        self.tjek_fejl()

    # ---------- 13 ----------
    def test_13_mobil(self):
        side = self.ny_side(bredde=390, hoejde=844, mobil=True)
        self.assertEqual(side.evaluate("window.innerWidth"), 390)

        def overflow():
            return side.evaluate("""()=>{
              const w = window.innerWidth;
              const ud = [];
              for (const e of document.querySelectorAll('body *')) {
                if (e.classList.contains('skjult-input') || e.classList.contains('skjult-label') || e.classList.contains('spring-til')) continue;
                const r = e.getBoundingClientRect();
                if (r.width === 0 || r.height === 0) continue;
                if (getComputedStyle(e).position === 'fixed') continue;
                if (r.right > w + 1 || r.left < -1) ud.push(e.tagName + '#' + e.id + '.' + e.className + ' ' + Math.round(r.left) + '..' + Math.round(r.right));
              }
              return { dok: document.documentElement.scrollWidth, krop: document.body.scrollWidth, w, ud: ud.slice(0, 10) };
            }""")

        o = overflow()
        self.assertLessEqual(o["dok"], 390, o)
        self.assertLessEqual(o["krop"], 390, o)
        self.assertEqual(o["ud"], [], o)
        self.upload(side, TEKST_FIL, 29)
        self.opslag_faerdige(side)
        side.screenshot(path=str(SKAERM / "samlet-mobil.png"))
        o = overflow()
        self.assertLessEqual(o["dok"], 390, o)
        self.assertEqual(o["ud"], [], o)
        side.click("#spin-knap")
        side.wait_for_selector("#vinder", state="visible")
        side.wait_for_function("!window.filmhjul.hjul.spinner")
        side.wait_for_timeout(1200)
        side.screenshot(path=str(SKAERM / "samlet-mobil-vinder.png"))
        o = overflow()
        self.assertLessEqual(o["dok"], 390, o)
        for knap in ["#spin-igen", "#fjern-vinder", "#luk-vinder"]:
            side.locator(knap).scroll_into_view_if_needed()
            box = side.locator(knap).bounding_box()
            self.assertIsNotNone(box, knap)
            self.assertGreaterEqual(box["x"], 0, knap)
            self.assertLessEqual(box["x"] + box["width"], 390.5, knap)
            self.assertGreaterEqual(box["y"], 0, knap)
            self.assertLessEqual(box["y"] + box["height"], 844.5, knap)
            traf = side.evaluate(
                "(s)=>{const b=document.querySelector(s).getBoundingClientRect();"
                "const e=document.elementFromPoint(b.x+b.width/2,b.y+b.height/2);"
                "return !!e && !!e.closest(s)}", knap)
            self.assertTrue(traf, f"{knap} dækket af andet element")
        # spin igen via tryk
        side.tap("#spin-igen")
        side.wait_for_selector("#vinder", state="visible")
        side.locator("#luk-vinder").scroll_into_view_if_needed()
        side.tap("#luk-vinder")
        self.assertTrue(side.is_hidden("#vinder"))
        self.tjek_fejl()

    # ---------- 14 ----------
    def test_14_genindlaes_og_fjern_liste(self):
        side = self.ny_side()
        self.upload(side, CSV_FIL, 12)
        self.opslag_faerdige(side)
        side.reload()
        side.wait_for_function("window.filmhjul && window.filmhjul.film.length === 12")
        side.wait_for_timeout(300)
        self.assertEqual(self.puljetal(side), 12)
        self.assertEqual(side.inner_text("#liste-navn"), "liste-imdb.csv")
        self.assertTrue(side.is_hidden("#tom-tilstand"))
        self.assertTrue(side.is_enabled("#spin-knap"))
        self.assertGreater(len(self.felt_ids(side)), 0)
        side.click("#fjern-liste")
        side.wait_for_function("window.filmhjul.film.length === 0")
        self.assertTrue(side.is_visible("#tom-tilstand"))
        self.assertTrue(side.is_disabled("#spin-knap"))
        self.assertEqual(self.puljetal(side), 0)
        self.assertEqual(self.felt_ids(side), [])
        self.assertEqual(side.query_selector_all("#genre-liste .genre-chip"), [])
        side.reload()
        side.wait_for_function("window.filmhjul !== undefined")
        side.wait_for_timeout(400)
        self.assertTrue(side.is_visible("#tom-tilstand"))
        self.assertEqual(side.evaluate("window.filmhjul.film.length"), 0)
        self.tjek_fejl()

    # ---------- 15 ----------
    def test_15_spin_under_opslag(self):
        for forsoeg in range(3):
            self.fejl.clear()
            side = self.ny_side()
            side.set_input_files("#fil-input", str(TEKST_FIL))
            side.wait_for_function("window.filmhjul.pulje.length > 0")
            under_opslag = side.is_visible("#fremdrift")
            side.click("#spin-knap")
            side.wait_for_selector("#vinder", state="visible")
            vinder = side.get_attribute("#vinder", "data-film-id")
            self.opslag_faerdige(side)
            status = side.evaluate("(id)=>window.filmhjul.film.find(f=>f.id===id).status", vinder)
            if status != "klar" and forsoeg < 2:
                continue  # trak "Filmen der ikke findes"; prøv igen
            self.assertEqual(status, "klar")
            side.wait_for_function(
                "(()=>{const i=document.getElementById('vinder-plakat');return !i.hidden&&i.complete&&i.naturalWidth>0})()",
                timeout=5000)
            self.assertEqual(side.get_attribute("#vinder", "data-film-id"), vinder)
            self.assertNotRegex(side.inner_text("#vinder-titel"), r"^tt\d+$")
            self.assertIn(side.inner_text("#vinder-titel"), {f["titel"] for f in FILM_JSON.values()})
            self.assertTrue(side.is_hidden("#vinder-pladsholder"))
            if not under_opslag:
                self.fail("opslagene var allerede færdige, da der blev klikket: testen afprøvede ikke løbet")
            break
        self.tjek_fejl()

    # ---------- ekstra ----------
    def test_16_ugyldig_fil_beholder_listen(self):
        side = self.ny_side()
        self.upload(side, CSV_FIL, 12)
        tom = Path(self.data) / "tom.txt"
        tom.write_text("# kun en kommentar\n\n", encoding="utf-8")
        side.set_input_files("#fil-input", str(tom))
        side.wait_for_function("document.getElementById('besked').classList.contains('fejl')")
        self.assertEqual(side.evaluate("window.filmhjul.film.length"), 12)
        self.assertEqual(self.puljetal(side), 12)
        # de forventede 400-svar logges af Chromium som konsolfejl; fjern kun dem
        self.fejl = [f for f in self.fejl if "400" not in f]
        self.tjek_fejl()

    def test_17_ny_liste_fjerner_gamle_genrer_og_vinder(self):
        side = self.ny_side()
        self.upload(side, CSV_FIL, 12)
        self.opslag_faerdige(side)
        self.genre(side, "Western")
        self.assertEqual(self.puljetal(side), 1)
        self.spin(side)
        side.set_input_files("#fil-input", str(TEKST_FIL))
        side.wait_for_function("window.filmhjul.film.length === 29")
        self.opslag_faerdige(side)
        # Genrevalget skal huskes (KONTRAKT afsnit 8). Western findes også i testdata (tt0060196), så valget bevares; pulje = 1
        self.assertEqual(self.puljetal(side), 1)
        self.assertEqual(self.felt_ids(side), ["tt0060196"])
        self.tjek_fejl()


    def test_19_traek_og_slip_mens_vinderkort_er_aabent(self):
        side = self.ny_side()
        self.upload(side, CSV_FIL, 12)
        self.opslag_faerdige(side)
        self.spin(side)
        self.assertTrue(side.is_visible("#vinder"))
        tekst = TEKST_FIL.read_text(encoding="utf-8")
        side.evaluate("""(t)=>{const dt=new DataTransfer();dt.items.add(new File([t],'liste-tekst.txt',{type:'text/plain'}));
          document.dispatchEvent(new DragEvent('drop',{dataTransfer:dt,bubbles:true,cancelable:true}));}""", tekst)
        side.wait_for_function("window.filmhjul.film.length === 29")
        self.opslag_faerdige(side)
        self.assertTrue(side.is_hidden("#vinder"), "vinderkort for gammel liste står åbent efter ny liste")
        self.tjek_fejl()

    def test_18_historik_og_lukning_med_klik_udenfor(self):
        side = self.ny_side()
        self.upload(side, CSV_FIL, 12)
        self.opslag_faerdige(side)
        v1 = self.spin(side)
        self.assertTrue(side.is_visible("#historik-panel"))
        side.mouse.click(5, 5)  # klik på baggrunden uden for kortet
        self.assertTrue(side.is_hidden("#vinder"))
        side.click(f'#historik button[data-film-id="{v1}"]')
        self.assertTrue(side.is_visible("#vinder"))
        self.assertEqual(side.get_attribute("#vinder", "data-film-id"), v1)
        self.tjek_fejl()


if __name__ == "__main__":
    unittest.main(verbosity=2)
