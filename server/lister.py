"""Fortolkning af filmlister (IMDb-eksport, CSV, JSON og ren tekst)."""
from __future__ import annotations

import collections
import csv
import hashlib
import io
import json
import re

from . import genrer as g

ID_RE = re.compile(r"(?<![A-Za-z])tt\d{7,10}(?!\d)")
ID_FULD = re.compile(r"^(tt\d{7,10}|x[0-9a-f]{10})$")
AAR_RE = re.compile(r"^(.*?)\s*[\(\[](\d{4})[\)\]]\s*$")

Resultat = collections.namedtuple("Resultat", "format poster sprunget dubletter")


class ListeFejl(Exception):
    """Listen kan ikke læses. Teksten er dansk og kan vises direkte."""


def lav_id(titel: str, aar) -> str:
    noegle = (titel or "").lower() + "|" + (str(aar) if aar else "")
    return "x" + hashlib.sha1(noegle.encode("utf-8")).hexdigest()[:10]


def afkod(indhold: bytes) -> str:
    try:
        return indhold.decode("utf-8-sig")
    except UnicodeDecodeError:
        return indhold.decode("cp1252", errors="replace")


def _aar(vaerdi):
    m = re.search(r"\d{4}", str(vaerdi)) if vaerdi not in (None, "") else None
    return int(m.group(0)) if m else None


def _tal(vaerdi):
    if vaerdi in (None, ""):
        return None
    try:
        return float(str(vaerdi).strip().replace(",", "."))
    except ValueError:
        return None


def _minutter(vaerdi):
    t = _tal(vaerdi)
    return int(round(t)) if t is not None and t > 0 else None


def _genre_liste(vaerdi):
    if isinstance(vaerdi, list):
        dele = [str(x) for x in vaerdi]
    elif vaerdi in (None, ""):
        dele = []
    else:
        dele = re.split(r"[,|]", str(vaerdi))
    return g.oversaet_navne(dele)


def _tom_post():
    return {"imdbId": None, "titel": None, "originalTitel": None, "aar": None,
            "genrer": [], "spilletid": None, "karakter": None}


def _tekst(v):
    if v is None:
        return None
    t = str(v).strip()
    return t or None


# ---- JSON ----
def _json(tekst):
    try:
        data = json.loads(tekst)
    except ValueError:
        raise ListeFejl("Filen ligner JSON, men kan ikke læses som JSON.")
    if not isinstance(data, list):
        raise ListeFejl("JSON-listen skal være en liste.")
    ud = []
    for el in data:
        p = _tom_post()
        if isinstance(el, str):
            _fra_tekstlinje(p, el)
        elif isinstance(el, dict):
            low = {str(k).lower(): v for k, v in el.items()}

            def f(*navne):
                for n in navne:
                    if low.get(n.lower()) not in (None, ""):
                        return low[n.lower()]
                return None
            ident = _tekst(f("imdbId", "const"))
            if ident:
                m = ID_RE.search(ident)
                p["imdbId"] = m.group(0) if m else None
            p["titel"] = _tekst(f("titel", "title"))
            p["originalTitel"] = _tekst(f("originalTitel", "original title"))
            p["aar"] = _aar(f("aar", "year", "år"))
            p["genrer"] = _genre_liste(f("genrer", "genres"))
            p["spilletid"] = _minutter(f("spilletid", "runtime"))
        ud.append(p)
    return "json", ud


# ---- ren tekst ----
def _fra_tekstlinje(p, linje):
    linje = linje.strip()
    m = ID_RE.search(linje)
    if m:
        p["imdbId"] = m.group(0)
        return
    m = AAR_RE.match(linje)
    if m:
        p["titel"] = m.group(1).strip() or None
        p["aar"] = int(m.group(2))
    else:
        p["titel"] = linje or None


def _tekst_liste(tekst):
    ud = []
    for linje in tekst.splitlines():
        s = linje.strip()
        if not s or s.startswith("#"):
            continue
        p = _tom_post()
        _fra_tekstlinje(p, s)
        ud.append(p)
    return "tekst", ud


# ---- CSV ----
KOL_ID = ["const", "tconst", "imdb id", "imdbid", "imdb_id"]
KOL_TITEL = ["title", "titel", "name", "navn", "primarytitle"]
KOL_ORIG = ["original title", "originaltitle"]
KOL_AAR = ["year", "år", "aar", "startyear"]
KOL_GENRER = ["genres", "genrer", "genre"]
KOL_RATING = ["imdb rating"]
KOL_TID = ["runtime (mins)", "runtime", "runtimeminutes"]


def _find(overskrifter, navne):
    for n in navne:
        if n in overskrifter:
            return overskrifter.index(n)
    return None


def _csv(tekst):
    foerste = tekst.splitlines()[0] if tekst.strip() else ""
    antal = {d: foerste.count(d) for d in (",", ";", "\t")}
    skilletegn = max(antal, key=lambda d: antal[d])
    if antal[skilletegn] == 0:
        skilletegn = ","
    raekker = list(csv.reader(io.StringIO(tekst, newline=""), delimiter=skilletegn))
    oversk = [c.strip().lower() for c in raekker[0]]
    i_id = _find(oversk, KOL_ID)
    i_titel = _find(oversk, KOL_TITEL)
    if i_id is None and i_titel is None:
        return None
    i_orig = _find(oversk, KOL_ORIG)
    i_aar = _find(oversk, KOL_AAR)
    i_gen = _find(oversk, KOL_GENRER)
    i_rat = _find(oversk, KOL_RATING)
    i_tid = _find(oversk, KOL_TID)
    i_type = _find(oversk, ["title type"])
    format_ = "imdb-csv" if i_id is not None and (i_rat is not None or i_type is not None) else "csv"

    def celle(r, i):
        return r[i].strip() if i is not None and i < len(r) else ""
    ud = []
    for r in raekker[1:]:
        if not any(c.strip() for c in r):
            continue
        p = _tom_post()
        m = ID_RE.search(celle(r, i_id)) if i_id is not None else None
        if not m:
            m = ID_RE.search(" ".join(r))
        p["imdbId"] = m.group(0) if m else None
        p["titel"] = _tekst(celle(r, i_titel))
        p["originalTitel"] = _tekst(celle(r, i_orig))
        p["aar"] = _aar(celle(r, i_aar))
        p["genrer"] = _genre_liste(celle(r, i_gen))
        p["spilletid"] = _minutter(celle(r, i_tid))
        rating = _tal(celle(r, i_rat))
        p["karakter"] = round(rating, 1) if rating is not None else None
        ud.append(p)
    return format_, ud


def fortolk(indhold: bytes, filnavn: str = "") -> Resultat:
    """Giver (format, poster, sprunget, dubletter). Poster har faste felter og `id`."""
    tekst = afkod(indhold)
    if tekst.startswith("﻿"):
        tekst = tekst[1:]
    if not tekst.strip():
        return Resultat("tekst", [], 0, 0)
    if tekst.lstrip().startswith("["):
        format_, raa = _json(tekst)
    else:
        try:
            fundet = _csv(tekst)
        except csv.Error:
            # Fx en tekstliste med et løst anførselstegn: læs den linje for linje i stedet.
            fundet = None
        format_, raa = fundet if fundet else _tekst_liste(tekst)
    poster, set_, sprunget, dubletter = [], set(), 0, 0
    for p in raa:
        if not p["imdbId"] and not p["titel"]:
            sprunget += 1
            continue
        p["id"] = p["imdbId"] or lav_id(p["titel"], p["aar"])
        if p["id"] in set_:
            dubletter += 1
            continue
        set_.add(p["id"])
        poster.append(p)
    return Resultat(format_, poster, sprunget, dubletter)
