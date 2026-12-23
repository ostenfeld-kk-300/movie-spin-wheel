"""Kanoniske danske genrenavne og oversættelse fra IMDb-navne og TMDB-id'er."""
from __future__ import annotations

_IMDB = {
    "action": "Action", "adventure": "Eventyr", "animation": "Animation",
    "biography": "Biografi", "comedy": "Komedie", "crime": "Krimi",
    "documentary": "Dokumentar", "drama": "Drama", "family": "Familie",
    "fantasy": "Fantasy", "film-noir": "Film noir", "history": "Historie",
    "horror": "Gyser", "music": "Musik", "musical": "Musical",
    "mystery": "Mysterie", "romance": "Romantik", "sci-fi": "Science fiction",
    "short": "Kortfilm", "sport": "Sport", "thriller": "Thriller", "war": "Krig",
    "western": "Western", "news": "Nyheder", "reality-tv": "Reality",
    "talk-show": "Talkshow", "game-show": "Gameshow",
    # Små ekstra stavemåder (ikke i kontrakten; skader ikke).
    "science fiction": "Science fiction", "film noir": "Film noir",
}

_TMDB = {
    28: "Action", 12: "Eventyr", 16: "Animation", 35: "Komedie", 80: "Krimi",
    99: "Dokumentar", 18: "Drama", 10751: "Familie", 14: "Fantasy",
    36: "Historie", 27: "Gyser", 10402: "Musik", 9648: "Mysterie",
    10749: "Romantik", 878: "Science fiction", 10770: "TV-film",
    53: "Thriller", 10752: "Krig", 37: "Western",
    10762: "Familie", 10763: "Nyheder", 10764: "Reality", 10766: "Drama",
    10767: "Talkshow", 10768: "Krig",
}
_TMDB_FLERE = {
    10759: ["Action", "Eventyr"],
    10765: ["Science fiction", "Fantasy"],
}


def kanonisk(navn) -> str:
    """Et enkelt genrenavn (IMDb-navn eller allerede dansk) til kanonisk navn."""
    tekst = str(navn).strip()
    return _IMDB.get(tekst.lower(), tekst)


def _unik(navne):
    ud = []
    for n in navne:
        if n and n not in ud:
            ud.append(n)
    return ud


def oversaet_navne(navne) -> list:
    """Liste af genrenavne -> kanoniske danske navne uden dubletter."""
    return _unik(kanonisk(n) for n in (navne or []) if str(n).strip())


def fra_tmdb(genrer) -> list:
    """TMDB's `genres` ([{id, name}]) eller en liste af id'er -> danske navne."""
    ud = []
    for g in genrer or []:
        if isinstance(g, dict):
            gid, navn = g.get("id"), g.get("name")
        else:
            gid, navn = g, None
        if gid in _TMDB_FLERE:
            ud.extend(_TMDB_FLERE[gid])
        elif gid in _TMDB:
            ud.append(_TMDB[gid])
        elif navn and str(navn).strip():
            ud.append(str(navn).strip())
    return _unik(ud)
