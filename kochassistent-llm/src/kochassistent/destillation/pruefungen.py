"""Die vier automatischen Prüfungen der Destillations-Pipeline (LIBAR-113).

Jede Prüfung gibt eine Liste von Gründen zurück; leer = bestanden. Ein Beispiel, das eine Prüfung nicht besteht,
wird verworfen — nie angepasst (REQ-013).

  1 quellen   jeder Beleg zeigt auf eine Quelle im Register und eine extrahierte Stelle; Aussage und Antworttexte
              sind Umschreibungen (höchstens 50 gleiche Zeichen am Stück mit dem Quelltext, REQ-010, REQ-105)
  2 loesung   die Lösung des Beispiels steht im Abschnitt: Mengen, Temperaturen und Zeiten mit Zahl und Einheit,
              bei Fehlerbild Ursache und Abhilfe, bei Änderung die Änderung (REQ-013)
  3 denkweg   jeder Schritt hat eine Stütze (Beleg, Rechnung, Eingabe); jede Rechnung wird nachgerechnet (REQ-014, REQ-015)
  4 schema    gültig nach schema/trainingsbeispiel.schema.json über kochassistent.schema_check (REQ-018)
"""
from __future__ import annotations

import re
from functools import lru_cache

from kochassistent import schema_check
from kochassistent.destillation.qa import laengster_wortlaut, rechnung_pruefen, zahlen
from kochassistent.extraktion import einheiten

PRUEFUNGEN = ("quellen", "loesung", "denkweg", "schema")
MAX_WORTLAUT = 50
STUETZEN = {"beleg", "rechnung", "eingabe"}

# Heutige Einheiten; die historischen kommen aus konfig/einheiten.json
EINHEITEN_HEUTE = {
    "g": "g", "gr": "g", "gramm": "g", "kg": "kg", "kilo": "kg", "kilogramm": "kg",
    "ml": "ml", "milliliter": "ml", "cl": "cl", "dl": "dl", "deziliter": "dl", "l": "l", "liter": "l",
    "sekunde": "sekunde", "sekunden": "sekunde", "sek": "sekunde",
    "minute": "minute", "minuten": "minute", "min": "minute", "min.": "minute",
    "stunde": "stunde", "stunden": "stunde", "std": "stunde", "std.": "stunde", "h": "stunde",
    "tag": "tag", "tage": "tag", "tagen": "tag",
    "°c": "grad", "° c": "grad", "°": "grad", "grad celsius": "grad", "grad": "grad",
    "prozent": "prozent", "%": "prozent",
}
STOPP = {"nicht", "einen", "einem", "einer", "eines", "durch", "werden", "wird", "dann", "damit", "diese", "dieser",
         "dieses", "sollte", "sollst", "kannst", "musst", "deine", "deinen", "deiner", "dabei", "wenn", "weil", "sowie",
         "etwas", "immer", "sonst", "schon", "unter", "neben", "zwischen", "darauf", "davon", "dafür", "dafuer", "wieder",
         "eine", "auch", "noch", "sein", "sind", "dass", "sich", "oder", "aber", "nach", "beim", "dein", "deine", "mehr",
         "sehr", "alle", "viel", "kann", "muss", "soll", "wäre", "hast", "bist", "gibt", "denn", "doch", "ganz", "wenig",
         "lass", "lasse", "dich", "dir", "ihn", "ihm", "sie", "war", "waren", "wurde", "haben", "hatte", "machen", "macht"}


@lru_cache(maxsize=1)
def _einheiten_muster() -> tuple[re.Pattern, dict[str, str]]:
    form_zu = dict(EINHEITEN_HEUTE)
    for e in einheiten.lade():
        for f in e.formen:
            form_zu.setdefault(f.lower(), e.id)
            form_zu.setdefault(f.lower().replace("ß", "ss"), e.id)
    alt = "|".join(re.escape(f) for f in sorted(form_zu, key=len, reverse=True))
    muster = re.compile(rf"(?<![\w.,])(?P<zahl>\d+(?:[.,]\d+)?|{einheiten.ZAHL})\s*(?P<einheit>{alt})(?![\wäöüß])", re.I)
    return muster, form_zu


def werte_mit_einheit(text: str) -> set[tuple[float, str]]:
    """«20 Minuten bei 180 °C, Sechs Loth» → {(20, minute), (180, grad), (6, loth)}."""
    muster, form_zu = _einheiten_muster()
    paare = set()
    for m in muster.finditer(text or ""):
        roh = m.group("zahl")
        try:
            wert = float(roh.replace(",", ".")) if re.fullmatch(r"\d+(?:[.,]\d+)?", roh) else einheiten.zahl_wert(roh)
        except (KeyError, ValueError, IndexError):
            continue
        paare.add((round(wert, 3), form_zu[m.group("einheit").lower()]))
    return paare


def _stamm(text: str) -> set[str]:
    """Inhaltswörter ab 4 Buchstaben, auf 5 Zeichen gekürzt (grobe Stammform, auch für alte Schreibweise)."""
    return {w[:5] for w in re.findall(r"[a-zäöü]{4,}", (text or "").lower().replace("ß", "ss")) if w not in STOPP}


def _texte(b: dict) -> list[str]:
    """Alle Lösungstexte des Beispiels: Ausgabe und Denkweg (nicht die Frage)."""
    aus = b.get("ausgabe") if isinstance(b.get("ausgabe"), dict) else {}
    t = [str(aus.get("antwort") or "")]
    for k in aus.get("kriterien") or []:
        if isinstance(k, dict):
            t.append(str(k.get("begruendung") or ""))
    for v in aus.get("vorschlaege") or []:
        if isinstance(v, dict):
            t += [str(v.get(f) or "") for f in ("aenderung", "wirkung", "begruendung", "nebenwirkung")]
    for s in b.get("denkweg") or []:
        if isinstance(s, dict):
            t.append(str(s.get("text") or ""))
    return [x for x in t if x.strip()]


def _frage(b: dict) -> str:
    return str((b.get("eingabe") or {}).get("frage") or "") if isinstance(b.get("eingabe"), dict) else ""


# ---------- Prüfung 1: Quellen ----------

def pruefe_quellen(b: dict, register: dict, abschnitte: dict[str, dict[str, dict]]) -> list[str]:
    """`register`: quelleId → Eintrag aus konfig/quellen.json; `abschnitte`: quelleId → {Abschnitt-ID → Abschnitt}."""
    belege = b.get("belege")
    if not isinstance(belege, list) or not belege:
        return ["quellen:kein-beleg"]
    gruende = []
    for i, bel in enumerate(belege):
        if not isinstance(bel, dict):
            gruende.append(f"quellen:beleg-{i}-kein-objekt")
            continue
        q = bel.get("quelleId")
        if q not in register:
            gruende.append(f"quellen:quelle-nicht-im-register:{q}")
            continue
        stelle = str(bel.get("stelle") or "").split(" · ")[0].strip()
        abschnitt = abschnitte.get(q, {}).get(stelle)
        if abschnitt is None:
            gruende.append(f"quellen:stelle-unbekannt:{stelle or '-'}")
            continue
        if not str(bel.get("aussage") or "").strip():
            gruende.append(f"quellen:aussage-leer:{bel.get('id')}")
        elif (n := laengster_wortlaut(str(bel["aussage"]), abschnitt["text"])) > MAX_WORTLAUT:
            gruende.append(f"quellen:wortlaut-aussage:{n}")
        for t in _texte(b):
            if (n := laengster_wortlaut(t, abschnitt["text"])) > MAX_WORTLAUT:
                gruende.append(f"quellen:wortlaut-antwort:{n}")
                break
    return gruende


# ---------- Prüfung 2: echte Lösung ----------

def _rechnungs_zahlen(b: dict) -> set[float]:
    zs: set[float] = set()
    for s in b.get("denkweg") or []:
        st = s.get("stuetze") if isinstance(s, dict) else None
        if isinstance(st, dict) and st.get("art") == "rechnung":
            ok, z = rechnung_pruefen(str(st.get("rechnung") or ""))
            if ok:
                zs |= z
    return zs


def pruefe_loesung(b: dict, abschnitt: dict) -> list[str]:
    """Lösung des Beispiels gegen die Lösung im Abschnitt; Abweichung → verwerfen."""
    text = abschnitt["text"]
    paare_quelle = werte_mit_einheit(text)
    for m in abschnitt.get("mengen") or []:
        if m.get("wert") is not None and m.get("einheit"):
            paare_quelle.add((round(float(m["wert"]), 3), m["einheit"]))
        if m.get("metrisch_wert") is not None and m.get("metrisch_einheit"):
            paare_quelle.add((round(float(m["metrisch_wert"]), 3), m["metrisch_einheit"]))
    zahlen_quelle = zahlen(text) | {round(w, 3) for w, _ in paare_quelle}
    frage = _frage(b)
    paare_frage, zahlen_frage = werte_mit_einheit(frage), zahlen(frage)
    rechnung = _rechnungs_zahlen(b)
    loesung = " ".join(_texte(b))
    gruende = []
    gesehen = set()
    for wert, einheit in sorted(werte_mit_einheit(loesung)):
        gesehen.add(round(wert, 4))
        if (wert, einheit) in paare_quelle or (wert, einheit) in paare_frage or round(wert, 4) in rechnung:
            continue
        art = "einheit" if round(wert, 4) in zahlen_quelle | zahlen_frage else "wert"
        gruende.append(f"loesung:{art}:{wert:g} {einheit}")
    for z in sorted(zahlen(loesung) - gesehen):
        if z not in zahlen_quelle and z not in zahlen_frage and z not in rechnung:
            gruende.append(f"loesung:zahl:{z:g}")
    aufgabe = b.get("aufgabe")
    aus = b.get("ausgabe") if isinstance(b.get("ausgabe"), dict) else {}
    vorschlaege = [v for v in aus.get("vorschlaege") or [] if isinstance(v, dict)]
    stamm_quelle = _stamm(text)
    if aufgabe in ("fehlerbild", "aendern"):
        if not vorschlaege:
            gruende.append("loesung:keine-abhilfe" if aufgabe == "fehlerbild" else "loesung:keine-aenderung")
        for v in vorschlaege:
            if not _stamm(v.get("aenderung")) & stamm_quelle:
                gruende.append("loesung:abhilfe-nicht-in-quelle" if aufgabe == "fehlerbild" else "loesung:aenderung-nicht-in-quelle")
            if aufgabe == "fehlerbild" and not _stamm(v.get("begruendung")) & stamm_quelle:
                gruende.append("loesung:ursache-nicht-in-quelle")
    elif aufgabe == "bewerten" and not [k for k in aus.get("kriterien") or [] if isinstance(k, dict)]:
        gruende.append("loesung:keine-bewertung")
    elif aufgabe == "wissen" and not str(aus.get("antwort") or "").strip():
        gruende.append("loesung:keine-antwort")
    return gruende


# ---------- Prüfung 3: Denkweg ----------

def pruefe_denkweg(b: dict) -> list[str]:
    schritte = b.get("denkweg")
    if not isinstance(schritte, list) or not schritte:
        return ["denkweg:leer"]
    beleg_ids = {bel.get("id") for bel in b.get("belege") or [] if isinstance(bel, dict)}
    gruende = []
    for i, s in enumerate(schritte, 1):
        st = s.get("stuetze") if isinstance(s, dict) else None
        if not isinstance(st, dict) or st.get("art") not in STUETZEN:
            gruende.append(f"denkweg:schritt-{i}-ohne-stuetze")
        elif st["art"] == "beleg" and st.get("belegId") not in beleg_ids:
            gruende.append(f"denkweg:schritt-{i}-beleg-unbekannt")
        elif st["art"] == "rechnung" and not rechnung_pruefen(str(st.get("rechnung") or ""))[0]:
            gruende.append(f"denkweg:schritt-{i}-rechnung-falsch")
    return gruende


# ---------- Prüfung 4: Schema ----------

def pruefe_schema(b: dict) -> list[str]:
    v = _validator()
    return [f"schema:{'/'.join(map(str, f.absolute_path)) or '(Beispiel)'}:{f.validator}"
            for f in sorted(v.iter_errors(b), key=lambda e: list(e.absolute_path))]


@lru_cache(maxsize=1)
def _validator():
    return schema_check.lade_validator()


def _sicher(name: str, fn, *args) -> list[str]:
    """Falsch getypte Lehrer-Ausgabe (Liste statt Text usw.) verwirft das Beispiel, sie bricht den Lauf nicht ab."""
    try:
        return fn(*args)
    except (TypeError, AttributeError, KeyError, ValueError) as exc:
        return [f"{name}:Typfehler: {type(exc).__name__}: {str(exc)[:120]}"]


def pruefe_alle(b: dict, abschnitt: dict, register: dict, abschnitte: dict[str, dict[str, dict]]) -> dict[str, list[str]]:
    """Alle vier Prüfungen; setzt `pruefung` am Beispiel und gibt die Gründe je Prüfung zurück."""
    g = {"quellen": _sicher("quellen", pruefe_quellen, b, register, abschnitte),
         "loesung": _sicher("loesung", pruefe_loesung, b, abschnitt),
         "denkweg": _sicher("denkweg", pruefe_denkweg, b)}
    besteht = not any(g.values())
    b["pruefung"] = {"loesungAusQuelle": not g["loesung"], "rechnungenGeprueft": not g["denkweg"],
                     "status": "automatisch" if besteht else "verworfen"}
    g["schema"] = _sicher("schema", pruefe_schema, b)
    if g["schema"]:
        b["pruefung"]["status"] = "verworfen"
    return g
