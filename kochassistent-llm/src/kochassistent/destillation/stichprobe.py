"""Feste Stichprobe für den Lehrer-Benchmark (LIBAR-109, REQ-050, REQ-051).

`konfig/lehrer_stichprobe.json` hält nur IDs und Metadaten, keinen Buchtext (das Repo ist öffentlich). Der Text kommt
zur Laufzeit aus den lokalen Daten:

  Quelle G1/G1b   `daten/roh/<quelleId>/abschnitte.jsonl` (LIBAR-106), ID `G1-0035`
  übrige Quellen  `daten/korpus/<korpus>/korpus_meta.jsonl`, ID `<quelle>-k<sha1 des Textes, 10 Zeichen>`

  waehlen     Stichprobe ziehen (Saat fest) und konfig/lehrer_stichprobe.json schreiben
  referenz    Prüfblatt `Lehrer-Stichprobe.md` mit Entwurf der Referenzlösung je Passage schreiben

Die Referenzlösung ist ein Entwurf ohne Modell: die Sätze der Passage mit den meisten Zahlen und Regelwörtern. So hängt
sie von keinem Kandidaten ab. Gianluca prüft sie (ok/falsch/Korrektur).
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import random
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

from kochassistent.destillation.qa import quellenart, zahlen

PROJEKT = Path(__file__).resolve().parents[3]
STICHPROBE = PROJEKT / "konfig" / "lehrer_stichprobe.json"
QUELLEN = PROJEKT / "konfig" / "quellen.json"
SAAT = 109
KORPUS = "v01"
MIN_ZEICHEN, MAX_ZEICHEN = 400, 2500
# Quoten: Buchabschnitte des Pilotbuchs je Typ, Korpusstücke je Quellenart (Rest wird aufgefüllt, wo vorhanden)
QUOTE_PILOT = {"Rezept": 10, "Technik": 6, "Grundverhaeltnis": 3, "Warenkunde": 1}
QUOTE_KORPUS = {"buch-historisch": 12, "lehrbuch": 10, "leitfaden": 6, "artikel": 6, "paper": 6}
MAX_JE_QUELLE = 3


def _quellen() -> dict:
    return json.loads(QUELLEN.read_text("utf-8"))["quellen"]


def stueck_id(quelle: str, text: str) -> str:
    return f"{quelle}-k{hashlib.sha1(text.encode()).hexdigest()[:10]}"


def _abschnitte(projekt: Path, quelle: str, q: dict) -> list[dict]:
    pfad = projekt / "daten" / "roh" / quelle / "abschnitte.jsonl"
    if not pfad.exists():
        return []
    aus = []
    for z in pfad.read_text("utf-8").splitlines():
        a = json.loads(z)
        aus.append({
            "id": a["id"], "quelle": quelle, "stelle": a.get("fundstelle_text") or a["id"], "art": "buch-historisch",
            "rechtsstatus": q.get("rechtsstatus", "geschuetzt"), "historisch": True, "typ": a["typ"],
            "bereich": a.get("bereich"), "text": a["text"], "lizenz": None,
        })
    return aus


def _korpus(projekt: Path, korpus: str, ohne_quellen: set[str]) -> list[dict]:
    ordner = projekt / "daten" / "korpus" / korpus
    if not (ordner / "korpus_meta.jsonl").exists():
        return []
    pfade = {}
    for r in csv.DictReader(open(ordner / "bericht.tsv", encoding="utf-8"), delimiter="\t"):
        if r["status"] == "aufgenommen":
            pfade[r["datei"].rsplit("/", 1)[-1]] = r["datei"]
    aus = []
    for z in open(ordner / "korpus_meta.jsonl", encoding="utf-8"):
        s = json.loads(z)
        if s["quelle"] in ohne_quellen or s["datei"] not in pfade:
            continue
        art, status, lizenz, hist = quellenart(pfade[s["datei"]])
        aus.append({
            "id": stueck_id(s["quelle"], s["text"]), "quelle": s["quelle"], "stelle": s["fundstelle"], "art": art,
            "rechtsstatus": status, "historisch": hist, "typ": None, "bereich": None, "text": s["text"], "lizenz": lizenz,
        })
    return aus


def alle_passagen(projekt: Path = PROJEKT, korpus: str = KORPUS) -> list[dict]:
    """Alle verfügbaren Passagen: Abschnitte der extrahierten Bücher, dazu Korpusstücke der übrigen Quellen."""
    q = _quellen()
    passagen, mit_abschnitten = [], set()
    for quelle, daten in q.items():
        a = _abschnitte(projekt, quelle, daten)
        if a:
            passagen += a
            mit_abschnitten.add(quelle)
    # Quellen mit Abschnitten stehen im Korpus unter eigener ID (z. B. DAV49 = G1): beide Wege nicht mischen
    gleichwertig = {"DAV49", "G1b", "G1"} if mit_abschnitten else set()
    return passagen + _korpus(projekt, korpus, mit_abschnitten | gleichwertig)


def waehle(passagen: list[dict], saat: int = SAAT) -> list[dict]:
    """Zufällige, über Typen, Quellenarten und Quellen gestreute Auswahl. Gleiche Saat, gleiche Daten, gleiche Auswahl."""
    rnd = random.Random(saat)
    brauchbar = [p for p in passagen if MIN_ZEICHEN <= len(p["text"]) <= MAX_ZEICHEN]
    auswahl: list[dict] = []
    pilot = [p for p in brauchbar if p["typ"]]
    for typ, n in QUOTE_PILOT.items():
        kand = sorted((p for p in pilot if p["typ"] == typ and p["quelle"] == "G1"), key=lambda p: p["id"])
        auswahl += rnd.sample(kand, min(n, len(kand)))
    korpus = [p for p in brauchbar if not p["typ"]]
    for art, n in QUOTE_KORPUS.items():
        je_quelle: dict[str, list] = defaultdict(list)
        for p in sorted((p for p in korpus if p["art"] == art), key=lambda p: p["id"]):
            je_quelle[p["quelle"]].append(p)
        quellen = sorted(je_quelle)
        rnd.shuffle(quellen)
        gewaehlt: list[dict] = []
        runde = 0
        while len(gewaehlt) < n and runde < MAX_JE_QUELLE and quellen:
            for qid in quellen:
                kand = [p for p in je_quelle[qid] if p not in gewaehlt]
                if kand and len(gewaehlt) < n:
                    gewaehlt.append(rnd.choice(kand))
            runde += 1
        auswahl += gewaehlt
    return auswahl


def schreibe_stichprobe(auswahl: list[dict], pfad: Path = STICHPROBE, saat: int = SAAT, korpus: str = KORPUS) -> dict:
    quellen = sorted({p["quelle"] for p in auswahl})
    doc = {
        "version": 1,
        "beschreibung": "Feste Stichprobe für den Lehrer-Benchmark (LIBAR-109). Nur IDs und Metadaten, kein Text; der Text "
                        "wird zur Laufzeit aus daten/roh/ und daten/korpus/ gelesen (kochassistent.destillation.stichprobe).",
        "saat": saat, "korpus": korpus,
        "anzahl": len(auswahl), "quellen": len(quellen),
        "je_art": dict(Counter(p["art"] for p in auswahl)),
        "je_rechtsstatus": dict(Counter(p["rechtsstatus"] for p in auswahl)),
        "abschnitte": [
            {"id": p["id"], "quelle": p["quelle"], "art": p["art"], "rechtsstatus": p["rechtsstatus"], **({"typ": p["typ"]} if p["typ"] else {})}
            for p in auswahl
        ],
    }
    pfad.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", "utf-8")
    return doc


def lade_stichprobe(pfad: Path = STICHPROBE, projekt: Path = PROJEKT) -> list[dict]:
    """Die Passagen der festen Stichprobe in der Reihenfolge der Datei. Fehlt eine ID in den lokalen Daten: Fehler."""
    doc = json.loads(pfad.read_text("utf-8"))
    index = {p["id"]: p for p in alle_passagen(projekt, doc.get("korpus", KORPUS))}
    fehlen = [a["id"] for a in doc["abschnitte"] if a["id"] not in index]
    if fehlen:
        raise LookupError(f"{len(fehlen)} IDs der Stichprobe fehlen in den lokalen Daten, z. B. {fehlen[:3]}")
    return [index[a["id"]] for a in doc["abschnitte"]]


def stichprobe_pruefsumme(pfad: Path = STICHPROBE) -> str:
    doc = json.loads(pfad.read_text("utf-8"))
    return hashlib.sha256("\n".join(a["id"] for a in doc["abschnitte"]).encode()).hexdigest()[:16]


# ---------- Referenzlösung (Entwurf) ----------

REGELWORT = re.compile(r"\b(muss|müssen|soll|sollen|darf|damit|weil|darum|dadurch|deshalb|sonst|wenn|so lange|bis|"
                       r"dann|wird|werden|nicht|immer|nie|gerinnt|steif|weich|gar)\b", re.I)


def _saetze(text: str) -> list[str]:
    geschuetzt = re.sub(r"\b(Sgr|No|Nr|Pfd|St|ca|bzw|vgl|Fig|Abb|Tab|et al|z\. B)\.", lambda m: m.group(0).replace(".", "․"), text)
    return [s.replace("․", ".").strip() for s in re.split(r"(?<=[.!?])\s+(?=[A-ZÄÖÜ0-9])", " ".join(geschuetzt.split())) if s.strip()]


def referenz_entwurf(text: str, max_saetze: int = 3, max_zeichen: int = 420) -> tuple[str, list[float]]:
    """Die Sätze mit den meisten Zahlen und Regelwörtern, in Textreihenfolge; dazu die Zahlen der Passage."""
    saetze = _saetze(text)
    punkte = [(len(zahlen(s)) * 2 + len(REGELWORT.findall(s)) - (0.01 * abs(len(s) - 140)), i) for i, s in enumerate(saetze)]
    top = sorted(sorted(punkte, reverse=True)[:max_saetze], key=lambda x: x[1])
    ref, laenge = [], 0
    for _, i in top:
        s = saetze[i]
        if laenge and laenge + len(s) > max_zeichen:
            continue
        ref.append(s if len(s) <= max_zeichen else s[:max_zeichen].rsplit(" ", 1)[0] + " …")
        laenge += len(s)
    return " ".join(ref), sorted(zahlen(text))


def schreibe_referenzblatt(passagen: list[dict], ziel: Path, saat: int = SAAT) -> None:
    def z(t: str) -> str:
        return " ".join(t.split()).replace("|", "/")

    zeilen = [
        "---", "projekt: Libarius (LIBAR)", "typ: Prüfblatt", "ticket: LIBAR-109", "---",
        "# Lehrer-Stichprobe — Referenzlösungen", "",
        f"**Stichprobe:** {len(passagen)} Passagen aus {len({p['quelle'] for p in passagen})} Quellen, fest (Saat {saat}); "
        "IDs in `konfig/lehrer_stichprobe.json`. Dieselbe Liste benutzt der Benchmark `python -m kochassistent.destillation.benchmark`.  ",
        "**Referenzlösung:** Entwurf **ohne Modell** — die Sätze der Passage mit den meisten Zahlen und Regelwörtern (höchstens 3). "
        "Sie hängt so von keinem Lehrer-Kandidaten ab und gibt wieder, was die Quelle selbst als Lösung nennt.  ",
        "**Prüfen:** Gibt der Entwurf die Lösung der Quelle richtig und vollständig wieder? Spalte `ok/falsch/Korrektur`: `ok`, "
        "oder `falsch` mit der richtigen Lösung. Die geprüfte Liste ist die Messlatte für Quellentreue (REQ-051).  ",
        "**Rechtsstatus:** `geschuetzt` heisst: nur lokale Modelle (REQ-109).", "",
        "| Nr | ID | Fundstelle | Quelle · Status | Typ | Referenzlösung (Entwurf) | Zahlen der Passage | ok/falsch/Korrektur |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for i, p in enumerate(passagen, 1):
        ref, zs = referenz_entwurf(p["text"])
        zahlen_txt = ", ".join(f"{x:g}" for x in zs[:14]) + (" …" if len(zs) > 14 else "")
        zeilen.append(
            f"| {i} | {p['id']} | {z(p['stelle'])[:120]} | {p['quelle']} · {p['rechtsstatus']} | {p.get('typ') or p['art']} | "
            f"{z(ref)} | {zahlen_txt or '—'} |  |"
        )
    ziel.parent.mkdir(parents=True, exist_ok=True)
    ziel.write_text("\n".join(zeilen) + "\n", "utf-8")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m kochassistent.destillation.stichprobe", description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="befehl", required=True)
    w = sub.add_parser("waehlen")
    w.add_argument("--saat", type=int, default=SAAT)
    r = sub.add_parser("referenz")
    r.add_argument("--ziel", type=Path, required=True, help="Pfad von Lehrer-Stichprobe.md")
    a = ap.parse_args(argv)
    if a.befehl == "waehlen":
        auswahl = waehle(alle_passagen(), a.saat)
        doc = schreibe_stichprobe(auswahl, saat=a.saat)
        print(f"{doc['anzahl']} Passagen aus {doc['quellen']} Quellen · je Art {doc['je_art']} · Status {doc['je_rechtsstatus']}")
        print(f"→ {STICHPROBE}")
    else:
        schreibe_referenzblatt(lade_stichprobe(), a.ziel)
        print(f"→ {a.ziel}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
