"""Überschneidungsprüfung Training ↔ Goldset (LIBAR-114).

  python -m kochassistent.evaluation.ueberschneidung [--streng]

Exit 0 nur, wenn keine Rezept-, Varianten- oder Abschnitts-ID zugleich im Training und im Goldset vorkommt.
  1  Überschneidung, oder das Goldset nennt eine ID, die nicht auf der Halteliste steht
  2  Eingabe fehlt (Goldset oder Halteliste)

«Training» = alle behaltenen Beispiele `daten/destilliert/*/beispiele.jsonl`. «Goldset» = `eval/goldset/*.jsonl` plus
die Halteliste `daten/splits/halteliste.json` (die Halteliste ist die Zusage, dass nie trainiert wird). Eine ID ist eine
Abschnitts-ID (`G1-0008`, zugleich Rezept-ID); sie steht in `belege[].stelle`, in `abschnitt` / `stueck` oder in der
Beispiel-ID (`<lauf>-<abschnitt>-<aufgabe>`).

Grenze: Frühere Läufe (v02, v03, Korpus v01) führen dasselbe Buch auch aus anderen Fassungen (`G1b`, `DAV49`) mit
anderen IDs oder als Fliesstext. Das sieht ein ID-Vergleich nicht; die Prüfung zählt solche Beispiele und meldet sie
als Hinweis. Mit `--streng` zählt der Hinweis als Überschneidung.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

from kochassistent.evaluation import halteliste

PROJEKT = Path(__file__).resolve().parents[3]
TRAINING = PROJEKT / "daten" / "destilliert"
GOLDSET = PROJEKT / "eval" / "goldset"
ID_MUSTER = re.compile(r"(?<![A-Za-z0-9])[A-Za-z][A-Za-z0-9]*-\d{4}(?!\d)")


def ids_in(record: dict) -> set[str]:
    """Alle Abschnitts-IDs, die ein Beispiel nennt."""
    kandidaten: list[str] = []
    for feld in ("id", "stueck", "abschnitt"):
        if isinstance(record.get(feld), str):
            kandidaten.append(record[feld])
    for b in record.get("belege") or []:
        if isinstance(b, dict) and isinstance(b.get("stelle"), str):
            kandidaten.append(b["stelle"])
    return {m for k in kandidaten for m in ID_MUSTER.findall(k)}


def _zeilen(pfad: Path):
    for z in pfad.read_text("utf-8").splitlines():
        if z.strip():
            yield json.loads(z)


def ids_im_training(training: Path | None = None) -> set[str]:
    training = training or TRAINING
    ids: set[str] = set()
    for pfad in sorted(training.glob("*/beispiele.jsonl")):
        for r in _zeilen(pfad):
            ids |= ids_in(r)
    return ids


def quellen_im_training(quellen: list[str], training: Path | None = None) -> dict[str, int]:
    """Beispiele je Variantenquelle (`G1b`, `DAV49`), die im Training stehen."""
    training = training or TRAINING
    zaehler = {q: 0 for q in quellen}
    for pfad in sorted(training.glob("*/beispiele.jsonl")):
        for r in _zeilen(pfad):
            q = r.get("quelle") or next((b.get("quelleId") for b in r.get("belege") or [] if isinstance(b, dict)), None)
            if q in zaehler:
                zaehler[q] += 1
    return {q: n for q, n in zaehler.items() if n}


def ids_im_goldset(goldset: Path | None = None) -> set[str]:
    goldset = goldset or GOLDSET
    ids: set[str] = set()
    for pfad in sorted(goldset.glob("*.jsonl")):
        for r in _zeilen(pfad):
            ids |= ids_in(r)
    return ids


def pruefe(training: Path | None = None, goldset: Path | None = None, halte: Path | None = None) -> dict:
    h = halteliste.lade(halte)
    gold = ids_im_goldset(goldset)
    trainiert = ids_im_training(training)
    gehalten = halteliste.alle_ids(h)
    return {
        "goldset_ids": len(gold), "halteliste_ids": len(gehalten), "training_ids": len(trainiert),
        "ueberschneidung": sorted((gold | gehalten) & trainiert),
        "nicht_gehalten": sorted(gold - gehalten),
        "variantenquellen": quellen_im_training(h.get("variantenQuellen", []), training),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m kochassistent.evaluation.ueberschneidung", description=__doc__.splitlines()[0])
    ap.add_argument("--streng", action="store_true", help="auch Beispiele aus Variantenquellen (G1b, DAV49) zählen als Überschneidung")
    ap.add_argument("--training", type=Path)
    ap.add_argument("--goldset", type=Path)
    ap.add_argument("--halteliste", type=Path)
    a = ap.parse_args(argv)
    gold_pfad = a.goldset or GOLDSET
    if not list(gold_pfad.glob("*.jsonl")):
        print(f"Goldset fehlt: keine *.jsonl in {gold_pfad}", file=sys.stderr)
        return 2
    if not (a.halteliste or halteliste.HALTELISTE).exists():
        print(f"Halteliste fehlt: {a.halteliste or halteliste.HALTELISTE}", file=sys.stderr)
        return 2
    p = pruefe(a.training, a.goldset, a.halteliste)
    print(f"Goldset {p['goldset_ids']} IDs · Halteliste {p['halteliste_ids']} IDs · Training {p['training_ids']} IDs")
    fehler = 0
    if p["ueberschneidung"]:
        fehler = 1
        print(f"ÜBERSCHNEIDUNG: {len(p['ueberschneidung'])} IDs in Training und Goldset/Halteliste: {', '.join(p['ueberschneidung'])}", file=sys.stderr)
    if p["nicht_gehalten"]:
        fehler = 1
        print(f"NICHT GEHALTEN: Goldset nennt IDs, die nicht auf der Halteliste stehen: {', '.join(p['nicht_gehalten'])}", file=sys.stderr)
    if p["variantenquellen"]:
        text = ", ".join(f"{q} {n} Beispiele" for q, n in p["variantenquellen"].items())
        print(f"Hinweis: Training enthält dasselbe Buch aus anderer Fassung ({text}); IDs unterscheiden sich, "
              f"ein ID-Vergleich sieht das nicht. Vor einem Lauf mit diesen Daten prüfen.", file=sys.stderr)
        if a.streng:
            fehler = 1
    if not fehler:
        print("ok: keine Überschneidung")
    return fehler


if __name__ == "__main__":
    sys.exit(main())
