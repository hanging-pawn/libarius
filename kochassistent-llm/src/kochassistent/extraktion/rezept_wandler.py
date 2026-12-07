"""Rezeptabschnitte des Pilotbuchs in das Austauschformat `rezept/1` überführen (LIBAR-107, REQ-003, REQ-007).

Eingabe: `daten/roh/<quelleId>/abschnitte.jsonl` (LIBAR-106), nur Abschnitte vom Typ `Rezept`.
Ausgabe: `daten/roh/<quelleId>/rezepte.jsonl`, eine Zeile je Rezept:

    {"abschnitt": "G1-0008", "rezept": {<rezept/1-Rezept, nur Felder aus FORMAT.md>},
     "unklar": [{"art": ..., "original": ..., "grund": ...}], "mengen_original": [...]}

`rezept` ist, in `{"format": "rezept/1", "rezepte": [rezept]}` gepackt, gültig nach FORMAT.md (`pruefe_rezept_1`).
Was sich nicht eindeutig abbilden lässt, steht in `unklar` — nie geraten:

- Mengen ohne Zutatenwert (Preis, Ofenstufe, Länge, Alkoholgrad, Grössenvergleich wie «ein Ei dick»),
- Spannen («4—6 Loth»: untere Grenze übernommen, Spanne gemeldet),
- Zutaten, deren Name sich nicht sicher aus dem Text lesen lässt (Name `unbenannt`),
- vage Mengen («etwas Salz», «ein Stück Butter»): nicht in `zutaten`, nur gemeldet,
- Felder, die das Buch nicht hergibt: Basiszutat, Sollgewicht, Portionen.

Mengen bleiben unverändert: je Zutat `prozent * basisMengeG` = Menge in g, ml oder Stück, nach Umrechnung der
historischen Einheiten (konfig/einheiten.json). `prozent` ist nicht gerundet, damit die Summe je Rezept vor und
nach der Überführung bis auf Gleitkommagenauigkeit gleich bleibt.
"""
from __future__ import annotations

import argparse
import json
import random
import re
import sys
from collections import Counter
from pathlib import Path

from . import einheiten

PROJEKT = Path(__file__).resolve().parents[3]
EINHEIT_AUS_GROESSE = {"masse": "g", "volumen": "ml", "anzahl": "stk"}
KEINE_ZUTATENMENGE = {"preis", "ofenstufe", "laenge", "alkoholgehalt"}

# --- Zutaten gezählt in Stück (keine Einheit im Buch) -------------------------------------------------------

STUECK = {
    "eier": "Ei", "eiern": "Ei", "ei": "Ei", "eidotter": "Eidotter", "eidottern": "Eidotter", "dotter": "Eidotter",
    "eiweiß": "Eiweiß", "eiweiss": "Eiweiß", "zitrone": "Zitrone", "zitronen": "Zitrone", "zwiebel": "Zwiebel",
    "zwiebeln": "Zwiebel", "lorbeerblatt": "Lorbeerblatt", "lorbeerblätter": "Lorbeerblatt",
    "lorbeerblättern": "Lorbeerblatt", "austern": "Auster", "nelken": "Nelke", "nelke": "Nelke",
}
_STUECK_FORMEN = "|".join(sorted(STUECK, key=len, reverse=True))
STUECK_MUSTER = re.compile(
    rf"(?<![\w])(?P<zahl>{einheiten.SPANNE.replace('(?P<von>', '(?P<von>').replace('(?P<bis>', '(?P<bis>')})\s+"
    rf"(?P<wort>{_STUECK_FORMEN})(?![\wäöüß])(?P<nach>\s+(?:dick|groß|gross|stark|lang)\b)?",
    re.IGNORECASE,
)
# «3 Stück Butter», «ein Stück Butter»: Stückzahl vor der Zutat
STUECK_ZAHL_MUSTER = re.compile(
    rf"(?<![\w])(?P<zahl>{einheiten.ZAHL})\s+Stück(?:e|chen)?(?![\wäöüß])", re.IGNORECASE
)
VAGE_MUSTER = re.compile(
    r"(?<![\w])(?P<v>etwas|wenig|ein wenig|ein Stückchen|ein Stück|eine Prise|ein Paar|ein paar|einige|reichlich|"
    r"nach Belieben|ein Schuss|eine Handvoll|viel)\s+(?:(?:[a-zäöüß]+)\s+)?(?P<n>[A-ZÄÖÜ][\wäöüß\-]+)",
)

STOPPWORTE = {
    "und", "oder", "werden", "wird", "in", "mit", "zu", "auf", "aus", "von", "vom", "zum", "zur", "bei", "nach",
    "dazu", "hinzu", "daran", "darauf", "darüber", "dann", "so", "als", "an", "für", "ist", "sind", "man", "die",
    "den", "dem", "der", "das", "ein", "eine", "einen", "wie", "bis", "oder", "nicht", "kann", "gibt", "gibt",
}
FUELLWORTE = {"von", "vom", "gute", "gutes", "guten", "guter", "frische", "frischen", "frisches", "frischer"}
ABKUERZUNGEN = ("Sgr.", "No.", "Pfd.", "Nr.", "St.", "ca.", "z. B.", "d. h.", "Thlr.", "Pf.")


# --- Hilfen ---------------------------------------------------------------------------------------------------

def _tabelle():
    return {e.id: e for e in einheiten.lade()}


def titel_zu_name(titel: str) -> str:
    t = re.sub(r"^\s*\d+[a-z]?\.\s*", "", titel).strip()
    return t.rstrip(".").strip() or titel.strip() or "ohne Titel"


def _bereinige(t: str) -> str:
    return re.sub(r"^[A-ZÄÖÜ]{1,3}\.\s+|^[IVX]+\.\s+", "", t).strip().rstrip(".").strip()


def lese_name(rest: str) -> str | None:
    """Zutatenname hinter einer Menge: führende kleingeschriebene Eigenschaftswörter plus das erste Hauptwort.

    Bricht an Satzzeichen und Funktionswörtern ab. Findet sich kein Hauptwort, ist der Name unklar (None)."""
    segment = re.split(r"[,.;:()!?]", rest, maxsplit=1)[0]
    tokens = re.findall(r"[\wÄÖÜäöüß\-]+", segment)
    eigen: list[str] = []
    for t in tokens[:5]:
        if t.lower() in FUELLWORTE and not eigen:
            continue
        if t.lower() in STOPPWORTE:
            break
        if t[0].isupper():
            return " ".join(eigen + [t]) if len(eigen) <= 2 else None
        eigen.append(t)
    return None


def _satzteile(text: str) -> list[str]:
    """Sätze für `schritte`; kein Schnitt nach Abkürzungen wie «Sgr.» oder «No.»."""
    geschuetzt = text
    for a in ABKUERZUNGEN:
        geschuetzt = geschuetzt.replace(a, a.replace(".", "․"))
    teile = re.split(r"(?<=[.!?])\s+(?=[A-ZÄÖÜ])", geschuetzt)
    return [t.replace("․", ".").strip() for t in teile if t.strip()]


def _portionen(text: str) -> float | None:
    m = re.search(rf"(?:für|auf)\s+(?P<n>\d+)\s+Personen", text, re.IGNORECASE)
    return float(m.group("n")) if m else None


# --- Kern -----------------------------------------------------------------------------------------------------

def sammle_mengen(text: str, quelle: str | None) -> list[dict]:
    """Alle Mengenangaben des Textes in Textreihenfolge als Rohliste:
    {art: zutat|unklar, stelle, original, name?, einheit?, wert?, grund?}."""
    tab = _tabelle()
    funde: list[tuple[int, int, dict]] = []
    for menge, a, e in einheiten.finde_mengen_mit_stelle(text, quelle):
        groesse = tab[menge.einheit].groesse
        eintrag = {"original": menge.original, "stelle": a}
        if groesse in KEINE_ZUTATENMENGE or menge.metrisch_wert is None or menge.markierung:
            eintrag |= {"art": "unklar", "grund": f"keine_zutatenmenge:{groesse}"}
        elif menge.metrisch_wert <= 0:
            eintrag |= {"art": "unklar", "grund": "menge_null"}
        else:
            eintrag |= {
                "art": "zutat", "einheit": EINHEIT_AUS_GROESSE[groesse], "wert": menge.metrisch_wert,
                "spanne_bis": menge.metrisch_wert_bis,
            }
            if groesse == "anzahl":
                eintrag["einheit"] = "stk"
        funde.append((a, e, eintrag))
    for m in STUECK_MUSTER.finditer(text):
        von = einheiten.zahl_wert(m.group("von"))
        original = m.group(0)
        eintrag = {"original": original, "stelle": m.start()}
        if m.group("nach"):
            eintrag |= {"art": "unklar", "grund": "groessenvergleich"}
        else:
            bis = einheiten.zahl_wert(m.group("bis")) if m.group("bis") else None
            eintrag |= {
                "art": "zutat", "einheit": "stk", "wert": von, "spanne_bis": bis,
                "name_fest": STUECK[m.group("wort").lower()],
            }
        funde.append((m.start(), m.end(), eintrag))
    for m in STUECK_ZAHL_MUSTER.finditer(text):
        von = einheiten.zahl_wert(m.group("zahl"))
        eintrag = {"original": m.group(0), "stelle": m.start()}
        if von <= 1:
            eintrag |= {"art": "unklar", "grund": "vage_menge"}
        else:
            eintrag |= {"art": "zutat", "einheit": "stk", "wert": von, "spanne_bis": None}
        funde.append((m.start(), m.end(), eintrag))
    for m in VAGE_MUSTER.finditer(text):
        funde.append((m.start(), m.end(), {"art": "unklar", "grund": "vage_menge", "original": m.group(0), "stelle": m.start()}))

    # Überlappungen auflösen: echte Mengen vor vagen Wendungen («nach Belieben eine Tasse» bleibt die Tasse),
    # sonst der frühere, längere Fund.
    funde.sort(key=lambda f: (f[2].get("grund") == "vage_menge", f[0], -f[1]))
    belegt: list[tuple[int, int]] = []
    ergebnis = []
    for a, e, eintrag in funde:
        if any(a < be and ba < e for ba, be in belegt):
            continue
        eintrag["ende"] = e
        belegt.append((a, e))
        ergebnis.append(eintrag)
    ergebnis.sort(key=lambda x: x["stelle"])
    return ergebnis


def wandle(abschnitt: dict, quelle: str | None = None) -> dict:
    """Ein Rezeptabschnitt → Zeile für rezepte.jsonl."""
    text = abschnitt["text"]
    quelle = quelle or abschnitt.get("quelle")
    funde = sammle_mengen(text, quelle)
    unklar: list[dict] = []
    zutaten_roh: list[dict] = []
    for f in funde:
        if f["art"] == "unklar":
            unklar.append({"art": "menge", "original": f["original"], "grund": f["grund"]})
            continue
        name = f.get("name_fest") or lese_name(text[f["ende"]:])
        if not name:
            unklar.append({"art": "zutat_ohne_name", "original": f["original"], "grund": "name_nicht_sicher_lesbar"})
            name = "unbenannt"
        if f["spanne_bis"] is not None:
            unklar.append({"art": "spanne", "original": f["original"], "grund": "untere_grenze_uebernommen"})
        zutaten_roh.append({"name": name, "wert": f["wert"], "einheit": f["einheit"], "original": f["original"]})

    gramm = [z for z in zutaten_roh if z["einheit"] == "g"]
    if gramm:
        basis = max(gramm, key=lambda z: z["wert"])
        basis_name, basis_menge = basis["name"], basis["wert"]
    else:
        basis_name, basis_menge = "keine Basiszutat", 1.0
        unklar.append({"art": "feld", "original": "basisName", "grund": "basis_fehlt_keine_zutat_in_gramm"})
    zutaten = [
        {"name": z["name"], "prozent": z["wert"] / basis_menge, "einheit": z["einheit"]}
        for z in zutaten_roh
    ]
    summe_g = sum(z["wert"] for z in gramm)
    soll = summe_g if summe_g > 0 else basis_menge
    unklar.append({"art": "feld", "original": "sollgewichtG", "grund": "nicht_im_buch_summe_der_gramm_angaben"})
    portionen = _portionen(text)
    if portionen is None:
        portionen = 1.0
        unklar.append({"art": "feld", "original": "portionen", "grund": "nicht_im_buch_1_gesetzt"})

    fs = abschnitt.get("fundstelle", {})
    kapitel = fs.get("kapitel") or []
    rezept = {
        "name": titel_zu_name(abschnitt.get("titel", "")),
        "kategorie": "Backen" if abschnitt.get("bereich") == "backen" else "Kochen",
        "unterkategorie": _bereinige(kapitel[-1]) if kapitel else None,
        "quelle": abschnitt.get("fundstelle_text") or None,
        "basisName": basis_name,
        "basisMengeG": basis_menge,
        "sollgewichtG": soll,
        "portionen": portionen,
        "einheit": "Stk",
        "phasen": [{
            "name": "Zubereitung",
            "zutaten": zutaten,
            "schritte": [{"nr": i, "text": s} for i, s in enumerate(_satzteile(text), 1)],
        }],
        "backprotokoll": [],
        "entwicklung": None,
    }
    return {
        "abschnitt": abschnitt["id"],
        "rezept": rezept,
        "unklar": unklar,
        "mengen_original": [z["original"] for z in zutaten_roh] + [u["original"] for u in unklar if u["art"] == "menge" and u["grund"] != "vage_menge"],
    }


# --- Prüfung nach FORMAT.md ----------------------------------------------------------------------------------

def _zahl(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def pruefe_rezept_1(daten: dict) -> list[dict]:
    """Regeln aus FORMAT.md (ohne `entwicklung`, die in v1 nur durchgereicht wird). Gibt `[{pfad, meldung}]` zurück."""
    f: list[dict] = []

    def fehler(pfad, meldung):
        f.append({"pfad": pfad, "meldung": meldung})

    def text(pfad, v, nicht_leer=True):
        if not isinstance(v, str):
            fehler(pfad, "muss Text sein")
        elif nicht_leer and not v.strip():
            fehler(pfad, "darf nicht leer sein")

    def text_oder_null(pfad, v):
        if v is not None and not isinstance(v, str):
            fehler(pfad, "muss Text oder null sein")

    def pos(pfad, v):
        if not _zahl(v) or v <= 0:
            fehler(pfad, "muss eine Zahl > 0 sein")

    if daten.get("format") != "rezept/1":
        fehler("format", 'muss exakt "rezept/1" sein')
    rez = daten.get("rezepte")
    if not isinstance(rez, list) or not rez:
        fehler("rezepte", "mindestens 1 Eintrag")
        return f
    for i, r in enumerate(rez):
        p = f"rezepte[{i}]"
        for k in ("name", "kategorie", "basisName", "einheit"):
            text(f"{p}.{k}", r.get(k))
        for k in ("unterkategorie", "quelle"):
            text_oder_null(f"{p}.{k}", r.get(k))
        for k in ("basisMengeG", "sollgewichtG", "portionen"):
            pos(f"{p}.{k}", r.get(k))
        phasen = r.get("phasen")
        if not isinstance(phasen, list) or not phasen:
            fehler(f"{p}.phasen", "mindestens 1 Eintrag")
            phasen = []
        for j, ph in enumerate(phasen):
            q = f"{p}.phasen[{j}]"
            text(f"{q}.name", ph.get("name"))
            if not isinstance(ph.get("zutaten"), list):
                fehler(f"{q}.zutaten", "muss eine Liste sein")
            for k, z in enumerate(ph.get("zutaten") or []):
                text(f"{q}.zutaten[{k}].name", z.get("name"))
                pos(f"{q}.zutaten[{k}].prozent", z.get("prozent"))
                if z.get("einheit") not in ("g", "kg", "ml", "l", "stk"):
                    fehler(f"{q}.zutaten[{k}].einheit", "eine von g, kg, ml, l, stk")
            if not isinstance(ph.get("schritte"), list):
                fehler(f"{q}.schritte", "muss eine Liste sein")
            for k, s in enumerate(ph.get("schritte") or []):
                if not _zahl(s.get("nr")):
                    fehler(f"{q}.schritte[{k}].nr", "muss eine Zahl sein")
                text(f"{q}.schritte[{k}].text", s.get("text"))
        if "backprotokoll" in r and not isinstance(r["backprotokoll"], list):
            fehler(f"{p}.backprotokoll", "muss eine Liste sein")
    return f


# --- Summen: Kontrolle der Mengentreue -----------------------------------------------------------------------

def summen_nachher(rezept: dict) -> dict[str, float]:
    """Mengen je Einheit (g, ml, stk) aus dem überführten Rezept: prozent * basisMengeG."""
    s: Counter = Counter()
    for ph in rezept["phasen"]:
        for z in ph["zutaten"]:
            s[z["einheit"]] += z["prozent"] * rezept["basisMengeG"]
    return dict(s)


def summen_vorher(abschnitt: dict) -> dict[str, float]:
    """Mengen je Einheit aus den Mengen der Extraktion (LIBAR-106, `mengen`, schon metrisch umgerechnet),
    nur Grössen, die Zutatenmengen sind (Masse, Volumen); Stückzahlen zählt `stueckzahlen_vorher`."""
    s: Counter = Counter()
    tab = _tabelle()
    for m in abschnitt.get("mengen", []):
        gr = tab[m["einheit"]].groesse
        if gr in ("masse", "volumen") and m.get("metrisch_wert"):
            s[EINHEIT_AUS_GROESSE[gr]] += m["metrisch_wert"]
    return dict(s)


# --- Ablauf ---------------------------------------------------------------------------------------------------

def wandle_quelle(quelle: str, ordner: Path | None = None) -> dict:
    ordner = ordner or PROJEKT / "daten" / "roh" / quelle
    abschnitte = [json.loads(z) for z in (ordner / "abschnitte.jsonl").read_text("utf-8").splitlines() if z.strip()]
    rezeptabschnitte = [a for a in abschnitte if a["typ"] == "Rezept"]
    zeilen = [wandle(a, quelle) for a in rezeptabschnitte]
    ungueltig = []
    for z in zeilen:
        fehl = pruefe_rezept_1({"format": "rezept/1", "rezepte": [z["rezept"]]})
        if fehl:
            ungueltig.append((z["abschnitt"], fehl))
    with (ordner / "rezepte.jsonl").open("w", encoding="utf-8") as f:
        for z in zeilen:
            f.write(json.dumps(z, ensure_ascii=False) + "\n")

    menge_ges = sum(len(z["mengen_original"]) for z in zeilen)
    arten = Counter(u["grund"] for z in zeilen for u in z["unklar"] if u["art"] != "feld")
    felder = Counter(u["original"] for z in zeilen for u in z["unklar"] if u["art"] == "feld")
    unklar_mengen = sum(
        1 for z in zeilen for u in z["unklar"]
        if (u["art"] == "menge" and u["grund"] != "vage_menge") or u["art"] in ("zutat_ohne_name", "spanne")
    )
    vage = sum(1 for z in zeilen for u in z["unklar"] if u["grund"] == "vage_menge")
    ohne_name = sum(1 for z in zeilen for u in z["unklar"] if u["art"] == "zutat_ohne_name")
    bericht = {
        "quelle": quelle,
        "rezeptabschnitte": len(rezeptabschnitte),
        "rezepte_geschrieben": len(zeilen),
        "gueltig_rezept_1": len(zeilen) - len(ungueltig),
        "ungueltig": [{"abschnitt": a, "fehler": f} for a, f in ungueltig],
        "zutaten": sum(len(z["rezept"]["phasen"][0]["zutaten"]) for z in zeilen),
        "rezepte_ohne_zutat": sum(1 for z in zeilen if not z["rezept"]["phasen"][0]["zutaten"]),
        "mengenangaben_gesamt": menge_ges,
        "unklar_je_grund": dict(arten.most_common()),
        "unklar_felder_je_feld": dict(felder.most_common()),
        "rezepte_mit_unklarer_menge_oder_zutat": sum(
            1 for z in zeilen if any(u["art"] in ("menge", "zutat_ohne_name", "spanne") for u in z["unklar"])
        ),
        "zutaten_ohne_sicheren_namen": ohne_name,
        "vage_mengen_nicht_uebernommen": vage,
        "unklare_mengen_anteil_an_mengenangaben": round(unklar_mengen / menge_ges, 4) if menge_ges else 0.0,
        "rezepte_ohne_basiszutat": felder.get("basisName", 0),
    }
    (ordner / "rezepte_bericht.json").write_text(json.dumps(bericht, ensure_ascii=False, indent=2), "utf-8")
    return bericht


KOPF_STICHPROBE = "## Stichprobe Überführung `rezept/1` (LIBAR-107)"


def _fmt(x: float) -> str:
    return f"{x:.4g}".replace(".", ",") if abs(x) < 1000 else f"{x:.0f}"


def schreibe_stichprobe(zeilen: list[dict], ziel: Path, n: int = 30, saat: int = 107) -> list[dict]:
    """Hängt die zweite Tabelle (30 zufällige Rezepte, Originalmengen neben überführten Mengen) an das Prüfblatt an.
    Ein früherer Abschnitt gleichen Namens wird ersetzt, der Rest bleibt unberührt."""
    auswahl = random.Random(saat).sample(zeilen, min(n, len(zeilen)))
    auswahl.sort(key=lambda z: z["abschnitt"])

    def zelle(t: str) -> str:
        return " ".join(t.split()).replace("|", "/")

    out = [
        KOPF_STICHPROBE, "",
        f"**Auswahl:** {len(auswahl)} von {len(zeilen)} überführten Rezepten, zufällig (Saat {saat}).  ",
        "**Prüfen:** Stimmen die überführten Mengen (Zahl und Einheit nach Umrechnung) und die Zutatennamen mit den "
        "Originalmengen überein? Unklare Stellen stehen in der Spalte «Unklar». In die letzte Spalte `ok` oder `falsch` "
        "eintragen, bei `falsch` kurz warum.", "",
        "| Nr | ID | Rezept | Originalmengen | Überführt | Unklar | ok/falsch |",
        "|---|---|---|---|---|---|---|",
    ]
    for i, z in enumerate(auswahl, 1):
        r = z["rezept"]
        ueb = "; ".join(
            f"{zu['name']} {_fmt(zu['prozent'] * r['basisMengeG'])} {zu['einheit']}" for zu in r["phasen"][0]["zutaten"]
        ) or "—"
        un = "; ".join(f"{u['original']} ({u['grund']})" for u in z["unklar"] if u["art"] != "feld") or "—"
        orig = "; ".join(z["mengen_original"]) or "—"
        out.append(
            f"| {i} | {z['abschnitt']} | {zelle(r['name'])} | {zelle(orig)} | {zelle(ueb)} | {zelle(un)} |  |"
        )
    block = "\n".join(out) + "\n"
    alt = ziel.read_text("utf-8") if ziel.exists() else ""
    if KOPF_STICHPROBE in alt:
        alt = alt[: alt.index(KOPF_STICHPROBE)].rstrip("\n") + "\n"
    ziel.write_text(alt.rstrip("\n") + "\n\n" + block, "utf-8")
    return auswahl


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m kochassistent.extraktion.rezept_wandler", description=__doc__.split("\n")[0])
    ap.add_argument("quelle", help="Quellen-ID, z. B. G1")
    ap.add_argument("--stichprobe", type=Path, help="Prüfblatt, an das die Tabelle mit 30 Rezepten angehängt wird")
    args = ap.parse_args(argv)
    b = wandle_quelle(args.quelle)
    print(json.dumps(b, ensure_ascii=False, indent=2))
    if args.stichprobe:
        ordner = PROJEKT / "daten" / "roh" / args.quelle
        zeilen = [json.loads(z) for z in (ordner / "rezepte.jsonl").read_text("utf-8").splitlines()]
        schreibe_stichprobe(zeilen, args.stichprobe)
    return 0 if not b["ungueltig"] else 1


if __name__ == "__main__":
    sys.exit(main())
