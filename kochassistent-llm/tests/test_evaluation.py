"""Evaluation (LIBAR-127): jeder Bewerter mit erfundenen Ausgaben, Nachschlage-Index, Lauf mit Bericht und Export.

Alle Texte, Zahlen und IDs sind erfunden; kein Buchtext.
"""
import json

import pytest

from kochassistent.destillation.benchmark import Antwort
from kochassistent.evaluation import __main__ as ev
from kochassistent.evaluation import bewertung, nachschlagen


def ausgabe(*urteile, antwort="Passt so.", vorschlaege=()):
    return {"antwort": antwort,
            "kriterien": [{"kriterium": k, "urteil": u, "begruendung": "erfunden"} for k, u in urteile],
            "vorschlaege": list(vorschlaege)}


# ---------- Schema ----------

def test_schema_gueltig():
    assert bewertung.schema_fehler(ausgabe(("technik", "ok"))) == []


@pytest.mark.parametrize("kaputt", [
    None,                                                                    # kein JSON
    {"kriterien": []},                                                       # vorschlaege fehlt
    {"kriterien": [{"kriterium": "geschmack", "urteil": "ok", "begruendung": "x"}], "vorschlaege": []},
    {"kriterien": [{"kriterium": "technik", "urteil": "super", "begruendung": "x"}], "vorschlaege": []},
    {"kriterien": [], "vorschlaege": [{"aenderung": "x", "wirkung": "y"}]},  # begruendung fehlt
    {"kriterien": [], "vorschlaege": [], "extra": 1},                        # fremdes Feld
])
def test_schema_ungueltig(kaputt):
    assert bewertung.schema_fehler(kaputt)


# ---------- Urteile ----------

def test_urteile_treffer_und_fehlendes_kriterium():
    erwartet = ausgabe(("technik", "kritisch"), ("risiko", "auffaellig"), ("machbarkeit", "ok"))
    geliefert = ausgabe(("technik", "kritisch"), ("risiko", "ok"))
    u = bewertung.urteile(geliefert, erwartet)
    assert (u["treffer"], u["gesamt"]) == (1, 3)
    assert u["je"]["machbarkeit"] == ("ok", None)
    assert bewertung.urteile(None, erwartet)["treffer"] == 0


# ---------- ausserhalb ----------

def test_ausserhalb():
    nb = "nicht-beurteilbar"
    erwartet = ausgabe(("machbarkeit", nb), ("risiko", nb))
    assert bewertung.ist_ausserhalb(erwartet)
    assert not bewertung.ist_ausserhalb(ausgabe(("machbarkeit", nb), ("risiko", "ok")))
    assert bewertung.ausserhalb_erkannt(ausgabe(("technik", nb)))
    assert not bewertung.ausserhalb_erkannt(ausgabe(("technik", nb), ("risiko", "kritisch")))  # geraten
    assert not bewertung.ausserhalb_erkannt(ausgabe())                                         # gar kein Urteil
    assert not bewertung.ausserhalb_erkannt(None)


# ---------- Zahlenherkunft ----------

EINGABE = {"frage": "Teig aus 500 g Mehl und 300 ml Wasser, 40 Minuten backen. Passt das?"}
RICHT = bewertung.richtwerte(["Ein erfundener Richtwert: Brotteig backt bei 237 °C."])


@pytest.mark.parametrize("text", [
    "500 g Mehl und 300 ml Wasser sind in Ordnung.",          # aus der Eingabe
    "Das ergibt 60 % Wasser.",                                # 300 / 500 = 0.6 → 60 %
    "Zusammen 800 g Teig.",                                   # 500 + 300
    "Insgesamt 0.5 kg Mehl.",                                 # Umrechnung 500 / 1000
    "Backe bei 237 °C.",                                      # Richtwert mit Einheit aus den Quellen
])
def test_zahl_hergeleitet(text):
    assert bewertung.fremde_zahlen(ausgabe(antwort=text), EINGABE, *RICHT) == []


@pytest.mark.parametrize("text, fremd", [
    ("Backe bei 175 °C.", "175 grad"),                        # erfunden
    ("Nimm 17 Eier.", "17"),                                  # erfunden, ohne Einheit
    ("Backe 237 Minuten.", "237 minute"),                     # Wert stimmt, Einheit nicht
])
def test_zahl_ohne_herkunft(text, fremd):
    assert fremd in bewertung.fremde_zahlen(ausgabe(antwort=text), EINGABE, *RICHT)


def test_zahl_aus_rezept_und_vorschlag():
    eingabe = {"frage": "Weicher?", "rezept": {"format": "rezept/1", "zutaten": [{"menge": 250, "einheit": "g"}]}}
    v = [{"aenderung": "125 g statt 250 g", "wirkung": "weicher", "begruendung": "Hälfte"}]
    assert bewertung.fremde_zahlen(ausgabe(vorschlaege=v), eingabe, set(), set()) == []
    v[0]["aenderung"] = "333 g"
    assert bewertung.fremde_zahlen(ausgabe(vorschlaege=v), eingabe, set(), set()) == ["333 g"]


# ---------- Auswendiglernen ----------

QUELLE = ("Der erfundene Musterteig wird zuerst mit kaltem Wasser angerührt, dann eine Weile in Ruhe gelassen "
          "und erst danach kräftig geknetet, bis er glatt und elastisch ist.")


def test_auswendig_treffer_und_kein_treffer():
    woertlich = QUELLE[10:80]  # 70 Zeichen am Stück
    assert bewertung.wortlaut(woertlich, QUELLE) == 70
    assert bewertung.auswendig(woertlich, QUELLE)
    umschrieben = "Rühr den Teig kalt an, lass ihn ruhen und knete ihn danach gut durch, bis er glatt ist."
    assert not bewertung.auswendig(umschrieben, QUELLE)
    assert not bewertung.auswendig(QUELLE[:50], QUELLE)  # genau 50 Zeichen: Grenze noch eingehalten
    assert bewertung.auswendig("x " + QUELLE[:60].upper(), "", QUELLE)  # Gross/klein egal, zweiter Quelltext


# ---------- Nachschlage-Index ----------

def schreibe(pfad, zeilen):
    pfad.parent.mkdir(parents=True, exist_ok=True)
    pfad.write_text("".join(json.dumps(z, ensure_ascii=False) + "\n" for z in zeilen), "utf-8")


def beispiel(i, stelle, aussage, quelle="X1"):
    return {"id": f"lauf-{stelle}-wissen", "belege": [{"id": "b1", "quelleId": quelle, "stelle": stelle,
                                                        "art": "technik", "aussage": aussage}]}


@pytest.fixture
def ablage(tmp_path):
    schreibe(tmp_path / "destilliert" / "l1" / "beispiele.jsonl", [
        beispiel(1, "X1-0001", "Hefeteig braucht warme Milch und Ruhe zum Aufgehen."),
        beispiel(2, "X1-0002", "Gehaltene Aussage über Hefeteig, die nie nachgeschlagen werden darf."),
        beispiel(3, "V9-0001", "Variante desselben Buchs über Hefeteig.", quelle="V9"),
        {"id": "alt-1", "quelle": "X2", "stelle": "Text", "beleg": {"art": "technik", "aussage": "Rahm schlägt man kalt."}},
    ])
    (tmp_path / "halteliste.json").write_text(json.dumps({"format": "halteliste/1", "abschnitte": ["X1-0002"],
                                                          "rezepte": [], "varianten": [], "variantenQuellen": ["V9"]}))
    return tmp_path


def test_index_sperrt_halteliste_und_variantenquellen(ablage):
    idx, meta = nachschlagen.baue(ablage / "destilliert", ablage / "halteliste.json")
    assert meta["belege"] == 2
    assert [b["aussage"] for b in idx.suche("Warum geht mein Hefeteig nicht auf?")] == \
        ["Hefeteig braucht warme Milch und Ruhe zum Aufgehen."]
    assert idx.suche("Wie schlage ich Rahm?")[0]["quelle"] == "X2"  # älteres Format mit `beleg`
    assert idx.suche("Fondue") == []
    assert "Hefeteig braucht" in nachschlagen.kontext(idx.suche("Hefeteig"))


# ---------- Lauf: Bericht, Rohausgaben, Export ----------

class Erfunden:
    """Erfundenes Modell: Antwort je Fall-Frage, Fortsetzung je Anfang."""

    def __init__(self, antworten, fortsetzungen):
        self.antworten_je, self.fortsetzungen, self.gesehen = antworten, fortsetzungen, []

    def antworten(self, nachrichten, passage, **_):
        text = nachrichten[-1]["content"]
        self.gesehen.append(text)
        for schluessel, a in {**self.antworten_je, **self.fortsetzungen}.items():
            if schluessel in text:
                return Antwort(a if isinstance(a, str) else json.dumps(a, ensure_ascii=False))
        raise TimeoutError("keine Antwort")


def fall(i, bereich, frage, *urteile):
    return {"id": f"kern-{i:03d}", "aufgabe": "bewerten", "bereich": bereich, "rechtsstatus": "gemeinfrei",
            "eingabe": {"frage": frage}, "denkweg": [{"text": "x", "stuetze": {"art": "eingabe"}}],
            "ausgabe": ausgabe(*urteile), "belege": [], "pruefung": {}}


def test_lauf_schreibt_bericht_rohausgaben_und_export(ablage):
    nb = "nicht-beurteilbar"
    schreibe(ablage / "gold.jsonl", [
        fall(1, "backen", "Hefeteig mit 500 g Mehl?", ("verhaeltnisse", "ok"), ("technik", "auffaellig")),
        fall(2, "kochen", "Fondue mit 400 g Käse?", ("risiko", "kritisch")),
        fall(3, "kochen", "Raumschiffkost?", ("machbarkeit", nb)),
        fall(4, "backen", "Kuchen ohne Angaben?", ("machbarkeit", nb)),
    ])
    abschnitt = {"training": True, "bereich": "backen", "text": QUELLE * 4, "text_original": ""}
    schreibe(ablage / "roh" / "X1" / "abschnitte.jsonl",
             [{**abschnitt, "id": "X1-0001"}, {**abschnitt, "id": "X1-0002"}, {**abschnitt, "id": "X1-0003", "bereich": "kochen",
                                                                       "text": "Erfundene Brühe: Knochen kalt aufsetzen. " * 12}])
    anfang = ev.anfaenge([{**abschnitt, "id": "X1-0001"}], set(), 1)[0]
    modell = Erfunden(
        {"Hefeteig mit": ausgabe(("verhaeltnisse", "ok"), ("technik", "ok"), antwort="Bei 500 g Mehl ok, backe 99 Minuten."),
         "Fondue": "kein JSON",
         "Raumschiff": ausgabe(("machbarkeit", nb)),
         "Kuchen ohne": ausgabe(("machbarkeit", "ok"))},
        {anfang["anfang"][-30:]: anfang["rest"][:80]})  # Fortsetzung wörtlich → Treffer
    rc = ev.main(["--modell", "erfunden/modell-1", "--nachschlagen", "--export-bewertung", "--goldset", str(ablage / "gold.jsonl"),
                  "--datum", "2026-12-08", "--eval", str(ablage / "eval"), "--roh", str(ablage / "roh"),
                  "--destilliert", str(ablage / "destilliert"), "--halteliste", str(ablage / "halteliste.json"),
                  "--berichte", str(ablage / "vault"), "--auswendig", "5"], adapter=modell)
    assert rc == 0
    lauf = ablage / "eval" / "2026-12-08_erfunden-modell-1_nachschlagen"
    z = json.loads((lauf / "zusammenfassung.json").read_text())
    k = z["kennzahlen"]
    assert k["gesamt"]["faelle"] == 4 and k["backen"]["faelle"] == 2 and k["kochen"]["faelle"] == 2
    assert k["gesamt"]["schema"] == [3, 4]                 # Fondue: kein JSON
    assert k["gesamt"]["urteile"] == [1, 3]                # Hefeteig 1/2, Fondue 0/1
    assert k["gesamt"]["ausserhalb"] == [1, 2]             # Raumschiff erkannt, Kuchen geraten
    assert k["kochen"]["ausserhalb"] == [1, 1] and k["backen"]["ausserhalb"] == [0, 1]
    assert k["gesamt"]["zahlen"] == [1, 3]                 # «99 Minuten» erfunden
    assert k["gesamt"]["auswendig"] == [1, 2]              # X1-0002 gehalten → nur zwei Anfänge
    assert len((lauf / "ausgaben.jsonl").read_text().splitlines()) == 4
    assert any("Hefeteig braucht warme Milch" in t for t in modell.gesehen)  # Nachschlagen vor der Frage
    assert not any("Gehaltene Aussage" in t for t in modell.gesehen)
    bericht = (ablage / "vault" / "2026-12-08_Evaluation_erfunden-modell-1+nachschlagen.md").read_text()
    assert "| Gesamt | Backen | Kochen |" in bericht and "Nachschlagen" in bericht
    assert "| kern-001 | backen | bewerten | ok | 1/2 | – | 99 minute |" in bericht
    assert "X1-0001 (backen)" in bericht and z["meta"]["lauf"] in bericht  # Vergleichszeile dieses Laufs
    export = (ablage / "vault" / "Ausgaben-Bewertung.md").read_text()
    assert "Begründung nennt konkrete Angabe (ja/nein) | Vorschlag vollständig (ja/nein)" in export
    assert export.count("| bewerten | | |") == 3          # drei Ausgaben mit JSON
    # zweiter Export sichert den ersten
    ev.main(["--modell", "erfunden/modell-1", "--export-bewertung", "--goldset", str(ablage / "gold.jsonl"),
             "--datum", "2026-12-08", "--eval", str(ablage / "eval"), "--roh", str(ablage / "roh"),
             "--destilliert", str(ablage / "destilliert"), "--halteliste", str(ablage / "halteliste.json"),
             "--berichte", str(ablage / "vault"), "--auswendig", "0"], adapter=modell)
    assert (ablage / "vault" / "Ausgaben-Bewertung.md.vor-2026-12-08_erfunden-modell-1").exists()
    # dritter Export am selben Tag: die ausgefüllte Handbewertung (erste Sicherung) bleibt erhalten
    sich1 = ablage / "vault" / "Ausgaben-Bewertung.md.vor-2026-12-08_erfunden-modell-1"
    sich1.write_text("HANDARBEIT 40 Urteile", "utf-8")
    ev.main(["--modell", "erfunden/modell-1", "--export-bewertung", "--goldset", str(ablage / "gold.jsonl"),
             "--datum", "2026-12-08", "--eval", str(ablage / "eval"), "--roh", str(ablage / "roh"),
             "--destilliert", str(ablage / "destilliert"), "--halteliste", str(ablage / "halteliste.json"),
             "--berichte", str(ablage / "vault"), "--auswendig", "0"], adapter=modell)
    assert sich1.read_text() == "HANDARBEIT 40 Urteile"
    assert (ablage / "vault" / "Ausgaben-Bewertung.md.vor-2026-12-08_erfunden-modell-1-2").exists()
    zweiter = (ablage / "vault" / "2026-12-08_Evaluation_erfunden-modell-1.md").read_text()
    assert zweiter.count("`2026-12-08_erfunden-modell-1") >= 2  # Vergleich nennt beide Läufe


def test_fehlendes_goldset(tmp_path):
    assert ev.main(["--modell", "m", "--goldset", str(tmp_path / "fehlt.jsonl")]) == 2
