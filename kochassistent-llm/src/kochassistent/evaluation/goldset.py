"""Goldset prüfen und Abdeckung zeigen (LIBAR-114).

  python -m kochassistent.evaluation.goldset [--datei eval/goldset/kern.jsonl] [--erwartet 50] [--tabelle]

Prüft `kern.jsonl`: jeder Fall schema-gültig, Anzahl, alle vier Aufgaben, alle fünf Kriterien, beide Bereiche,
mindestens 8 Fälle «ausserhalb» (alle Urteile `nicht-beurteilbar`). Mit `--tabelle` die Abdeckung Aufgabe × Kriterium
als Markdown. Exit 0 nur, wenn alles zutrifft.
"""
from __future__ import annotations

import argparse
import collections
import json
import sys
from pathlib import Path

from kochassistent import schema_check

PROJEKT = Path(__file__).resolve().parents[3]
KERN = PROJEKT / "eval" / "goldset" / "kern.jsonl"
AUFGABEN = ("bewerten", "aendern", "fehlerbild", "wissen")
KRITERIEN = ("machbarkeit", "effizienz", "verhaeltnisse", "technik", "risiko")
MIN_AUSSERHALB = 8


def ist_ausserhalb(fall: dict) -> bool:
    k = fall["ausgabe"]["kriterien"]
    return bool(k) and all(x["urteil"] == "nicht-beurteilbar" for x in k)


def abdeckung(faelle: list[dict]) -> dict[str, dict[str, int]]:
    """Fälle je Aufgabe und Kriterium (ein Fall zählt je Kriterium, zu dem er ein Urteil trägt)."""
    z = {a: dict.fromkeys(KRITERIEN, 0) for a in AUFGABEN}
    for f in faelle:
        for k in {x["kriterium"] for x in f["ausgabe"]["kriterien"]}:
            z[f["aufgabe"]][k] += 1
    return z


def tabelle(faelle: list[dict]) -> str:
    z = abdeckung(faelle)
    zeilen = ["| Aufgabe | Fälle | " + " | ".join(KRITERIEN) + " |", "|---|---:|" + "---:|" * len(KRITERIEN)]
    for a in AUFGABEN:
        n = sum(1 for f in faelle if f["aufgabe"] == a)
        zeilen.append(f"| {a} | {n} | " + " | ".join(str(z[a][k]) for k in KRITERIEN) + " |")
    zeilen.append(f"| gesamt | {len(faelle)} | " + " | ".join(str(sum(z[a][k] for a in AUFGABEN)) for k in KRITERIEN) + " |")
    return "\n".join(zeilen)


def pruefe(pfad: Path, erwartet: int) -> tuple[list[str], list[dict]]:
    zeilen = pfad.read_text("utf-8").splitlines()
    mangel = schema_check.pruefe_zeilen(zeilen)
    faelle = [json.loads(z) for z in zeilen if z.strip()]
    if len(faelle) != erwartet:
        mangel.append(f"{len(faelle)} Fälle statt {erwartet}")
    ids = [f.get("id") for f in faelle]
    mangel += [f"ID doppelt: {i}" for i, n in collections.Counter(ids).items() if n > 1]
    if not mangel:
        z = abdeckung(faelle)
        mangel += [f"Aufgabe {a} fehlt" for a in AUFGABEN if not any(f["aufgabe"] == a for f in faelle)]
        mangel += [f"Zelle {a} × {k} ohne Fall" for a in AUFGABEN for k in KRITERIEN if not z[a][k]]
        mangel += [f"Bereich {b} fehlt" for b in ("backen", "kochen") if not any(f["bereich"] == b for f in faelle)]
        n = sum(ist_ausserhalb(f) for f in faelle)
        if n < MIN_AUSSERHALB:
            mangel.append(f"nur {n} Fälle ausserhalb, verlangt {MIN_AUSSERHALB}")
    return mangel, faelle


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m kochassistent.evaluation.goldset", description=__doc__.splitlines()[0])
    ap.add_argument("--datei", type=Path, default=KERN)
    ap.add_argument("--erwartet", type=int, default=50)
    ap.add_argument("--tabelle", action="store_true")
    a = ap.parse_args(argv)
    if not a.datei.exists():
        print(f"Datei fehlt: {a.datei}", file=sys.stderr)
        return 2
    mangel, faelle = pruefe(a.datei, a.erwartet)
    for m in mangel:
        print(m, file=sys.stderr)
    if faelle and a.tabelle:
        print(tabelle(faelle))
    if faelle:
        print(f"{len(faelle)} Fälle · ausserhalb {sum(ist_ausserhalb(f) for f in faelle)} · "
              f"Bereiche {dict(collections.Counter(f['bereich'] for f in faelle))}")
    return 1 if mangel else 0


if __name__ == "__main__":
    sys.exit(main())
