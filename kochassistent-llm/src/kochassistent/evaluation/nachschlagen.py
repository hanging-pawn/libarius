"""Nachschlage-Variante (LIBAR-127, REQ-041): lokaler Index über die `belege` der Trainingsdaten.

Basismodell ohne Feinabstimmung plus Nachschlagen: Zu jeder Frage holt ein BM25-Index die passendsten Belege
(Aussage in eigenen Worten, Quelle, Stelle) und stellt sie vor die Frage. Kein Dienst, keine Einbettung: der Index
läuft rein lokal in Python und ist mit fester Reihenfolge reproduzierbar.

Trainingsdaten = `daten/destilliert/voll/beispiele.jsonl`, sonst alle `daten/destilliert/*/beispiele.jsonl`
(wie `ueberschneidung`). Beide Formate werden gelesen: `belege[]` (Schema) und `beleg` (ältere Läufe v02/v03).
Belege von Abschnitten der Halteliste und aus deren Variantenquellen (dasselbe Buch in anderer Fassung) bleiben
draussen, damit das Nachschlagen die Goldset-Lösung nicht aus der Quelle abschreibt.
"""
from __future__ import annotations

import collections
import hashlib
import json
import math
import re
from pathlib import Path

from kochassistent.evaluation import halteliste, ueberschneidung

PROJEKT = Path(__file__).resolve().parents[3]
DESTILLIERT = PROJEKT / "daten" / "destilliert"
K1, B = 1.5, 0.75
WORT = re.compile(r"[a-zäöü0-9]{3,}")


def trainingsdateien(wurzel: Path | None = None) -> list[Path]:
    wurzel = wurzel or DESTILLIERT
    voll = wurzel / "voll" / "beispiele.jsonl"
    return [voll] if voll.exists() else sorted(wurzel.glob("*/beispiele.jsonl"))


def _belege_aus(r: dict) -> list[dict]:
    if isinstance(r.get("belege"), list):
        return [{"aussage": b.get("aussage"), "quelle": b.get("quelleId"), "stelle": b.get("stelle")}
                for b in r["belege"] if isinstance(b, dict)]
    if isinstance(r.get("beleg"), dict):
        return [{"aussage": r["beleg"].get("aussage"), "quelle": r.get("quelle"), "stelle": r.get("stelle")}]
    return []


def sammle(dateien: list[Path], gesperrt_ids: set[str], gesperrt_quellen: set[str]) -> list[dict]:
    """Eindeutige Belege (nach Aussage) ohne gesperrte Abschnitte und Quellen, in fester Reihenfolge."""
    gesehen: set[str] = set()
    aus: list[dict] = []
    for pfad in dateien:
        for z in pfad.read_text("utf-8").splitlines():
            if not z.strip():
                continue
            r = json.loads(z)
            if ueberschneidung.ids_in(r) & gesperrt_ids:
                continue
            for b in _belege_aus(r):
                text = str(b["aussage"] or "").strip()
                if not text or b["quelle"] in gesperrt_quellen or text in gesehen:
                    continue
                gesehen.add(text)
                aus.append({"aussage": text, "quelle": b["quelle"] or "?", "stelle": str(b["stelle"] or "")})
    return aus


def woerter(text: str) -> list[str]:
    return WORT.findall(text.lower().replace("ß", "ss"))


class Index:
    """BM25 über die Aussagen der Belege."""

    def __init__(self, belege: list[dict]):
        self.belege = belege
        self.docs = [collections.Counter(woerter(b["aussage"])) for b in belege]
        self.laenge = [sum(d.values()) for d in self.docs]
        self.mittel = (sum(self.laenge) / len(self.laenge)) if self.laenge else 0.0
        df = collections.Counter(w for d in self.docs for w in d)
        n = len(self.docs)
        self.idf = {w: math.log(1 + (n - f + 0.5) / (f + 0.5)) for w, f in df.items()}

    def suche(self, frage: str, k: int = 5) -> list[dict]:
        q = set(woerter(frage))
        werte = []
        for i, d in enumerate(self.docs):
            s = 0.0
            for w in q & d.keys():
                tf = d[w]
                s += self.idf[w] * tf * (K1 + 1) / (tf + K1 * (1 - B + B * self.laenge[i] / (self.mittel or 1)))
            if s > 0:
                werte.append((-s, i))
        return [self.belege[i] for _, i in sorted(werte)[:k]]

    def pruefsumme(self) -> str:
        return hashlib.sha256("\n".join(b["aussage"] for b in self.belege).encode()).hexdigest()[:16]


def baue(wurzel: Path | None = None, halte: Path | None = None) -> tuple[Index, dict]:
    h = halteliste.lade(halte)
    dateien = trainingsdateien(wurzel)
    belege = sammle(dateien, halteliste.alle_ids(h), set(h.get("variantenQuellen", [])))
    idx = Index(belege)
    meta = {"dateien": [str(p.relative_to(PROJEKT)) if p.is_relative_to(PROJEKT) else str(p) for p in dateien],
            "belege": len(belege), "pruefsumme": idx.pruefsumme(),
            "gesperrt": {"abschnitte": len(halteliste.alle_ids(h)), "quellen": h.get("variantenQuellen", [])}}
    return idx, meta


def kontext(treffer: list[dict]) -> str:
    """Belege als Block vor der Frage."""
    if not treffer:
        return ""
    zeilen = [f"- {b['aussage']} (Quelle {b['quelle']}, {b['stelle'].split(' · ')[0]})" for b in treffer]
    return "Nachgeschlagene Belege (nutze sie, wenn sie passen):\n" + "\n".join(zeilen) + "\n\n"
