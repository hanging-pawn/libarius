"""Halteliste: Abschnitte und Rezepte des Pilotbuchs, die nie ins Training gehen (LIBAR-114).

  python -m kochassistent.evaluation.halteliste --bauen [--quelle G1] [--seed 114]   # Vorschlag schreiben, wenn keine da ist
  python -m kochassistent.evaluation.halteliste                                      # Inhalt der Liste zeigen

Die Datei `daten/splits/halteliste.json` (gitignored) enthält nur IDs:

  {"format": "halteliste/1", "quelle": "G1", "seed": 114,
   "abschnitte": ["G1-0008", ...],   # Abschnitts-IDs (auch Rezeptabschnitte)
   "rezepte":    ["G1-0008", ...],   # Rezept-IDs = ID des Abschnitts, aus dem das Rezept stammt
   "varianten":  [...],              # IDs von Abschnitten anderer Ausgaben desselben Rezepts
   "variantenQuellen": ["G1b", "DAV49"]}   # Quellen, die dasselbe Buch in anderer Ausgabe oder Fassung führen

Die Destillation (`pipeline.waehle`) überspringt alle diese IDs. `ueberschneidung` prüft dieselbe Liste gegen das Training.
"""
from __future__ import annotations

import argparse
import json
import random
import sys
from pathlib import Path

PROJEKT = Path(__file__).resolve().parents[3]
HALTELISTE = PROJEKT / "daten" / "splits" / "halteliste.json"
ROH = PROJEKT / "daten" / "roh"
FORMAT = "halteliste/1"
SAAT = 114
# Quellen, die dasselbe Buch wie das Pilotbuch in anderer Ausgabe oder Fassung enthalten (Davidis 1849 / 1858)
VARIANTEN_QUELLEN = {"G1": ["G1b", "DAV49"]}


def lade(pfad: Path | None = None) -> dict:
    """Liest die Halteliste; fehlt die Datei, ist die Liste leer (Aufrufer entscheidet, ob das genügt)."""
    pfad = pfad or HALTELISTE
    if not pfad.exists():
        return {"format": FORMAT, "abschnitte": [], "rezepte": [], "varianten": [], "variantenQuellen": []}
    h = json.loads(pfad.read_text("utf-8"))
    if h.get("format") != FORMAT:
        raise ValueError(f"{pfad}: unbekanntes Format {h.get('format')!r}")
    return h


def alle_ids(h: dict) -> set[str]:
    return set(h.get("abschnitte", [])) | set(h.get("rezepte", [])) | set(h.get("varianten", []))


def vorschlag(quelle: str, anzahl: int, seed: int, ausschluss: set[str], roh: Path | None = None) -> list[str]:
    """Abschnitte mit mittlerer Länge, nach Bereich und Typ geschichtet, mit fester Saat. IDs in `ausschluss` bleiben aussen."""
    roh = roh or ROH
    abschnitte = [json.loads(z) for z in (roh / quelle / "abschnitte.jsonl").read_text("utf-8").splitlines() if z.strip()]
    gut = [a for a in abschnitte if a.get("training") and 250 <= len(a.get("text", "")) <= 900 and a["id"] not in ausschluss]
    schichten = {("backen", "Rezept"): 0.30, ("backen", "Technik"): 0.04, ("kochen", "Rezept"): 0.40,
                 ("kochen", "Technik"): 0.20, ("kochen", "Grundverhaeltnis"): 0.06}
    rng = random.Random(seed)
    gewaehlt: list[str] = []
    for (bereich, typ), anteil in schichten.items():
        pool = sorted(a["id"] for a in gut if a["bereich"] == bereich and a["typ"] == typ)
        rng.shuffle(pool)
        gewaehlt += pool[:max(1, round(anzahl * anteil))]
    return sorted(set(gewaehlt))[:anzahl] if len(set(gewaehlt)) >= anzahl else sorted(set(gewaehlt))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m kochassistent.evaluation.halteliste", description=__doc__.splitlines()[0])
    ap.add_argument("--bauen", action="store_true", help="Vorschlag schreiben (nie eine bestehende Liste überschreiben)")
    ap.add_argument("--quelle", default="G1")
    ap.add_argument("--anzahl", type=int, default=50)
    ap.add_argument("--seed", type=int, default=SAAT)
    a = ap.parse_args(argv)
    if a.bauen:
        if HALTELISTE.exists():
            print(f"{HALTELISTE} besteht schon — nicht überschrieben", file=sys.stderr)
            return 2
        from kochassistent.evaluation import ueberschneidung
        bereits = ueberschneidung.ids_im_training()  # nichts halten, was ein früherer Lauf schon trainiert hat
        ids = vorschlag(a.quelle, a.anzahl, a.seed, bereits)
        rezepte = {json.loads(z)["abschnitt"] for z in (ROH / a.quelle / "rezepte.jsonl").read_text("utf-8").splitlines() if z.strip()} \
            if (ROH / a.quelle / "rezepte.jsonl").exists() else set()
        h = {"format": FORMAT, "quelle": a.quelle, "seed": a.seed, "abschnitte": ids,
             "rezepte": [i for i in ids if i in rezepte], "varianten": [],
             "variantenQuellen": VARIANTEN_QUELLEN.get(a.quelle, [])}
        HALTELISTE.parent.mkdir(parents=True, exist_ok=True)
        HALTELISTE.write_text(json.dumps(h, ensure_ascii=False, indent=1) + "\n", "utf-8")
    h = lade()
    print(f"{HALTELISTE}: {len(h['abschnitte'])} Abschnitte, {len(h['rezepte'])} Rezepte, {len(h['varianten'])} Varianten")
    return 0


if __name__ == "__main__":
    sys.exit(main())
