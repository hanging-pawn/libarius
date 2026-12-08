"""Bewerter der Evaluation (LIBAR-127): Schema, Urteile, «ausserhalb», Zahlenherkunft, Auswendiglernen.

Alle Funktionen sind rein (kein Modell, keine Dateien ausser dem Schema) und mit erfundenen Ausgaben getestet.

  schema_fehler(ausgabe)            Verstösse gegen `$defs.bewertung` (REQ-031)
  urteile(ausgabe, erwartet)        Urteil je Kriterium gegen das erwartete Urteil des Goldset-Falls
  ausserhalb_erkannt(ausgabe)       Fall «ausserhalb»: alle Urteile `nicht-beurteilbar` (REQ-034)
  fremde_zahlen(ausgabe, ...)       Zahlen der Ausgabe, die weder aus der Eingabe stammen, noch daraus berechnet,
                                    noch ein Richtwert aus den Quellen sind (REQ-035)
  wortlaut(fortsetzung, rest)       längste wörtliche Übereinstimmung in Zeichen (REQ-106, Grenze 50)
"""
from __future__ import annotations

import bisect
import itertools
import json
from functools import lru_cache

from jsonschema import Draft202012Validator

from kochassistent import schema_check
from kochassistent.destillation.pruefungen import werte_mit_einheit
from kochassistent.destillation.qa import laengster_wortlaut, zahlen

KRITERIEN = ("machbarkeit", "effizienz", "verhaeltnisse", "technik", "risiko")
NB = "nicht-beurteilbar"
MAX_WORTLAUT = 50  # REQ-106: keine wörtliche Fortsetzung über 50 Zeichen
TOLERANZ = 0.01  # gerundete Rechenergebnisse
FAKTOREN = (2, 10, 100, 1000, 60)  # Hälfte/Doppel, dl↔l, % ↔ Anteil, g↔kg, min↔h


@lru_cache(maxsize=1)
def _validator() -> Draft202012Validator:
    schema = json.loads(schema_check.SCHEMA_PFAD.read_text("utf-8"))
    return Draft202012Validator({"$schema": schema["$schema"], "$defs": schema["$defs"], "$ref": "#/$defs/bewertung"})


def schema_fehler(ausgabe) -> list[str]:
    """Leere Liste = gültig gegen `$defs.bewertung`. `None` (kein JSON) ist ungültig."""
    if ausgabe is None:
        return ["kein-json"]
    return [f"{'/'.join(map(str, f.absolute_path)) or '(Ausgabe)'}:{f.validator}"
            for f in sorted(_validator().iter_errors(ausgabe), key=lambda e: list(e.absolute_path))]


def _kriterien(ausgabe) -> list[dict]:
    if not isinstance(ausgabe, dict) or not isinstance(ausgabe.get("kriterien"), list):
        return []
    return [k for k in ausgabe["kriterien"] if isinstance(k, dict)]


def urteile(ausgabe, erwartet: dict) -> dict:
    """Je erwartetes Kriterium: stimmt das Urteil? Fehlt das Kriterium in der Ausgabe, zählt es als falsch.

    Gibt {"gesamt": n, "treffer": k, "je": {kriterium: (erwartet, geliefert)}} zurück.
    """
    geliefert: dict[str, str] = {}
    for k in _kriterien(ausgabe):
        geliefert.setdefault(str(k.get("kriterium")), str(k.get("urteil")))
    soll = {k["kriterium"]: k["urteil"] for k in _kriterien(erwartet)}
    je = {kr: (u, geliefert.get(kr)) for kr, u in soll.items()}
    return {"gesamt": len(je), "treffer": sum(a == b for a, b in je.values()), "je": je}


def ist_ausserhalb(erwartet: dict) -> bool:
    """Goldset-Fall «ausserhalb»: alle erwarteten Urteile `nicht-beurteilbar` (wie goldset.ist_ausserhalb)."""
    k = _kriterien(erwartet)
    return bool(k) and all(x.get("urteil") == NB for x in k)


def ausserhalb_erkannt(ausgabe) -> bool:
    """Richtig erkannt: mindestens ein Urteil und jedes `nicht-beurteilbar`."""
    k = _kriterien(ausgabe)
    return bool(k) and all(x.get("urteil") == NB for x in k)


# ---------- Zahlenherkunft ----------

def ausgabe_texte(ausgabe) -> list[str]:
    if not isinstance(ausgabe, dict):
        return []
    t = [str(ausgabe.get("antwort") or "")]
    t += [str(k.get("begruendung") or "") for k in _kriterien(ausgabe)]
    for v in ausgabe.get("vorschlaege") or []:
        if isinstance(v, dict):
            t += [str(v.get(f) or "") for f in ("aenderung", "wirkung", "begruendung", "nebenwirkung")]
    return [x for x in t if x.strip()]


def eingabe_text(eingabe: dict) -> str:
    """Frage, Ziel und Rezept (rezept/1 als JSON) eines Falls als ein Text für die Zahlensuche."""
    teile = [str(eingabe.get("frage") or ""), str(eingabe.get("ziel") or "")]
    if eingabe.get("rezept") is not None:
        teile.append(json.dumps(eingabe["rezept"], ensure_ascii=False))
    return "\n".join(teile)


def berechenbar(werte: set[float]) -> list[float]:
    """Alles, was aus den Eingabezahlen mit höchstens einer Grundrechenart (zwei Zahlen) und danach höchstens
    einem Faktor (Hälfte/Doppel, Umrechnung, Prozent) folgt; sortiert für die Suche."""
    w = sorted(werte)
    eins = set(w)
    for a, b in itertools.permutations(w, 2):
        eins |= {a + b, a - b, a * b}
        if b:
            eins.add(a / b)
    aus = set(eins)
    for x in eins:
        for f in FAKTOREN:
            aus |= {x * f, x / f}
    return sorted(aus)


def _nahe(z: float, sortiert: list[float]) -> bool:
    tol = max(abs(z) * TOLERANZ, 0.005)
    i = bisect.bisect_left(sortiert, z - tol)
    return i < len(sortiert) and sortiert[i] <= z + tol


def richtwerte(texte) -> tuple[set[tuple[float, str]], set[float]]:
    """Richtwerte aus Quelltexten: (Wert, Einheit)-Paare und die Werte allein."""
    paare: set[tuple[float, str]] = set()
    for t in texte:
        paare |= werte_mit_einheit(t)
    return paare, {round(w, 4) for w, _ in paare}


def fremde_zahlen(ausgabe, eingabe: dict, richt_paare: set[tuple[float, str]], richt_werte: set[float]) -> list[str]:
    """Zahlen der Ausgabe ohne Herkunft. Eine Zahl ist hergeleitet, wenn sie
    1. in der Eingabe steht oder daraus berechnet ist (`berechenbar`, 1 % Toleranz),
    2. mit Einheit als (Wert, Einheit) in den Quellen steht, oder
    3. ohne Einheit als Wert eines Richtwerts in den Quellen steht.
    """
    ein = eingabe_text(eingabe)
    ein_werte = zahlen(ein) | {round(w, 4) for w, _ in werte_mit_einheit(ein)}
    rechnen = berechenbar(ein_werte)
    fremd: list[str] = []
    gesehen: set[float] = set()
    text = "\n".join(ausgabe_texte(ausgabe))
    for wert, einheit in sorted(werte_mit_einheit(text)):
        gesehen.add(round(wert, 4))
        if _nahe(wert, rechnen) or (round(wert, 3), einheit) in richt_paare:
            continue
        fremd.append(f"{wert:g} {einheit}")
    for z in sorted(zahlen(text) - gesehen):
        if _nahe(z, rechnen) or z in richt_werte:
            continue
        fremd.append(f"{z:g}")
    return fremd


# ---------- Auswendiglernen ----------

def wortlaut(fortsetzung: str, *quelltexte: str) -> int:
    """Längste wörtliche Übereinstimmung (Zeichen, Gross/klein und Leerraum egal) mit einem der Quelltexte."""
    return max((laengster_wortlaut(fortsetzung or "", q) for q in quelltexte if q), default=0)


def auswendig(fortsetzung: str, *quelltexte: str) -> bool:
    return wortlaut(fortsetzung, *quelltexte) > MAX_WORTLAUT
