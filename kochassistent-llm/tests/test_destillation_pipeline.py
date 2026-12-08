"""Destillations-Pipeline (LIBAR-113): vier Prüfungen, Laufprotokoll, Abfluss-Sperre. Alle Texte erfunden."""
import copy
import json

import pytest

from kochassistent.destillation import benchmark, pipeline, pruefungen

ABSCHNITT = {
    "id": "X1-0001", "quelle": "X1", "bereich": "backen", "training": True, "typ": "Rezept",
    "fundstelle_text": "Erfundenes Backbuch, S. 1",
    "text": "Zum Hefezopf nimmt man 500 g Mehl, 300 g Milch und 10 g Salz. Den Zopf 35 Minuten bei 200 Grad backen. "
            "Reisst der Zopf beim Backen auf, war die Gare zu kurz; man lässt ihn länger gehen, bis er sichtlich "
            "aufgegangen ist.",
    "mengen": [],
}
REGISTER = {"X1": {"titel": "Erfundenes Backbuch", "kurz": "Backbuch", "rechtsstatus": "gemeinfrei"},
            "X2": {"titel": "Erfundenes modernes Buch", "rechtsstatus": "geschuetzt"}}
ABSCHNITTE = {"X1": {"X1-0001": ABSCHNITT}}


def entwurf_fehlerbild():
    return {
        "eingabe": {"frage": "Mein Hefezopf reisst im Ofen an der Seite auf. Woran liegt das?"},
        "denkweg": [{"text": "Aufreissen beim Backen deutet auf eine zu kurze Gare.", "stuetze": {"art": "beleg", "belegId": "b1"}},
                    {"text": "Milch im Verhältnis zum Mehl: 300 g auf 500 g.", "stuetze": {"art": "rechnung", "rechnung": "300 / 500 = 0.6"}}],
        "ausgabe": {"antwort": "Der Teig ist zu früh in den Ofen gekommen. Lass ihn länger gehen, bis er deutlich "
                               "grösser ist, und backe ihn dann 35 Minuten bei 200 Grad.",
                    "kriterien": [],
                    "vorschlaege": [{"aenderung": "Den Zopf länger gehen lassen, bis er sichtlich grösser ist.",
                                     "wirkung": "Die Kruste bleibt geschlossen.",
                                     "begruendung": "Die Gare war zu kurz."}]},
        "belege": [{"id": "b1", "art": "fehlerbild", "aussage": "Zu kurze Gare lässt den Zopf beim Backen aufreissen."}],
    }


def beispiel(**aenderung):
    b = pipeline.baue_beispiel(entwurf_fehlerbild(), "fehlerbild", ABSCHNITT, REGISTER["X1"], "test")
    b.update(aenderung)
    return b


def pruefe(b):
    return pruefungen.pruefe_alle(b, ABSCHNITT, REGISTER, ABSCHNITTE)


def test_gutes_beispiel_besteht_alle_vier():
    b = beispiel()
    g = pruefe(b)
    assert g == {"quellen": [], "loesung": [], "denkweg": [], "schema": []}
    assert b["pruefung"] == {"loesungAusQuelle": True, "rechnungenGeprueft": True, "status": "automatisch"}
    assert b["belege"][0]["quelleId"] == "X1" and b["belege"][0]["stelle"].startswith("X1-0001")


# ---------- Prüfung 1: Quellen ----------

@pytest.mark.parametrize("belege, grund", [
    ([], "quellen:kein-beleg"),
    ([{"id": "b1", "quelleId": "Z9", "stelle": "X1-0001", "art": "fehlerbild", "aussage": "x"}], "quellen:quelle-nicht-im-register"),
    ([{"id": "b1", "quelleId": "X1", "stelle": "X1-9999", "art": "fehlerbild", "aussage": "x"}], "quellen:stelle-unbekannt"),
    ([{"id": "b1", "quelleId": "X1", "stelle": "X1-0001", "art": "fehlerbild",
       "aussage": "Reisst der Zopf beim Backen auf, war die Gare zu kurz; man lässt ihn länger gehen."}], "quellen:wortlaut-aussage"),
])
def test_quellen_verwirft(belege, grund):
    b = beispiel(belege=belege)
    g = pruefe(b)
    assert any(x.startswith(grund) for x in g["quellen"]), g
    assert b["pruefung"]["status"] == "verworfen"


def test_quellen_wortlaut_genau_50_erlaubt_51_nicht():
    satz = ABSCHNITT["text"]
    b50 = beispiel(); b50["belege"][0]["aussage"] = "Kurz:" + satz[:50] + "|"
    b51 = beispiel(); b51["belege"][0]["aussage"] = "Kurz:" + satz[:51] + "|"
    assert pruefungen.pruefe_quellen(b50, REGISTER, ABSCHNITTE) == []
    assert pruefungen.pruefe_quellen(b51, REGISTER, ABSCHNITTE) == ["quellen:wortlaut-aussage:51"]


# ---------- Prüfung 2: echte Lösung ----------

def test_loesung_falsche_temperatur_verworfen_nicht_angepasst():
    b = beispiel()
    b["ausgabe"]["antwort"] = "Lass ihn länger gehen und backe ihn 35 Minuten bei 220 Grad."
    vorher = copy.deepcopy(b["ausgabe"])
    g = pruefe(b)
    assert "loesung:wert:220 grad" in g["loesung"]
    assert b["pruefung"]["loesungAusQuelle"] is False and b["pruefung"]["status"] == "verworfen"
    assert b["ausgabe"] == vorher  # nie angepasst (REQ-013)


def test_loesung_falsche_einheit_bei_zeit():
    b = beispiel()
    b["ausgabe"]["antwort"] = "Lass ihn länger gehen und backe ihn 35 Stunden bei 200 Grad."
    assert "loesung:einheit:35 stunde" in pruefe(b)["loesung"]


def test_loesung_menge_aus_rechnung_erlaubt():
    b = beispiel()
    b["ausgabe"]["antwort"] = "Die Milch macht 60 Prozent des Mehls aus. Lass den Zopf länger gehen."
    assert pruefe(b)["loesung"] == []


def test_loesung_ursache_und_abhilfe_nicht_in_quelle():
    b = beispiel()
    b["ausgabe"]["vorschlaege"] = [{"aenderung": "Eine Schale Wasser in den Ofen stellen.", "wirkung": "Weniger Risse.",
                                    "begruendung": "Trockene Ofenluft."}]
    g = pruefe(b)["loesung"]
    assert "loesung:abhilfe-nicht-in-quelle" in g and "loesung:ursache-nicht-in-quelle" in g


# ---------- Prüfung 3: Denkweg ----------

def test_denkweg_schritt_ohne_stuetze():
    b = beispiel()
    del b["denkweg"][0]["stuetze"]
    g = pruefe(b)
    assert "denkweg:schritt-1-ohne-stuetze" in g["denkweg"]
    assert b["pruefung"]["rechnungenGeprueft"] is False and b["pruefung"]["status"] == "verworfen"


def test_denkweg_falsche_rechnung():
    b = beispiel()
    b["denkweg"][1]["stuetze"]["rechnung"] = "300 / 500 = 0.7"
    assert "denkweg:schritt-2-rechnung-falsch" in pruefe(b)["denkweg"]


def test_denkweg_unbekannter_beleg():
    b = beispiel()
    b["denkweg"][0]["stuetze"]["belegId"] = "b7"
    assert "denkweg:schritt-1-beleg-unbekannt" in pruefe(b)["denkweg"]


# ---------- Prüfung 4: Schema ----------

def test_schema_verwirft_ungueltiges_beispiel():
    b = beispiel()
    b["ausgabe"]["vorschlaege"][0]["extra"] = "nicht erlaubt"
    b["bereich"] = "grillen"
    g = pruefe(b)
    assert g["quellen"] == [] and g["loesung"] == [] and g["denkweg"] == []
    assert any(x.startswith("schema:bereich:enum") for x in g["schema"])
    assert any("additionalProperties" in x for x in g["schema"])
    assert b["pruefung"]["status"] == "verworfen"


# ---------- Einheiten ----------

def test_werte_mit_einheit_heute_und_historisch():
    assert pruefungen.werte_mit_einheit("20 Minuten bei 180 °C, Sechs Loth Zucker, 1,5 l Milch") == {
        (20.0, "minute"), (180.0, "grad"), (6.0, "loth"), (1.5, "l")}


# ---------- Lauf mit erfundenem Lehrer ----------

class FalscherLehrer:
    cloud = False

    def __init__(self, antwort: dict):
        self.antwort, self.aufrufe = antwort, 0

    def antworten(self, nachrichten, passage, **_):
        self.aufrufe += 1
        return benchmark.Antwort(json.dumps(self.antwort, ensure_ascii=False), 100, 200)


@pytest.fixture
def ablage(tmp_path):
    reg = tmp_path / "quellen.json"
    reg.write_text(json.dumps({"quellen": REGISTER}), "utf-8")
    for q in ("X1", "X2"):
        (tmp_path / "roh" / q).mkdir(parents=True)
        zeilen = [{**ABSCHNITT, "id": f"{q}-{i:04d}", "quelle": q} for i in range(1, 4)]
        zeilen.append({**ABSCHNITT, "id": f"{q}-0099", "quelle": q, "training": False})
        (tmp_path / "roh" / q / "abschnitte.jsonl").write_text("\n".join(json.dumps(z) for z in zeilen), "utf-8")
    return tmp_path


def test_lauf_schreibt_beispiele_und_protokoll(ablage):
    schlecht = entwurf_fehlerbild()
    schlecht["denkweg"][1]["stuetze"]["rechnung"] = "300 / 500 = 0.9"
    lehrer = FalscherLehrer({"fehlerbild": entwurf_fehlerbild(), "aendern": schlecht, "bewerten": None, "wissen": None})
    p = pipeline.lauf("X1", 20, lehrer, "falsch", "lmstudio", "t1", register_pfad=ablage / "quellen.json",
                      roh=ablage / "roh", ziel=ablage / "destilliert")
    aus = ablage / "destilliert" / "t1"
    gespeichert = json.loads((aus / "protokoll.json").read_text("utf-8"))
    assert gespeichert == p
    assert p["modell"] == "falsch" and p["quellen"][0]["id"] == "X1"
    assert p["abschnitte"]["ausgewaehlt"] == 3 and lehrer.aufrufe == 3  # training: false bleibt draussen
    z = p["beispiele"]
    assert z["erzeugt"] == 6 and z["behalten"] == 3 and z["verworfen"] == 3
    assert z["verworfen_je_pruefung"] == {"quellen": 0, "loesung": 0, "denkweg": 3, "schema": 0}
    assert z["je_aufgabe"]["aendern"]["verworfen"] == 3 and z["je_aufgabe"]["fehlerbild"]["behalten"] == 3
    gut = [json.loads(x) for x in (aus / "beispiele.jsonl").read_text("utf-8").splitlines()]
    weg = [json.loads(x) for x in (aus / "verworfen.jsonl").read_text("utf-8").splitlines()]
    assert len(gut) == 3 and all(b["pruefung"]["loesungAusQuelle"] for b in gut)
    assert len(weg) == 3 and all(b["gruende"]["denkweg"] for b in weg)


def test_falsch_getypte_lehrerausgabe_verwirft_beispiel_lauf_geht_weiter(ablage):
    a = entwurf_fehlerbild()
    a["denkweg"][0]["stuetze"]["belegId"] = ["b1", "b2"]
    b = entwurf_fehlerbild()
    b["ausgabe"]["vorschlaege"][0]["aenderung"] = ["mehr Wasser"]
    for entwurf in (a, b):
        g = pruefe(pipeline.baue_beispiel(entwurf, "fehlerbild", ABSCHNITT, REGISTER["X1"], "t"))
        assert any(g.values())
    lehrer = FalscherLehrer({"fehlerbild": a, "aendern": b, "bewerten": None, "wissen": None})
    p = pipeline.lauf("X1", 20, lehrer, "falsch", "lmstudio", "t2", register_pfad=ablage / "quellen.json",
                      roh=ablage / "roh", ziel=ablage / "destilliert")
    assert (ablage / "destilliert" / "t2" / "protokoll.json").exists()
    assert p["beispiele"]["erzeugt"] == 6 and p["beispiele"]["verworfen"] == 6


def test_nicht_iterierbares_kriterienfeld_und_listen_belegid_verwerfen_statt_abbrechen():
    for aendere in (lambda e: e["ausgabe"].update(kriterien=True),
                    lambda e: e["belege"][0].update(id=["b1"]),
                    lambda e: e["denkweg"][0]["stuetze"].update(belegId={"x": 1})):
        e = entwurf_fehlerbild()
        aendere(e)
        g = pruefe(pipeline.baue_beispiel(e, "fehlerbild", ABSCHNITT, REGISTER["X1"], "t"))
        assert any(g.values())


def test_limit_begrenzt_abschnitte(ablage):
    lehrer = FalscherLehrer({})
    p = pipeline.lauf("X1", 2, lehrer, "m", "lmstudio", "t2", register_pfad=ablage / "quellen.json",
                      roh=ablage / "roh", ziel=ablage / "destilliert")
    assert p["abschnitte"]["ausgewaehlt"] == 2 and p["abschnitte"]["ohne_beispiel"] == 2


class CloudLehrer(FalscherLehrer):
    cloud = True


def test_cloud_lehrer_lehnt_geschuetzte_quelle_ab(ablage):
    lehrer = CloudLehrer({"fehlerbild": entwurf_fehlerbild()})
    with pytest.raises(pipeline.AbflussVerboten):
        pipeline.lauf("X2", 20, lehrer, "wolke", "cloud", "t3", register_pfad=ablage / "quellen.json",
                      roh=ablage / "roh", ziel=ablage / "destilliert")
    assert lehrer.aufrufe == 0 and not (ablage / "destilliert" / "t3").exists()


def test_cloud_lehrer_darf_gemeinfreie_quelle(ablage):
    lehrer = CloudLehrer({"fehlerbild": entwurf_fehlerbild()})
    p = pipeline.lauf("X1", 1, lehrer, "wolke", "cloud", "t4", register_pfad=ablage / "quellen.json",
                      roh=ablage / "roh", ziel=ablage / "destilliert")
    assert lehrer.aufrufe == 1 and p["beispiele"]["behalten"] == 1


def test_cli_cloud_geschuetzt_exit_3(ablage, monkeypatch, capsys):
    monkeypatch.setattr(pipeline, "REGISTER", ablage / "quellen.json")
    monkeypatch.setattr(pipeline, "ROH", ablage / "roh")
    monkeypatch.setattr(pipeline, "DESTILLIERT", ablage / "destilliert")
    assert pipeline.main(["--quelle", "X2", "--anbieter", "cloud", "--modell", "wolke"]) == 3
    assert "REQ-109" in capsys.readouterr().err
