"""Metadatakilder (TMDB og testdata), sammenfletning og cache."""
from __future__ import annotations

import hashlib
import html
import json
import os
import re
import textwrap
import time
import urllib.error
import urllib.parse
import urllib.request

from . import genrer as g

DAGE = 86400
# Tydelig afsender i stedet for Pythons standard ("Python-urllib"), som nogle tjenester afviser.
BRUGERAGENT = "Filmhjulet/1.0 (privat, lokal filmvaelger)"
CACHE_DAGE = 180
IKKE_FUNDET_DAGE = 7


class NoegleUgyldig(Exception):
    """TMDB svarede 401."""


class TmdbFejl(Exception):
    """Andre fejl fra TMDB. Teksten indeholder aldrig nøglen eller en URL."""


class NetFejl(TmdbFejl):
    """Netværksfejl (timeout, ingen forbindelse)."""


# ---------------------------------------------------------------- sammenfletning
def imdb_url(imdb_id):
    return "https://www.imdb.com/title/%s/" % imdb_id if imdb_id else None


def flet(post: dict, res, status: str) -> dict:
    """Film efter kontraktens afsnit 3. `res` er kildens resultat eller None."""
    res = res or {}
    kilde_ok = status == "klar"
    imdb_id = post.get("imdbId") or (res.get("imdbId") if kilde_ok else None)
    titel = (res.get("titel") if kilde_ok else None) or post.get("titel") or post.get("imdbId")
    original = (res.get("originalTitel") if kilde_ok else None) or post.get("originalTitel")
    aar = post.get("aar") or (res.get("aar") if kilde_ok else None)
    spilletid = post.get("spilletid") or (res.get("spilletid") if kilde_ok else None)
    genrer = list(post.get("genrer") or []) or (list(res.get("genrer") or []) if kilde_ok else [])
    if post.get("karakter") is not None:
        karakter, karakter_kilde = post["karakter"], "imdb"
    elif kilde_ok and res.get("karakter") is not None:
        karakter, karakter_kilde = res["karakter"], res.get("karakterKilde")
    else:
        karakter, karakter_kilde = None, None
    har_plakat = kilde_ok and bool(res.get("poster"))
    return {
        "id": post["id"],
        "imdbId": imdb_id,
        "titel": titel,
        "originalTitel": original,
        "aar": aar,
        "genrer": genrer,
        "spilletid": spilletid,
        "handling": (res.get("handling") or None) if kilde_ok else None,
        "karakter": karakter,
        "karakterKilde": karakter_kilde,
        "plakat": "/api/plakat/%s" % post["id"] if har_plakat else None,
        "imdbUrl": imdb_url(imdb_id),
        "status": status,
    }


# ---------------------------------------------------------------- cache
def cache_noegle(post: dict) -> str:
    if post.get("imdbId"):
        return post["imdbId"]
    return "t|%s|%s" % ((post.get("titel") or "").lower(), post.get("aar") or "")


class MetaCache:
    def __init__(self, mappe, nu=time.time):
        self.mappe = mappe
        self.nu = nu

    def _sti(self, noegle):
        return os.path.join(self.mappe, hashlib.sha1(noegle.encode("utf-8")).hexdigest() + ".json")

    def hent(self, noegle):
        try:
            with open(self._sti(noegle), encoding="utf-8") as f:
                post = json.load(f)
            alder = self.nu() - float(post["gemt"])
            data = post["data"]
        except (OSError, ValueError, KeyError, TypeError):
            return None
        graense = IKKE_FUNDET_DAGE if data.get("status") == "ikke-fundet" else CACHE_DAGE
        if alder > graense * DAGE or alder < -60:
            return None
        return data

    def gem(self, noegle, data):
        try:
            os.makedirs(self.mappe, exist_ok=True)
            sti = self._sti(noegle)
            tmp = sti + ".tmp%d" % os.getpid()
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"gemt": self.nu(), "data": data}, f, ensure_ascii=False)
            os.replace(tmp, sti)
        except OSError:
            pass


# ---------------------------------------------------------------- testdata
def lav_svg(titel, aar=None) -> bytes:
    linjer = textwrap.wrap(titel or "?", 14)[:6] or ["?"]
    start = 300 - (len(linjer) - 1) * 22
    tekster = "".join(
        '<text x="200" y="%d" text-anchor="middle" font-family="serif" font-size="38" '
        'fill="#f5d47a">%s</text>' % (start + i * 46, html.escape(l)) for i, l in enumerate(linjer))
    if aar:
        tekster += ('<text x="200" y="540" text-anchor="middle" font-family="serif" '
                    'font-size="28" fill="#c9a24a">%s</text>' % html.escape(str(aar)))
    svg = ('<?xml version="1.0" encoding="UTF-8"?>'
           '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 600" width="400" height="600">'
           '<rect width="400" height="600" fill="#2a0a12"/>'
           '<rect x="14" y="14" width="372" height="572" fill="none" stroke="#d4a937" stroke-width="6"/>'
           + tekster + '</svg>')
    return svg.encode("utf-8")


class TestdataKilde:
    navn = "testdata"
    bruger_cache = False
    forsinkelse = 0.02

    def __init__(self, sti):
        with open(sti, encoding="utf-8") as f:
            self.film = json.load(f).get("film", [])
        self.pr_id = {f["imdbId"]: f for f in self.film if f.get("imdbId")}

    def _find(self, post):
        if post.get("imdbId") in self.pr_id:
            return self.pr_id[post["imdbId"]]
        titel = (post.get("titel") or "").lower()
        if not titel:
            return None
        for f in self.film:
            navne = {(f.get("titel") or "").lower(), (f.get("originalTitel") or "").lower()}
            if titel in navne and (not post.get("aar") or post["aar"] == f.get("aar")):
                return f
        return None

    def slaa_op(self, post):
        time.sleep(self.forsinkelse)
        f = self._find(post)
        if not f:
            return {"status": "ikke-fundet"}
        return {"status": "klar", "imdbId": f.get("imdbId"), "titel": f.get("titel"),
                "originalTitel": f.get("originalTitel"), "aar": f.get("aar"),
                "spilletid": f.get("spilletid"), "genrer": list(f.get("genrer") or []),
                "handling": f.get("handling"), "karakter": f.get("karakter"),
                "karakterKilde": "test", "poster": "svg"}

    def plakat(self, poster, film):
        return lav_svg(film.get("titel"), film.get("aar")), "image/svg+xml"


# ---------------------------------------------------------------- TMDB
def standard_hent(url, headers, timeout):
    """(status, headere, krop). HTTP-fejl giver status; netværksfejl giver NetFejl uden URL."""
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as svar:
            return svar.status, dict(svar.headers), svar.read(20 * 1024 * 1024)
    except urllib.error.HTTPError as e:
        try:
            krop = e.read(1024 * 1024)
        except Exception:
            krop = b""
        return e.code, dict(e.headers or {}), krop
    except Exception as e:  # URL'en (og dermed nøglen) må ikke med i fejlen
        raise NetFejl("Netværksfejl mod TMDB (%s)." % type(e).__name__) from None


class TmdbKilde:
    navn = "tmdb"
    bruger_cache = True
    BASE = "https://api.themoviedb.org/3"
    STANDARD_BILLEDBASE = "https://image.tmdb.org/t/p/"

    def __init__(self, noegle, hent=None, sov=time.sleep):
        self._noegle = (noegle or "").strip()
        # UBEKRÆFTET: nøglernes format. Punktum eller over 60 tegn tolkes som v4-token.
        self._bearer = "." in self._noegle or len(self._noegle) > 60
        self._hent = hent or standard_hent
        self._sov = sov
        self.billedbase = self.STANDARD_BILLEDBASE
        self.stoerrelse = "w500"
        self._konfigureret = False

    # -- lavt niveau
    def rens(self, tekst):
        t = str(tekst)
        return t.replace(self._noegle, "***") if self._noegle else t

    def _kald(self, sti, params=None):
        """JSON som dict, eller None ved 404."""
        q = dict(params or {})
        headers = {"Accept": "application/json", "User-Agent": BRUGERAGENT}
        if self._bearer:
            headers["Authorization"] = "Bearer " + self._noegle
        else:
            q["api_key"] = self._noegle
        url = self.BASE + sti + "?" + urllib.parse.urlencode(q)
        for forsoeg in range(4):  # første kald og højst 3 gentagelser ved 429
            try:
                status, hdr, krop = self._hent(url, headers, 10)
            except NetFejl:
                raise
            except Exception as e:
                raise NetFejl("Netværksfejl mod TMDB (%s)." % type(e).__name__) from None
            if status == 429:
                if forsoeg == 3:
                    raise TmdbFejl("TMDB bad om at vente (for mange kald).")
                lav = {str(k).lower(): v for k, v in (hdr or {}).items()}
                try:
                    vent = min(float(lav["retry-after"]), 30.0)
                except (KeyError, TypeError, ValueError):
                    vent = 2.0
                self._sov(max(vent, 0.0))
                continue
            if status == 401:
                raise NoegleUgyldig("TMDB afviste nøglen.")
            if status == 404:
                return None
            if status != 200:
                raise TmdbFejl("TMDB svarede med status %s." % status)
            try:
                data = json.loads(krop.decode("utf-8"))
            except ValueError:
                raise TmdbFejl("TMDB gav et svar, der ikke kunne læses.") from None
            if not isinstance(data, dict):
                raise TmdbFejl("TMDB gav et uventet svar.")
            return data
        raise TmdbFejl("TMDB svarede ikke.")

    # -- opsætning
    def tjek_noegle(self):
        """Afprøver nøglen. Rejser NoegleUgyldig, NetFejl eller TmdbFejl."""
        data = self._kald("/configuration")
        self._laes_konfiguration(data or {})
        self._konfigureret = True

    def _laes_konfiguration(self, data):
        billeder = data.get("images") or {}
        base = billeder.get("secure_base_url")
        if isinstance(base, str) and base.startswith("https://"):
            self.billedbase = base
        stoerrelser = [s for s in (billeder.get("poster_sizes") or []) if isinstance(s, str)]
        if "w500" in stoerrelser:
            self.stoerrelse = "w500"
        else:
            w = sorted((int(s[1:]) for s in stoerrelser if s[:1] == "w" and s[1:].isdigit()
                        and int(s[1:]) <= 780))
            if w:
                self.stoerrelse = "w%d" % w[-1]
            elif stoerrelser:
                self.stoerrelse = "original"

    def _sikr_konfiguration(self):
        if self._konfigureret:
            return
        try:
            self.tjek_noegle()
        except NoegleUgyldig:
            raise
        except TmdbFejl:
            self._konfigureret = True  # standardværdier bruges

    # -- opslag
    def slaa_op(self, post):
        """Kildens resultat: {"status": "klar"|"ikke-fundet", ...}. Fejl rejses som exceptions."""
        art, tmdb_id = None, None
        if post.get("imdbId"):
            fund = self._kald("/find/" + urllib.parse.quote(post["imdbId"]),
                              {"external_source": "imdb_id", "language": "da-DK"}) or {}
            film = fund.get("movie_results") or []
            serier = fund.get("tv_results") or []
            if film:
                art, tmdb_id = "movie", film[0].get("id")
            elif serier:
                art, tmdb_id = "tv", serier[0].get("id")
        if tmdb_id is None and post.get("titel"):
            tmdb_id = self._soeg(post["titel"], post.get("aar"))
            art = "movie"
        if tmdb_id is None:
            return {"status": "ikke-fundet"}
        d = self._detaljer(art, tmdb_id)
        if d is None:
            return {"status": "ikke-fundet"}
        return self._resultat(art, d, post)

    def _soeg(self, titel, aar):
        params = {"query": titel, "language": "da-DK", "include_adult": "false"}
        forsoeg = [dict(params, year=aar)] if aar else []
        forsoeg.append(params)
        for p in forsoeg:
            fund = self._kald("/search/movie", p) or {}
            res = fund.get("results") or []
            if res and res[0].get("id") is not None:
                return res[0]["id"]
        return None

    def _detaljer(self, art, tmdb_id):
        sti = "/%s/%s" % (art, tmdb_id)
        d = self._kald(sti, {"language": "da-DK"})
        if d is None:
            return None
        if not (d.get("overview") or "").strip():
            e = self._kald(sti, {"language": "en-US"})  # UBEKRÆFTET: TMDB's eget fald tilbage
            if e and (e.get("overview") or "").strip():
                d["overview"] = e["overview"]
        return d

    def _resultat(self, art, d, post):
        if art == "tv":
            # UBEKRÆFTET: felterne for serier; derfor .get overalt.
            titel, original = d.get("name"), d.get("original_name")
            dato = d.get("first_air_date")
            tider = d.get("episode_run_time") or []
            spilletid = tider[0] if tider and isinstance(tider[0], (int, float)) else None
        else:
            titel, original = d.get("title"), d.get("original_title")
            dato = d.get("release_date")
            spilletid = d.get("runtime")
        aar = int(dato[:4]) if isinstance(dato, str) and dato[:4].isdigit() else None
        va, vc = d.get("vote_average"), d.get("vote_count")
        karakter = None
        if isinstance(va, (int, float)) and vc != 0:
            karakter = round(float(va), 1)
        return {
            "status": "klar",
            "imdbId": d.get("imdb_id") or None,
            "titel": (titel or original or "").strip() or None,
            "originalTitel": (original or "").strip() or None,
            "aar": aar,
            "spilletid": int(spilletid) if spilletid else None,
            "genrer": g.fra_tmdb(d.get("genres")),
            "handling": (d.get("overview") or "").strip() or None,
            "karakter": karakter,
            "karakterKilde": "tmdb",
            "poster": d.get("poster_path") or None,
        }

    # -- plakat
    def plakat(self, poster, film=None):
        if not re.match(r"^/[A-Za-z0-9_.-]+$", poster or ""):
            raise TmdbFejl("Ugyldig plakatsti fra TMDB.")
        self._sikr_konfiguration()
        url = self.billedbase + self.stoerrelse + poster
        try:
            status, hdr, krop = self._hent(url, {"User-Agent": BRUGERAGENT}, 10)
        except NetFejl:
            raise
        except Exception as e:
            raise NetFejl("Netværksfejl ved hentning af plakat (%s)." % type(e).__name__) from None
        if status != 200 or not krop:
            raise TmdbFejl("Plakaten kunne ikke hentes (status %s)." % status)
        if krop[:8] == b"\x89PNG\r\n\x1a\n":
            return krop, "image/png"
        return krop, "image/jpeg"
