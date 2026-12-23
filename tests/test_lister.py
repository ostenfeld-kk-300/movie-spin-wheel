"""Tests af listeparser og genreoversættelse. Kør fra filmhjul/: python3 -m unittest tests.test_lister -v"""
from __future__ import annotations

import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from server import genrer, lister  # noqa: E402


def laes(navn):
    with open(os.path.join(ROOT, "testdata", navn), "rb") as f:
        return f.read()


class ImdbCsv(unittest.TestCase):
    def test_eksport(self):
        r = lister.fortolk(laes("liste-imdb.csv"), "liste-imdb.csv")
        self.assertEqual(r.format, "imdb-csv")
        self.assertEqual(len(r.poster), 12)
        self.assertEqual(r.dubletter, 1)
        self.assertEqual(r.sprunget, 0)
        matrix = next(p for p in r.poster if p["id"] == "tt0133093")
        self.assertEqual(matrix["genrer"], ["Action", "Science fiction"])
        self.assertEqual(matrix["karakter"], 8.7)
        self.assertEqual(matrix["spilletid"], 136)
        self.assertEqual(matrix["aar"], 1999)
        self.assertEqual(matrix["titel"], "The Matrix")
        chihiro = next(p for p in r.poster if p["id"] == "tt0245429")
        self.assertEqual(chihiro["genrer"], ["Animation", "Eventyr", "Familie"])
        self.assertEqual(chihiro["originalTitel"], "Sen to Chihiro no kamikakushi")
        titler = next(p for p in r.poster if p["id"] == "tt0060196")
        self.assertEqual(titler["titel"], "The Good, the Bad and the Ugly")


class Tekst(unittest.TestCase):
    def test_testliste(self):
        r = lister.fortolk(laes("liste-tekst.txt"), "liste-tekst.txt")
        self.assertEqual(r.format, "tekst")
        self.assertEqual(len(r.poster), 29)
        self.assertEqual(r.dubletter, 1)
        self.assertEqual(r.sprunget, 0)
        ider = [p["id"] for p in r.poster]
        self.assertIn("tt0068646", ider)       # ren id-linje
        self.assertIn("tt0468569", ider)       # IMDb-link
        runde = next(p for p in r.poster if p["titel"] == "The Matrix")
        self.assertEqual(runde["aar"], 1999)
        kantet = next(p for p in r.poster if p["titel"] == "Interstellar")
        self.assertEqual(kantet["aar"], 2014)
        uden = next(p for p in r.poster if p["titel"] == "Forrest Gump")
        self.assertIsNone(uden["aar"])
        self.assertRegex(uden["id"], r"^x[0-9a-f]{10}$")

    def test_id_for_titel_uden_id(self):
        import hashlib
        r = lister.fortolk("Fargo (1996)\n".encode(), "x.txt")
        self.assertEqual(r.poster[0]["id"], "x" + hashlib.sha1(b"fargo|1996").hexdigest()[:10])
        r = lister.fortolk("Fargo\n".encode(), "x.txt")
        self.assertEqual(r.poster[0]["id"], "x" + hashlib.sha1(b"fargo|").hexdigest()[:10])

    def test_kommentarer_og_sprunget(self):
        r = lister.fortolk("# kommentar\n\n(1999)\nAlien (1979)\n".encode(), "x.txt")
        self.assertEqual((len(r.poster), r.sprunget), (1, 1))


class Csv(unittest.TestCase):
    def test_semikolon_danske_kolonner(self):
        tekst = "Titel;År;Genrer;Spilletid\nJagten;2012;Drama;115\nDruk;2020;\"Komedie, Drama\";117\n"
        r = lister.fortolk(tekst.encode(), "x.csv")
        self.assertEqual(r.format, "csv")
        self.assertEqual([p["titel"] for p in r.poster], ["Jagten", "Druk"])
        self.assertEqual(r.poster[1]["genrer"], ["Komedie", "Drama"])
        self.assertEqual(r.poster[0]["aar"], 2012)

    def test_link_i_anden_kolonne(self):
        tekst = "Name,Link\nAlien,https://www.imdb.com/title/tt0078748/\nFargo,\n"
        r = lister.fortolk(tekst.encode(), "x.csv")
        self.assertEqual(r.format, "csv")
        self.assertEqual(r.poster[0]["id"], "tt0078748")
        self.assertEqual(r.poster[0]["imdbId"], "tt0078748")
        self.assertRegex(r.poster[1]["id"], r"^x")

    def test_tabulator(self):
        r = lister.fortolk("title\tyear\nAlien\t1979\n".encode(), "x.tsv")
        self.assertEqual(r.poster[0]["aar"], 1979)

    def test_raekker_uden_id_og_titel(self):
        r = lister.fortolk("Title,Year\nAlien,1979\n,2000\n".encode(), "x.csv")
        self.assertEqual((len(r.poster), r.sprunget), (1, 1))


class Json(unittest.TestCase):
    def test_json(self):
        data = ["tt0078748", "Fargo (1996)", {"title": "Druk", "year": 2020, "genres": ["Comedy", "Drama"]},
                {"imdbId": "tt0111161", "titel": "En verden udenfor", "genrer": "Drama"}, {}]
        r = lister.fortolk(json.dumps(data).encode(), "x.json")
        self.assertEqual(r.format, "json")
        self.assertEqual(len(r.poster), 4)
        self.assertEqual(r.sprunget, 1)
        self.assertEqual(r.poster[1]["aar"], 1996)
        self.assertEqual(r.poster[2]["genrer"], ["Komedie", "Drama"])
        self.assertEqual(r.poster[3]["id"], "tt0111161")

    def test_ugyldig_json(self):
        with self.assertRaises(lister.ListeFejl):
            lister.fortolk(b"[ikke json", "x.json")

    def test_stor_tekstliste_med_loest_anfoerselstegn(self):
        # Et anførselstegn først på en linje får CSV-læseren til at sluge resten af filen.
        tekst = '"Titel uden slutning (2001)\n' + "".join("Film nummer %d (2000)\n" % i for i in range(9000))
        r = lister.fortolk(tekst.encode("utf-8"), "stor.txt")
        self.assertEqual(r.format, "tekst")
        self.assertEqual(len(r.poster), 9001)
        self.assertEqual(r.poster[0]["aar"], 2001)


class Tegnsaet(unittest.TestCase):
    def test_bom(self):
        r = lister.fortolk(b"\xef\xbb\xbfTitle,Year\nBl\xc3\xa5b\xc3\xa6r,2000\n", "x.csv")
        self.assertEqual(r.poster[0]["titel"], "Blåbær")
        r = lister.fortolk(b"\xef\xbb\xbfAlien (1979)\n", "x.txt")
        self.assertEqual(r.poster[0]["titel"], "Alien")

    def test_cp1252(self):
        r = lister.fortolk("Title;Year\nRødgrød med fløde æøå;2001\n".encode("cp1252"), "x.csv")
        self.assertEqual(r.poster[0]["titel"], "Rødgrød med fløde æøå")

    def test_tom_fil(self):
        for indhold in (b"", b"  \n\n", b"\xef\xbb\xbf"):
            r = lister.fortolk(indhold, "tom.txt")
            self.assertEqual(r.poster, [])


class Genrer(unittest.TestCase):
    def test_imdb_navne(self):
        self.assertEqual(genrer.oversaet_navne(["Sci-Fi", "ACTION", "Film-Noir", "Reality-TV"]),
                         ["Science fiction", "Action", "Film noir", "Reality"])
        self.assertEqual(genrer.oversaet_navne([" Underlig ", "Drama", "drama"]), ["Underlig", "Drama"])

    def test_tmdb_id(self):
        self.assertEqual(genrer.fra_tmdb([{"id": 28, "name": "Action"}, {"id": 878, "name": "x"}]),
                         ["Action", "Science fiction"])
        self.assertEqual(genrer.fra_tmdb([{"id": 10759, "name": "Action & Adventure"}]), ["Action", "Eventyr"])
        self.assertEqual(genrer.fra_tmdb([{"id": 10765, "name": "Sci-Fi & Fantasy"}, {"id": 14, "name": "Fantasy"}]),
                         ["Science fiction", "Fantasy"])
        self.assertEqual(genrer.fra_tmdb([{"id": 99999, "name": "Nyt navn"}]), ["Nyt navn"])
        self.assertEqual(genrer.fra_tmdb([10770, 10768]), ["TV-film", "Krig"])


if __name__ == "__main__":
    unittest.main()
