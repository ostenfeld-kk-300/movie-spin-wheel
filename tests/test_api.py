"""Tests af HTTP-API'et (serveren som underproces) og TMDB-kilden (faste svar, intet net).
Kør fra filmhjul/: python3 -m unittest tests.test_lister tests.test_api -v"""
from __future__ import annotations

import http.client
import http.server
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.parse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from server import metadata  # noqa: E402
from server.app import Tilstand  # noqa: E402
from server.metadata import NetFejl, NoegleUgyldig, TmdbKilde  # noqa: E402

IMDB_TEKST = ("IMDb tillader ikke automatisk hentning af lister. Åbn listen på IMDb, "
              "vælg Export, og upload CSV-filen her.")


def testfil(navn):
    with open(os.path.join(ROOT, "testdata", navn), "rb") as f:
        return f.read()


class Server:
    def __init__(self, data):
        env = {k: v for k, v in os.environ.items() if k != "TMDB_API_KEY"}
        self.fejl = open(os.path.join(data, "..", os.path.basename(data) + ".stderr"), "wb")
        self.proc = subprocess.Popen(
            [sys.executable, os.path.join(ROOT, "filmhjul.py"), "--port", "0", "--testdata", "--data", data],
            stdout=subprocess.PIPE, stderr=self.fejl, env=env, cwd=ROOT)
        linje = self.proc.stdout.readline().decode().strip()
        prefix = "Filmhjulet kører på http://127.0.0.1:"
        assert linje.startswith(prefix), linje
        self.linje = linje
        self.port = int(linje[len(prefix):])

    def kald(self, metode, sti, krop=None, headers=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
        try:
            c.request(metode, sti, body=krop, headers=headers or {})
            r = c.getresponse()
            data = r.read()
            return r.status, {k.lower(): v for k, v in r.getheaders()}, data
        finally:
            c.close()

    def json(self, metode, sti, krop=None, headers=None):
        s, h, d = self.kald(metode, sti, krop, headers)
        return s, json.loads(d.decode("utf-8"))

    def upload(self, indhold, navn="liste.txt"):
        return self.json("POST", "/api/liste/fil", indhold, {"X-Filnavn": urllib.parse.quote(navn)})

    def vent(self, tid=15):
        slut = time.time() + tid
        while time.time() < slut:
            s, d = self.json("GET", "/api/film")
            if not d["fremdrift"]["aktiv"]:
                return d
            time.sleep(0.05)
        raise AssertionError("opslag blev ikke færdige")

    def stop(self):
        self.proc.terminate()
        try:
            self.proc.wait(5)
        except subprocess.TimeoutExpired:
            self.proc.kill()
        self.proc.stdout.close()
        self.fejl.close()


class ApiBase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="filmhjul-test-")
        cls.data = os.path.join(cls.tmp, "data")
        os.makedirs(cls.data)
        cls.s = Server(cls.data)

    @classmethod
    def tearDownClass(cls):
        cls.s.stop()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def setUp(self):
        self.s.json("DELETE", "/api/liste")


class Grundlaeggende(ApiBase):
    def test_foerste_linje(self):
        self.assertRegex(self.s.linje, r"^Filmhjulet kører på http://127\.0\.0\.1:\d+$")

    def test_tilstand_foer_og_efter(self):
        st, d = self.s.json("GET", "/api/tilstand")
        self.assertEqual(st, 200)
        self.assertEqual(d, {"ok": True, "kilde": "testdata", "liste": None,
                             "fremdrift": {"klar": 0, "total": 0, "aktiv": False}})
        st, d = self.s.upload(testfil("liste-imdb.csv"), "watchlist.csv")
        self.assertEqual(st, 200)
        self.assertEqual(d["liste"], {"navn": "watchlist.csv", "format": "imdb-csv", "antal": 12})
        self.assertEqual((d["sprungetOver"], d["dubletter"]), (0, 1))
        self.s.vent()
        st, d = self.s.json("GET", "/api/tilstand")
        self.assertEqual(d["liste"]["antal"], 12)
        self.assertEqual(d["fremdrift"], {"klar": 12, "total": 12, "aktiv": False})

    def test_imdb_csv_film(self):
        self.s.upload(testfil("liste-imdb.csv"), "liste-imdb.csv")
        d = self.s.vent()
        self.assertEqual(len(d["film"]), 12)
        matrix = next(f for f in d["film"] if f["id"] == "tt0133093")
        self.assertEqual(matrix["genrer"], ["Action", "Science fiction"])
        self.assertEqual(matrix["karakter"], 8.7)
        self.assertEqual(matrix["karakterKilde"], "imdb")
        self.assertEqual(matrix["titel"], "The Matrix")
        self.assertEqual(matrix["status"], "klar")
        self.assertEqual(matrix["plakat"], "/api/plakat/tt0133093")
        self.assertEqual(matrix["imdbUrl"], "https://www.imdb.com/title/tt0133093/")
        chihiro = next(f for f in d["film"] if f["id"] == "tt0245429")
        self.assertEqual(chihiro["titel"], "Chihiro og heksene")      # kildens danske titel vinder
        self.assertEqual(chihiro["handling"] is not None, True)
        self.assertEqual(set(matrix), {"id", "imdbId", "titel", "originalTitel", "aar", "genrer", "spilletid",
                                       "handling", "karakter", "karakterKilde", "plakat", "imdbUrl", "status"})
        st, h, krop = self.s.kald("GET", matrix["plakat"])
        self.assertEqual(st, 200)
        self.assertTrue(h["content-type"].startswith("image/svg+xml"))
        self.assertEqual(h["cache-control"], "max-age=86400")
        self.assertIn(b"<svg", krop)

    def test_tekstliste(self):
        st, d = self.s.upload(testfil("liste-tekst.txt"), "liste-tekst.txt")
        self.assertEqual(st, 200)
        self.assertEqual((d["liste"]["antal"], d["liste"]["format"], d["dubletter"]), (29, "tekst", 1))
        film = self.s.vent()["film"]
        self.assertEqual(len(film), 29)
        self.assertEqual([f["status"] for f in film].count("ikke-fundet"), 1)
        gump = next(f for f in film if f["id"].startswith("x") and f["originalTitel"] == "Forrest Gump")
        self.assertEqual(gump["status"], "klar")
        self.assertEqual(gump["aar"], 1994)
        self.assertEqual(gump["imdbId"], "tt0109830")        # id'et er uændret, imdbId udfyldt
        self.assertEqual(gump["karakterKilde"], "test")
        borte = next(f for f in film if f["status"] == "ikke-fundet")
        self.assertEqual((borte["plakat"], borte["handling"], borte["genrer"]), (None, None, []))
        self.assertEqual(self.s.kald("GET", borte["plakat"] or "/api/plakat/x0000000000")[0], 404)

    def test_version(self):
        v0 = self.s.json("GET", "/api/film")[1]["version"]
        self.s.upload(testfil("liste-tekst.txt"))
        d = self.s.vent()
        self.assertGreater(d["version"], v0)
        st, u = self.s.json("GET", "/api/film?version=%d" % d["version"])
        self.assertEqual(u["uaendret"], True)
        self.assertNotIn("film", u)
        st, u = self.s.json("GET", "/api/film?version=%d" % (d["version"] - 1))
        self.assertIn("film", u)

    def test_fejl(self):
        st, d = self.s.upload(b"")
        self.assertEqual((st, d["ok"]), (400, False))
        st, d = self.s.upload(b"# kun en kommentar\n")
        self.assertEqual(st, 400)
        st, d = self.s.upload(b"x" * (5 * 1024 * 1024 + 1))
        self.assertEqual(st, 413)
        self.assertFalse(d["ok"])
        self.assertEqual(self.s.kald("GET", "/api/plakat/tt0000000")[0], 404)
        self.assertEqual(self.s.kald("GET", "/api/plakat/ugyldigt")[0], 404)
        self.assertEqual(self.s.kald("GET", "/api/plakat/..%2f..%2fetc")[0], 404)
        self.assertEqual(self.s.kald("GET", "/api/findes-ikke")[0], 404)

    def test_stier_uden_for_web(self):
        for sti in ("/../filmhjul.py", "/%2e%2e/filmhjul.py", "/..%2ffilmhjul.py", "/css/../../filmhjul.py",
                    "/%2e%2e%2fserver/app.py", "/..%5cfilmhjul.py", "/\x00"):
            st = self.s.kald("GET", sti.replace("\x00", "%00"))[0]
            self.assertIn(st, (400, 404), sti)
        st, h, _ = self.s.kald("GET", "/css/tema.css")
        self.assertEqual(st, 200)
        self.assertTrue(h["content-type"].startswith("text/css"))
        self.assertEqual(h["cache-control"], "no-store")

    def test_kald_fra_andre_sider_afvises(self):
        link = json.dumps({"url": "http://127.0.0.1:1/x.txt"}).encode()
        st, d = self.s.json("POST", "/api/liste/link", link,
                            {"Origin": "https://ond.example", "Content-Type": "text/plain"})
        self.assertEqual(st, 403)
        self.assertFalse(d["ok"])
        st, d = self.s.json("POST", "/api/liste/fil", b"Festen (1998)\n", {"Sec-Fetch-Site": "cross-site"})
        self.assertEqual(st, 403)
        st, d = self.s.json("POST", "/api/noegle", json.dumps({"tmdb": "x"}).encode(),
                            {"Origin": "null"})
        self.assertEqual(st, 403)
        st, d = self.s.json("GET", "/api/tilstand", headers={"Host": "ond.example"})
        self.assertEqual(st, 403)
        self.assertIsNone(self.s.json("GET", "/api/tilstand")[1]["liste"])
        egen = "http://127.0.0.1:%d" % self.s.port
        st, d = self.s.json("POST", "/api/liste/fil", b"Festen (1998)\n",
                            {"Origin": egen, "Sec-Fetch-Site": "same-origin", "X-Filnavn": "a.txt"})
        self.assertEqual(st, 200)
        self.assertEqual(d["liste"]["antal"], 1)

    def test_noegle_og_slet(self):
        st, d = self.s.json("POST", "/api/noegle", b'{"tmdb": "abc"}')
        self.assertEqual((st, d["ok"]), (400, False))
        self.s.upload(testfil("liste-tekst.txt"))
        self.s.vent()
        st, d = self.s.json("DELETE", "/api/liste")
        self.assertEqual((st, d), (200, {"ok": True}))
        d = self.s.json("GET", "/api/film")[1]
        self.assertEqual((d["film"], d["fremdrift"]["total"]), ([], 0))
        self.assertIsNone(self.s.json("GET", "/api/tilstand")[1]["liste"])


class LinkTest(ApiBase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        indhold = testfil("liste-tekst.txt")

        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Length", str(len(indhold)))
                self.end_headers()
                self.wfile.write(indhold)

            def log_message(self, *a):
                pass
        cls.web = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=cls.web.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.web.shutdown()
        cls.web.server_close()
        super().tearDownClass()

    def link(self, url):
        return self.s.json("POST", "/api/liste/link", json.dumps({"url": url}).encode())

    def test_lokalt_link(self):
        st, d = self.link("http://127.0.0.1:%d/liste.txt" % self.web.server_address[1])
        self.assertEqual(st, 200)
        self.assertEqual((d["liste"]["antal"], d["dubletter"], d["liste"]["navn"]), (29, 1, "liste.txt"))

    def test_afviste_links(self):
        st, d = self.link("https://www.imdb.com/list/ls123/")
        self.assertEqual((st, d["fejl"]), (400, IMDB_TEKST))
        self.assertEqual(self.link("https://m.imdb.com/x")[0], 400)
        for url in ("ftp://example.org/a.txt", "file:///etc/passwd", "", "ikke et link"):
            st, d = self.link(url)
            self.assertEqual((st, d["ok"]), (400, False), url)
        self.assertEqual(self.s.json("POST", "/api/liste/link", b"ikke json")[0], 400)

    def test_utilgaengeligt_link(self):
        st, d = self.link("http://127.0.0.1:1/x.txt")
        self.assertEqual(st, 502)


class Genstart(unittest.TestCase):
    def test_liste_overlever(self):
        tmp = tempfile.mkdtemp(prefix="filmhjul-test-")
        data = os.path.join(tmp, "data")
        os.makedirs(data)
        try:
            s = Server(data)
            try:
                s.upload(testfil("liste-imdb.csv"), "w.csv")
                foer = s.vent()
            finally:
                s.stop()
            self.assertTrue(os.path.exists(os.path.join(data, "liste.json")))
            self.assertEqual([f for f in os.listdir(data) if ".tmp" in f], [])
            s = Server(data)
            try:
                st, d = s.json("GET", "/api/tilstand")
                self.assertEqual(d["liste"], {"navn": "w.csv", "format": "imdb-csv", "antal": 12})
                efter = s.vent()
                self.assertEqual([f["id"] for f in efter["film"]], [f["id"] for f in foer["film"]])
                self.assertEqual(efter["film"], foer["film"])
            finally:
                s.stop()
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


# ---------------------------------------------------------------- TMDB med faste svar
NOEGLE = "SECRETKEY1234567890"


class FakeTmdb:
    """Svar pr. sti (uden query). Hver værdi er en liste, der bruges i rækkefølge; den sidste gentages."""

    def __init__(self, ruter):
        self.ruter = {k: list(v) for k, v in ruter.items()}
        self.kald = []

    def __call__(self, url, headers, timeout):
        d = urllib.parse.urlsplit(url)
        q = urllib.parse.parse_qs(d.query)
        sti = d.path[len("/3"):] if d.path.startswith("/3/") else d.path
        self.kald.append((sti, q, dict(headers), timeout))
        svar = self.ruter.get(sti)
        if svar is None:
            return 404, {}, b"{}"
        s = svar.pop(0) if len(svar) > 1 else svar[0]
        if isinstance(s, Exception):
            raise s
        status, hdr, data = s
        return status, hdr, data if isinstance(data, bytes) else json.dumps(data).encode()


def ok(data):
    return 200, {}, data


class TmdbTest(unittest.TestCase):
    def kilde(self, ruter, noegle=NOEGLE):
        self.fake = FakeTmdb(ruter)
        self.sovet = []
        return TmdbKilde(noegle, hent=self.fake, sov=self.sovet.append)

    FILM = {"id": 603, "title": "Matrix", "original_title": "The Matrix", "overview": "Dansk handling.",
            "poster_path": "/abc.jpg", "genres": [{"id": 28, "name": "Action"}, {"id": 878, "name": "Science Fiction"}],
            "release_date": "1999-03-30", "runtime": 136, "vote_average": 8.2347, "vote_count": 25000,
            "imdb_id": "tt0133093"}

    def test_find_med_imdb_id(self):
        k = self.kilde({"/find/tt0133093": [ok({"movie_results": [{"id": 603}], "tv_results": []})],
                        "/movie/603": [ok(self.FILM)]})
        r = k.slaa_op({"id": "tt0133093", "imdbId": "tt0133093", "titel": None})
        self.assertEqual(r["status"], "klar")
        self.assertEqual((r["titel"], r["originalTitel"], r["aar"], r["spilletid"]), ("Matrix", "The Matrix", 1999, 136))
        self.assertEqual(r["genrer"], ["Action", "Science fiction"])
        self.assertEqual((r["karakter"], r["karakterKilde"], r["poster"]), (8.2, "tmdb", "/abc.jpg"))
        sti, q, headers, timeout = self.fake.kald[0]
        self.assertEqual(q["external_source"], ["imdb_id"])
        self.assertEqual(q["language"], ["da-DK"])
        self.assertEqual(q["api_key"], [NOEGLE])
        self.assertEqual(timeout, 10)
        self.assertNotIn("Authorization", headers)

    def test_bearer(self):
        k = self.kilde({"/find/tt0133093": [ok({})]}, noegle="a.b.c")
        k.slaa_op({"id": "tt0133093", "imdbId": "tt0133093"})
        sti, q, headers, _ = self.fake.kald[0]
        self.assertEqual(headers["Authorization"], "Bearer a.b.c")
        self.assertNotIn("api_key", q)
        k2 = self.kilde({"/find/tt0133093": [ok({})]}, noegle="x" * 61)
        k2.slaa_op({"id": "tt0133093", "imdbId": "tt0133093"})
        self.assertIn("Authorization", self.fake.kald[0][2])

    def test_ikke_fundet_med_id(self):
        k = self.kilde({"/find/tt0000001": [ok({"movie_results": [], "tv_results": []})]})
        self.assertEqual(k.slaa_op({"id": "tt0000001", "imdbId": "tt0000001"}), {"status": "ikke-fundet"})

    def test_titelsoegning_med_og_uden_aar(self):
        k = self.kilde({"/search/movie": [ok({"results": []}), ok({"results": [{"id": 603}]})],
                        "/movie/603": [ok(self.FILM)]})
        r = k.slaa_op({"id": "x1", "imdbId": None, "titel": "Matrix", "aar": 1999})
        self.assertEqual(r["status"], "klar")
        soeg = [c for c in self.fake.kald if c[0] == "/search/movie"]
        self.assertEqual(len(soeg), 2)
        self.assertEqual(soeg[0][1]["year"], ["1999"])
        self.assertNotIn("year", soeg[1][1])
        self.assertEqual(soeg[0][1]["include_adult"], ["false"])
        # uden årstal i listen: ét søg uden year
        k = self.kilde({"/search/movie": [ok({"results": [{"id": 603}]})], "/movie/603": [ok(self.FILM)]})
        k.slaa_op({"id": "x1", "imdbId": None, "titel": "Matrix", "aar": None})
        self.assertEqual(len([c for c in self.fake.kald if c[0] == "/search/movie"]), 1)
        self.assertNotIn("year", self.fake.kald[0][1])
        # ingen træffere nogen steder
        k = self.kilde({"/search/movie": [ok({"results": []})]})
        self.assertEqual(k.slaa_op({"id": "x1", "titel": "Ukendt", "aar": 2000})["status"], "ikke-fundet")

    def test_serie(self):
        serie = {"id": 1396, "name": "Breaking Bad", "original_name": "Breaking Bad", "overview": "Kemilærer.",
                 "first_air_date": "2008-01-20", "episode_run_time": [47, 45], "poster_path": "/bb.jpg",
                 "genres": [{"id": 18, "name": "Drama"}, {"id": 10765, "name": "Sci-Fi & Fantasy"}],
                 "vote_average": 8.9, "vote_count": 100}
        k = self.kilde({"/find/tt0903747": [ok({"movie_results": [], "tv_results": [{"id": 1396}]})],
                        "/tv/1396": [ok(serie)]})
        r = k.slaa_op({"id": "tt0903747", "imdbId": "tt0903747"})
        self.assertEqual((r["status"], r["titel"], r["aar"], r["spilletid"]), ("klar", "Breaking Bad", 2008, 47))
        self.assertEqual(r["genrer"], ["Drama", "Science fiction", "Fantasy"])
        self.assertIsNone(r["imdbId"])

    def test_engelsk_reserve(self):
        dansk = dict(self.FILM, overview="")
        engelsk = dict(self.FILM, overview="English plot.")
        k = self.kilde({"/find/tt0133093": [ok({"movie_results": [{"id": 603}]})],
                        "/movie/603": [ok(dansk), ok(engelsk)]})
        r = k.slaa_op({"id": "tt0133093", "imdbId": "tt0133093"})
        self.assertEqual(r["handling"], "English plot.")
        sprog = [c[1]["language"] for c in self.fake.kald if c[0] == "/movie/603"]
        self.assertEqual(sprog, [["da-DK"], ["en-US"]])
        # dansk tekst findes: ingen ekstra kald
        k = self.kilde({"/find/tt0133093": [ok({"movie_results": [{"id": 603}]})], "/movie/603": [ok(self.FILM)]})
        k.slaa_op({"id": "tt0133093", "imdbId": "tt0133093"})
        self.assertEqual(len([c for c in self.fake.kald if c[0] == "/movie/603"]), 1)

    def test_karakter_uden_stemmer(self):
        k = self.kilde({"/find/tt0000001": [ok({"movie_results": [{"id": 5}]})],
                        "/movie/5": [ok(dict(self.FILM, vote_count=0, vote_average=0.0))]})
        self.assertIsNone(k.slaa_op({"id": "tt0000001", "imdbId": "tt0000001"})["karakter"])

    def test_429_og_succes(self):
        k = self.kilde({"/find/tt0133093": [(429, {"Retry-After": "3"}, b"{}"), (429, {}, b"{}"),
                                            ok({"movie_results": [{"id": 603}]})],
                        "/movie/603": [ok(self.FILM)]})
        r = k.slaa_op({"id": "tt0133093", "imdbId": "tt0133093"})
        self.assertEqual(r["status"], "klar")
        self.assertEqual(self.sovet, [3.0, 2.0])

    def test_429_giver_op(self):
        k = self.kilde({"/find/tt0133093": [(429, {}, b"{}")]})
        with self.assertRaises(metadata.TmdbFejl) as e:
            k.slaa_op({"id": "tt0133093", "imdbId": "tt0133093"})
        self.assertEqual(len(self.sovet), 3)
        self.assertNotIn(NOEGLE, str(e.exception))

    def test_401_og_noeglen_i_fejl(self):
        k = self.kilde({"/find/tt0133093": [(401, {}, b'{"status_message":"Invalid API key"}')]})
        with self.assertRaises(NoegleUgyldig) as e:
            k.slaa_op({"id": "tt0133093", "imdbId": "tt0133093"})
        self.assertNotIn(NOEGLE, str(e.exception))
        # netværksfejl, hvor den underliggende fejl indeholder URL'en med nøglen
        k = self.kilde({"/find/tt0133093": [Exception("kunne ikke nå https://x/3/find?api_key=" + NOEGLE)]})
        with self.assertRaises(NetFejl) as e:
            k.slaa_op({"id": "tt0133093", "imdbId": "tt0133093"})
        self.assertNotIn(NOEGLE, str(e.exception))
        self.assertIsNone(e.exception.__cause__)
        self.assertTrue(e.exception.__suppress_context__)
        k = self.kilde({"/find/tt0133093": [(500, {}, b"fejl")]})
        with self.assertRaises(metadata.TmdbFejl) as e:
            k.slaa_op({"id": "tt0133093", "imdbId": "tt0133093"})
        self.assertNotIn(NOEGLE, str(e.exception))
        self.assertNotIn(NOEGLE, k.rens("fejl " + NOEGLE))

    def test_konfiguration_og_plakat(self):
        k = self.kilde({"/configuration": [ok({"images": {"secure_base_url": "https://img.example/t/p/",
                                                          "poster_sizes": ["w92", "w185", "w342", "w780", "original"]}})]})
        k.tjek_noegle()
        self.assertEqual((k.billedbase, k.stoerrelse), ("https://img.example/t/p/", "w780"))
        k = self.kilde({"/configuration": [ok({"images": {"secure_base_url": "https://img.example/t/p/",
                                                          "poster_sizes": ["w92", "w500", "original"]}})]})
        k.tjek_noegle()
        self.assertEqual(k.stoerrelse, "w500")
        k = self.kilde({"/configuration": [ok({"images": {"poster_sizes": ["original"]}})]})
        k.tjek_noegle()
        self.assertEqual(k.stoerrelse, "original")
        with self.assertRaises(NoegleUgyldig):
            self.kilde({"/configuration": [(401, {}, b"{}")]}).tjek_noegle()

    def test_plakat_standardvaerdier_ved_fejl(self):
        urls = []

        def hent(url, headers, timeout):
            urls.append(url)
            if "/configuration" in url:
                return 500, {}, b""
            return 200, {}, b"\xff\xd8\xff\xe0jpegdata"
        k = TmdbKilde(NOEGLE, hent=hent)
        krop, ctype = k.plakat("/abc.jpg")
        self.assertEqual(ctype, "image/jpeg")
        self.assertEqual(urls[-1], "https://image.tmdb.org/t/p/w500/abc.jpg")
        self.assertNotIn(NOEGLE, urls[-1])

    def test_sammenfletning(self):
        res = {"status": "klar", "imdbId": "tt0133093", "titel": "Matrix (dansk)", "originalTitel": "The Matrix",
               "aar": 1998, "spilletid": 100, "genrer": ["Krimi"], "handling": "Kildens tekst", "karakter": 7.0,
               "karakterKilde": "tmdb", "poster": "/p.jpg"}
        post = {"id": "xabcdef0123", "imdbId": None, "titel": "The Matrix", "originalTitel": None, "aar": 1999,
                "genrer": ["Action"], "spilletid": None, "karakter": 8.7}
        f = metadata.flet(post, res, "klar")
        self.assertEqual(f["id"], "xabcdef0123")                 # id ændres aldrig
        self.assertEqual(f["imdbId"], "tt0133093")               # men imdbId og imdbUrl udfyldes
        self.assertEqual(f["imdbUrl"], "https://www.imdb.com/title/tt0133093/")
        self.assertEqual(f["titel"], "Matrix (dansk)")
        self.assertEqual(f["aar"], 1999)                         # filens
        self.assertEqual(f["spilletid"], 100)                    # filen har ingen
        self.assertEqual(f["genrer"], ["Action"])                # filens
        self.assertEqual((f["karakter"], f["karakterKilde"]), (8.7, "imdb"))
        self.assertEqual((f["handling"], f["plakat"]), ("Kildens tekst", "/api/plakat/xabcdef0123"))
        post2 = dict(post, genrer=[], karakter=None)
        f = metadata.flet(post2, res, "klar")
        self.assertEqual((f["genrer"], f["karakter"], f["karakterKilde"]), (["Krimi"], 7.0, "tmdb"))
        f = metadata.flet(post2, None, "ikke-fundet")
        self.assertEqual((f["titel"], f["handling"], f["plakat"], f["karakter"]), ("The Matrix", None, None, None))

    def test_cache_udloeb(self):
        tmp = tempfile.mkdtemp(prefix="filmhjul-cache-")
        try:
            nu = [1000000.0]
            c = metadata.MetaCache(tmp, nu=lambda: nu[0])
            c.gem("a", {"status": "ikke-fundet"})
            c.gem("b", {"status": "klar"})
            nu[0] += 6 * 86400
            self.assertIsNotNone(c.hent("a"))
            nu[0] += 2 * 86400
            self.assertIsNone(c.hent("a"))
            self.assertIsNotNone(c.hent("b"))
            nu[0] += 180 * 86400
            self.assertIsNone(c.hent("b"))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class TmdbIProces(unittest.TestCase):
    """Tilstand med TMDB-kilde og faste svar: 401 midt i opslagene og normal kørsel."""

    def vent(self, t):
        slut = time.time() + 15
        while t.fremdrift()["aktiv"] and time.time() < slut:
            time.sleep(0.02)
        self.assertFalse(t.fremdrift()["aktiv"])

    def test_401_stopper_opslag(self):
        tmp = tempfile.mkdtemp(prefix="filmhjul-test-")
        try:
            fake = FakeTmdb({})
            fake.__class__ = type("Fake401", (FakeTmdb,), {
                "__call__": lambda self, url, h, t: (401, {}, b'{"status_code":7}')})
            t = Tilstand(os.path.join(tmp, "d"), kilde=TmdbKilde(NOEGLE, hent=fake))
            from server import lister
            res = lister.fortolk(testfil("liste-tekst.txt"), "l.txt")
            t.saet_liste("l.txt", res)
            self.vent(t)
            film = t.film_json()["film"]
            self.assertEqual({f["status"] for f in film}, {"fejl"})
            self.assertEqual(t.tilstand_json()["kilde"], "tmdb")
            self.assertEqual(t.fremdrift()["klar"], 29)
            self.assertNotIn(NOEGLE, json.dumps(t.tilstand_json()) + json.dumps(film))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_normal_koersel_og_cache(self):
        tmp = tempfile.mkdtemp(prefix="filmhjul-test-")
        try:
            ruter = {"/find/tt0133093": [ok({"movie_results": [{"id": 603}]})],
                     "/movie/603": [ok(TmdbTest.FILM)]}
            fake = FakeTmdb(ruter)
            t = Tilstand(os.path.join(tmp, "d"), kilde=TmdbKilde(NOEGLE, hent=fake))
            from server import lister
            t.saet_liste("l.txt", lister.fortolk(b"tt0133093\nFindes ikke (2000)\n", "l.txt"))
            self.vent(t)
            film = t.film_json()["film"]
            self.assertEqual([f["status"] for f in film], ["klar", "ikke-fundet"])
            self.assertEqual((film[0]["titel"], film[0]["karakterKilde"], film[0]["plakat"]),
                             ("Matrix", "tmdb", "/api/plakat/tt0133093"))
            antal = len(fake.kald)
            t.saet_liste("l.txt", lister.fortolk(b"tt0133093\n", "l.txt"))
            self.vent(t)
            self.assertEqual(len(fake.kald), antal)             # slået op i cachen
            self.assertEqual(t.film_json()["film"][0]["status"], "klar")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
