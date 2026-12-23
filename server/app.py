"""HTTP-server, tilstand og opslag for Filmhjulet."""
from __future__ import annotations

import json
import mimetypes
import os
import re
import socket
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import lister, metadata
from .metadata import NoegleUgyldig, TmdbFejl

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MAKS_LISTE = 5 * 1024 * 1024
MAKS_FILM = 5000
ID_MOENSTER = re.compile(r"^(tt\d{7,10}|x[0-9a-f]{10})$")
IMDB_TEKST = ("IMDb tillader ikke automatisk hentning af lister. Åbn listen på IMDb, "
              "vælg Export, og upload CSV-filen her.")
CACHE_SEKUNDER = 180 * 86400

mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("text/javascript", ".mjs")
mimetypes.add_type("text/css", ".css")
mimetypes.add_type("image/svg+xml", ".svg")


def log(tekst):
    sys.stderr.write("Filmhjulet: %s\n" % tekst)
    sys.stderr.flush()


class ApiFejl(Exception):
    def __init__(self, status, tekst):
        super().__init__(tekst)
        self.status = status
        self.tekst = tekst


def skriv_atomisk(sti, tekst, privat=False):
    os.makedirs(os.path.dirname(sti), exist_ok=True)
    tmp = "%s.tmp%d.%d" % (sti, os.getpid(), threading.get_ident())
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600 if privat else 0o644)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(tekst)
        os.replace(tmp, sti)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


class Tilstand:
    def __init__(self, data_mappe, testdata=False, kilde=None, web_mappe=None):
        self.lock = threading.RLock()
        self.data = os.path.abspath(data_mappe)
        self.testdata = testdata
        self.web = web_mappe or os.path.join(ROOT, "web")
        self.version = 0
        self.liste = None
        self.entries = []
        self.generation = 0
        self.aktiv = False
        self._sidst_gemt = 0.0
        self.cache = metadata.MetaCache(os.path.join(self.data, "cache", "meta"))
        self.plakat_mappe = os.path.join(self.data, "cache", "plakater")
        self._kilde_given = kilde
        os.makedirs(self.data, exist_ok=True)
        self.kilde = self._vaelg_kilde()
        self._indlaes()

    # ---- kilde og nøgle
    def _nogle_fil(self):
        return os.path.join(self.data, "indstillinger.json")

    def _gemt_noegle(self):
        try:
            with open(self._nogle_fil(), encoding="utf-8") as f:
                return (json.load(f).get("tmdb") or "").strip()
        except (OSError, ValueError, AttributeError):
            return ""

    def _vaelg_kilde(self):
        if self._kilde_given is not None:
            return self._kilde_given
        if self.testdata:
            return metadata.TestdataKilde(os.path.join(ROOT, "testdata", "film.json"))
        noegle = (os.environ.get("TMDB_API_KEY") or "").strip() or self._gemt_noegle()
        return metadata.TmdbKilde(noegle) if noegle else None

    @property
    def kilde_navn(self):
        return self.kilde.navn if self.kilde else "ingen"

    def _rens(self, tekst):
        k = self.kilde
        return k.rens(tekst) if hasattr(k, "rens") else str(tekst)

    # ---- lagring
    def _liste_sti(self):
        return os.path.join(self.data, "liste.json")

    def _gem(self):
        with self.lock:
            self._sidst_gemt = time.time()
            if self.liste is None:
                try:
                    os.unlink(self._liste_sti())
                except OSError:
                    pass
                return
            tekst = json.dumps({"liste": self.liste, "entries": self.entries}, ensure_ascii=False)
        try:
            skriv_atomisk(self._liste_sti(), tekst)
        except OSError as e:
            log("Kunne ikke gemme listen (%s)." % type(e).__name__)

    def _gem_hvis_tid(self):
        if time.time() - self._sidst_gemt > 2.0:
            self._gem()

    def _indlaes(self):
        try:
            with open(self._liste_sti(), encoding="utf-8") as f:
                d = json.load(f)
            liste, entries = d["liste"], d["entries"]
            assert isinstance(entries, list) and all("post" in e and "film" in e for e in entries)
        except (OSError, ValueError, KeyError, AssertionError, TypeError):
            return
        with self.lock:
            self.liste, self.entries, self.version = liste, entries, 1
            ny = []
            for i, e in enumerate(self.entries):
                if e["film"].get("status") == "afventer" or (
                        self.kilde and e["film"].get("status") == "kun-fil"):
                    if self.kilde:
                        e["film"]["status"] = "afventer"
                        ny.append(i)
                    else:
                        e["film"]["status"] = "kun-fil"
            if ny:
                self._start(ny)

    # ---- tilstand
    def fremdrift(self):
        with self.lock:
            klar = sum(1 for e in self.entries if e["film"]["status"] != "afventer")
            return {"klar": klar, "total": len(self.entries), "aktiv": self.aktiv}

    def tilstand_json(self):
        with self.lock:
            return {"ok": True, "kilde": self.kilde_navn, "liste": self.liste,
                    "fremdrift": self.fremdrift()}

    def film_json(self, version=None):
        with self.lock:
            if version is not None and version == self.version:
                return {"ok": True, "version": self.version, "uaendret": True,
                        "fremdrift": self.fremdrift()}
            return {"ok": True, "version": self.version,
                    "film": [dict(e["film"]) for e in self.entries], "fremdrift": self.fremdrift()}

    # ---- lister
    def saet_liste(self, navn, resultat):
        with self.lock:
            status = "afventer" if self.kilde else "kun-fil"
            self.entries = [{"post": p, "film": metadata.flet(p, None, status), "poster": None}
                            for p in resultat.poster]
            self.liste = {"navn": navn, "format": resultat.format, "antal": len(self.entries)}
            self.version += 1
            self._start(list(range(len(self.entries))) if self.kilde else [])
            self._gem()
            return dict(self.liste)

    def slet_liste(self):
        with self.lock:
            self.generation += 1
            self.aktiv = False
            self.liste, self.entries = None, []
            self.version += 1
            self._gem()

    # ---- opslag
    def _start(self, indekser):
        """Kaldes med låsen. Afbryder igangværende opslag og starter nye."""
        self.generation += 1
        gen = self.generation
        self.aktiv = bool(indekser)
        if indekser:
            threading.Thread(target=self._koer, args=(gen, indekser, self.kilde),
                             daemon=True, name="opslag").start()

    def _koer(self, gen, indekser, kilde):
        stop = {"afvist": False}
        arbejdere = 4 if kilde.navn == "tmdb" else 1
        with ThreadPoolExecutor(max_workers=arbejdere) as pool:
            for f in [pool.submit(self._opslag_et, gen, i, kilde, stop) for i in indekser]:
                f.result()
        with self.lock:
            if gen == self.generation:
                self.aktiv = False
                self.version += 1
                self._gem()

    def _opslag_et(self, gen, i, kilde, stop):
        with self.lock:
            if gen != self.generation:
                return
            post = self.entries[i]["post"]
        res = {"status": "fejl"}
        try:
            if not stop["afvist"]:
                res = self._slaa_op(kilde, post)
        except NoegleUgyldig:
            stop["afvist"] = True
            log("TMDB afviste nøglen. Resten af opslagene stoppes.")
        except Exception as e:
            tekst = kilde.rens(e) if hasattr(kilde, "rens") else type(e).__name__
            log("Opslag fejlede for %s: %s" % (post.get("titel") or post.get("id"), tekst))
        with self.lock:
            if gen != self.generation:
                return
            status = res.get("status", "fejl")
            self.entries[i]["film"] = metadata.flet(post, res, status)
            self.entries[i]["poster"] = res.get("poster") if status == "klar" else None
            self.version += 1
            self._gem_hvis_tid()

    def _slaa_op(self, kilde, post):
        if not kilde.bruger_cache:
            return kilde.slaa_op(post)
        noegle = metadata.cache_noegle(post)
        res = self.cache.hent(noegle)
        if res is None:
            res = kilde.slaa_op(post)
            if res.get("status") in ("klar", "ikke-fundet"):
                self.cache.gem(noegle, res)
        return res

    # ---- nøgle
    def saet_noegle(self, noegle):
        if self.testdata or self._kilde_given is not None:
            raise ApiFejl(400, "TMDB-nøglen kan ikke bruges i testdata-tilstand.")
        noegle = (noegle or "").strip()
        if noegle:
            k = metadata.TmdbKilde(noegle)
            try:
                k.tjek_noegle()
            except NoegleUgyldig:
                raise ApiFejl(400, "TMDB afviste nøglen. Tjek, at den er kopieret rigtigt.")
            except TmdbFejl:
                raise ApiFejl(502, "Kunne ikke nå TMDB for at afprøve nøglen. Prøv igen om lidt.")
        try:
            skriv_atomisk(self._nogle_fil(), json.dumps({"tmdb": noegle}), privat=True)
        except OSError:
            raise ApiFejl(502, "Nøglen kunne ikke gemmes i datamappen.")
        with self.lock:
            self.kilde = self._vaelg_kilde()
            raa = []
            for i, e in enumerate(self.entries):
                if e["film"]["status"] == "klar":
                    continue
                e["film"] = metadata.flet(e["post"], None, "afventer" if self.kilde else "kun-fil")
                e["poster"] = None
                raa.append(i)
            self.version += 1
            self._start(raa if self.kilde else [])
            self._gem()
            return self.kilde_navn

    # ---- plakat
    def plakat(self, film_id):
        """(bytes, content-type) eller None."""
        with self.lock:
            e = next((x for x in self.entries if x["film"]["id"] == film_id), None)
            if not e or not e.get("poster") or e["film"]["status"] != "klar":
                return None
            poster, film, kilde = e["poster"], dict(e["film"]), self.kilde
        if kilde is not None and not kilde.bruger_cache:
            return kilde.plakat(poster, film)
        for endelse, ctype in (("jpg", "image/jpeg"), ("png", "image/png")):
            sti = os.path.join(self.plakat_mappe, "%s.%s" % (film_id, endelse))
            try:
                if time.time() - os.path.getmtime(sti) < CACHE_SEKUNDER:
                    with open(sti, "rb") as f:
                        return f.read(), ctype
            except OSError:
                pass
        if kilde is None:
            return None
        try:
            krop, ctype = kilde.plakat(poster, film)
        except NoegleUgyldig:
            raise ApiFejl(502, "TMDB afviste nøglen, så plakaten kunne ikke hentes.")
        except TmdbFejl:
            raise ApiFejl(502, "Plakaten kunne ikke hentes fra TMDB lige nu.")
        try:
            os.makedirs(self.plakat_mappe, exist_ok=True)
            sti = os.path.join(self.plakat_mappe, "%s.%s" % (film_id, "png" if ctype == "image/png" else "jpg"))
            tmp = sti + ".tmp%d.%d" % (os.getpid(), threading.get_ident())
            with open(tmp, "wb") as f:
                f.write(krop)
            os.replace(tmp, sti)
        except OSError:
            pass
        return krop, ctype

    def luk(self):
        with self.lock:
            self.generation += 1
            self.aktiv = False
        self._gem()


# ---------------------------------------------------------------- HTTP
def _er_imdb(host):
    host = (host or "").lower().rstrip(".")
    return host == "imdb.com" or host.endswith(".imdb.com")


def _er_loopback(host):
    return (host or "").lower() in ("127.0.0.1", "localhost", "::1")


class _Omdirigering(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        d = urllib.parse.urlsplit(newurl)
        if d.scheme not in ("http", "https"):
            raise ApiFejl(400, "Linket sender videre til en adresse, der ikke er tilladt.")
        if _er_imdb(d.hostname):
            raise ApiFejl(400, IMDB_TEKST)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def hent_link(url):
    """(bytes, navn). Rejser ApiFejl."""
    if not isinstance(url, str) or not url.strip():
        raise ApiFejl(400, "Skriv et link, der starter med http:// eller https://.")
    url = url.strip()
    d = urllib.parse.urlsplit(url)
    if d.scheme.lower() not in ("http", "https") or not d.hostname:
        raise ApiFejl(400, "Kun links, der starter med http:// eller https://, kan bruges.")
    if _er_imdb(d.hostname):
        raise ApiFejl(400, IMDB_TEKST)
    navn = d.path.rstrip("/").rsplit("/", 1)[-1] or d.hostname
    m = re.match(r"^/spreadsheets/d/([A-Za-z0-9_-]+)", d.path)
    if d.hostname.lower() == "docs.google.com" and m:
        url = "https://docs.google.com/spreadsheets/d/%s/export?format=csv" % m.group(1)
        gid = re.search(r"gid=(\d+)", d.fragment + "&" + d.query)
        if gid:
            url += "&gid=" + gid.group(1)
        navn = "Google Sheets"
    handlers = [_Omdirigering()]
    if _er_loopback(d.hostname):
        handlers.append(urllib.request.ProxyHandler({}))
    opener = urllib.request.build_opener(*handlers)
    req = urllib.request.Request(url, headers={"User-Agent": "Filmhjulet/1.0"})
    try:
        with opener.open(req, timeout=15) as svar:
            krop = svar.read(MAKS_LISTE + 1)
    except ApiFejl:
        raise
    except urllib.error.HTTPError as e:
        raise ApiFejl(502, "Linket svarede med fejlen %s." % e.code)
    except (socket.timeout, TimeoutError):
        raise ApiFejl(502, "Linket svarede ikke inden for 15 sekunder.")
    except (urllib.error.URLError, OSError, ValueError):
        raise ApiFejl(502, "Linket kunne ikke hentes. Tjek adressen og din forbindelse.")
    if len(krop) > MAKS_LISTE:
        raise ApiFejl(413, "Listen er for stor. Højst 5 MB er tilladt.")
    return krop, urllib.parse.unquote(navn)[:200]


def lav_handler(tilstand):
    web = os.path.realpath(tilstand.web)

    class Handler(BaseHTTPRequestHandler):
        server_version = "Filmhjulet"
        sys_version = ""

        def log_message(self, fmt, *args):  # tavs; vi logger selv
            pass

        # -- svar
        def _send(self, status, krop, ctype, ekstra=None):
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(krop)))
            for k, v in (ekstra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(krop)
            if status >= 400 or self.command in ("POST", "DELETE"):
                log("%s %s -> %d" % (self.command, urllib.parse.urlsplit(self.path).path[:80], status))

        def _json(self, status, data):
            self._send(status, json.dumps(data, ensure_ascii=False).encode("utf-8"),
                       "application/json; charset=utf-8", {"Cache-Control": "no-store"})

        def _fejl(self, status, tekst):
            self._json(status, {"ok": False, "fejl": tekst})

        # -- krop
        def _laes_krop(self, maks, tekst):
            try:
                n = int(self.headers.get("Content-Length", ""))
                if n < 0:
                    raise ValueError
            except ValueError:
                raise ApiFejl(400, "Anmodningen mangler indhold.")
            if n > maks:
                rest = n
                while rest > 0 and n <= 256 * 1024 * 1024:  # tøm kroppen, så klienten kan læse svaret
                    stykke = self.rfile.read(min(rest, 1 << 20))
                    if not stykke:
                        break
                    rest -= len(stykke)
                raise ApiFejl(413, tekst)
            krop = self.rfile.read(n)
            if len(krop) != n:
                raise ApiFejl(400, "Anmodningen blev afbrudt, før alt indholdet kom frem.")
            return krop

        def _json_krop(self):
            krop = self._laes_krop(1024 * 1024, "Anmodningen er for stor.")
            try:
                d = json.loads(krop.decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                raise ApiFejl(400, "Anmodningen kunne ikke læses som JSON.")
            if not isinstance(d, dict):
                raise ApiFejl(400, "Anmodningen skal være et JSON-objekt.")
            return d

        def _tag_liste(self, krop, navn):
            try:
                res = lister.fortolk(krop, navn)
            except lister.ListeFejl as e:
                raise ApiFejl(400, str(e))
            if not res.poster:
                raise ApiFejl(400, "Listen indeholder ingen film, jeg kan bruge.")
            if len(res.poster) > MAKS_FILM:
                raise ApiFejl(413, "Listen har for mange film. Højst 5.000 er tilladt.")
            liste = tilstand.saet_liste(navn, res)
            log("Ny liste: %s (%s, %d film)." % (navn[:60], res.format, liste["antal"]))
            return {"ok": True, "liste": liste, "sprungetOver": res.sprunget, "dubletter": res.dubletter}

        # -- metoder
        def _tjek_oprindelse(self):
            """Afvis kald fra andre websider og fra fremmede værtsnavne.

            Serveren er kun til brugerens egen browser. Uden dette tjek kunne en
            vilkårlig webside i samme browser sende POST-kald hertil (udskifte
            listen eller nøglen, eller få serveren til at hente en adresse).
            """
            port = self.server.server_address[1]
            navne = ("127.0.0.1", "localhost", "[::1]")
            tilladte = {"%s:%d" % (n, port) for n in navne}
            if port == 80:
                tilladte.update(navne)
            vaert = (self.headers.get("Host") or "").strip().lower()
            if vaert not in tilladte:
                raise ApiFejl(403, "Filmhjulet svarer kun på sin egen lokale adresse.")
            if self.command in ("POST", "DELETE"):
                oprindelse = self.headers.get("Origin")
                if oprindelse is not None and oprindelse.strip().lower() not in {"http://" + t for t in tilladte}:
                    raise ApiFejl(403, "Kaldet kommer fra en anden side og er afvist.")
                if (self.headers.get("Sec-Fetch-Site") or "same-origin").strip().lower() not in ("same-origin", "none"):
                    raise ApiFejl(403, "Kaldet kommer fra en anden side og er afvist.")

        def _koer(self, fn):
            try:
                self._tjek_oprindelse()
                fn()
            except ApiFejl as e:
                self._fejl(e.status, e.tekst)
            except (BrokenPipeError, ConnectionResetError):
                pass
            except Exception as e:
                log("Intern fejl: %s" % tilstand._rens(type(e).__name__))
                try:
                    self._fejl(500, "Der skete en uventet fejl i serveren.")
                except OSError:
                    pass

        def do_GET(self):
            self._koer(self._get)

        do_HEAD = do_GET

        def do_POST(self):
            self._koer(self._post)

        def do_DELETE(self):
            self._koer(self._delete)

        def _get(self):
            d = urllib.parse.urlsplit(self.path)
            sti = d.path
            if sti == "/api/tilstand":
                return self._json(200, tilstand.tilstand_json())
            if sti == "/api/film":
                v = urllib.parse.parse_qs(d.query).get("version", [None])[0]
                try:
                    v = int(v) if v is not None else None
                except ValueError:
                    v = None
                return self._json(200, tilstand.film_json(v))
            if sti.startswith("/api/plakat/"):
                fid = urllib.parse.unquote(sti[len("/api/plakat/"):])
                if not ID_MOENSTER.match(fid):
                    raise ApiFejl(404, "Plakaten findes ikke.")
                res = tilstand.plakat(fid)
                if res is None:
                    raise ApiFejl(404, "Plakaten findes ikke.")
                return self._send(200, res[0], res[1], {"Cache-Control": "max-age=86400"})
            if sti.startswith("/api/"):
                raise ApiFejl(404, "Ukendt adresse.")
            return self._statisk(sti)

        def _statisk(self, sti):
            try:
                rel = urllib.parse.unquote(sti, errors="strict")
            except UnicodeDecodeError:
                raise ApiFejl(400, "Ugyldig adresse.")
            if "\0" in rel or "\\" in rel:
                raise ApiFejl(400, "Ugyldig adresse.")
            dele = [x for x in rel.split("/") if x]
            if any(x in (".", "..") for x in dele):
                raise ApiFejl(404, "Siden findes ikke.")
            fuld = os.path.realpath(os.path.join(web, *dele)) if dele else os.path.join(web, "index.html")
            if fuld != web and not fuld.startswith(web + os.sep):
                raise ApiFejl(404, "Siden findes ikke.")
            if not os.path.isfile(fuld):
                raise ApiFejl(404, "Siden findes ikke.")
            try:
                with open(fuld, "rb") as f:
                    krop = f.read()
            except OSError:
                raise ApiFejl(404, "Siden findes ikke.")
            ctype = mimetypes.guess_type(fuld)[0] or "application/octet-stream"
            if ctype.startswith("text/") or ctype in ("application/json", "application/javascript"):
                ctype += "; charset=utf-8"
            self._send(200, krop, ctype, {"Cache-Control": "no-store"})

        def _post(self):
            sti = urllib.parse.urlsplit(self.path).path
            if sti == "/api/liste/fil":
                navn = urllib.parse.unquote(self.headers.get("X-Filnavn") or "liste")
                navn = "".join(c for c in os.path.basename(navn.replace("\\", "/")) if c.isprintable())[:200] or "liste"
                krop = self._laes_krop(MAKS_LISTE, "Filen er for stor. Højst 5 MB er tilladt.")
                return self._json(200, self._tag_liste(krop, navn))
            if sti == "/api/liste/link":
                url = self._json_krop().get("url")
                krop, navn = hent_link(url)
                return self._json(200, self._tag_liste(krop, navn))
            if sti == "/api/noegle":
                noegle = self._json_krop().get("tmdb")
                if not isinstance(noegle, str):
                    raise ApiFejl(400, "Skriv nøglen som tekst.")
                return self._json(200, {"ok": True, "kilde": tilstand.saet_noegle(noegle)})
            raise ApiFejl(404, "Ukendt adresse.")

        def _delete(self):
            if urllib.parse.urlsplit(self.path).path == "/api/liste":
                tilstand.slet_liste()
                return self._json(200, {"ok": True})
            raise ApiFejl(404, "Ukendt adresse.")

    return Handler


class Server(ThreadingHTTPServer):
    daemon_threads = True


def lav_server(port, testdata=False, data_mappe=None, kilde=None):
    data_mappe = data_mappe or os.path.join(ROOT, "data")
    tilstand = Tilstand(data_mappe, testdata=testdata, kilde=kilde)
    httpd = Server(("127.0.0.1", port), lav_handler(tilstand))
    httpd.tilstand = tilstand
    return httpd


def koer(port, testdata, data_mappe):
    try:
        httpd = lav_server(port, testdata, data_mappe)
    except OSError as e:
        if port:
            print("Porten %d er optaget eller kan ikke bruges. Luk det andet program, "
                  "eller vælg en anden port med --port." % port, file=sys.stderr)
        else:
            print("Serveren kunne ikke starte: %s" % e.strerror, file=sys.stderr)
        return 1
    adresse = "http://127.0.0.1:%d" % httpd.server_address[1]
    print("Filmhjulet kører på " + adresse, flush=True)
    if testdata:
        log("Testdata-tilstand: ingen kald til TMDB.")
    elif httpd.tilstand.kilde is None:
        log("Ingen TMDB-nøgle. Listen vises kun med data fra filen.")
    try:
        httpd.serve_forever(poll_interval=0.2)
    except KeyboardInterrupt:
        log("Lukker ned.")
    finally:
        httpd.tilstand.luk()
        httpd.server_close()
    return 0
