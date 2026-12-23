#!/usr/bin/env python3
"""Filmhjulet: lokal server. Start med `python3 filmhjul.py`."""
from __future__ import annotations

import argparse
import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)


def main(argv=None):
    from server.app import koer

    standard = 8765
    miljo = os.environ.get("FILMHJUL_PORT", "").strip()
    if miljo.isdigit():
        standard = int(miljo)
    p = argparse.ArgumentParser(description="Filmhjulet: en lokal side med et kasinohjul, der vælger en film.")
    p.add_argument("--port", type=int, default=standard,
                   help="port (standard %d, eller FILMHJUL_PORT; 0 vælger en ledig port)" % standard)
    p.add_argument("--testdata", action="store_true", help="brug testdata/film.json i stedet for TMDB (ingen netværk)")
    p.add_argument("--data", default=os.path.join(ROOT, "data"), help="datamappe (standard: data/ ved siden af scriptet)")
    a = p.parse_args(argv)
    if not 0 <= a.port <= 65535:
        p.error("porten skal være mellem 0 og 65535")
    return koer(a.port, a.testdata, a.data)


if __name__ == "__main__":
    sys.exit(main())
