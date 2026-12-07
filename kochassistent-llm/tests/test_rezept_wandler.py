"""Tests des Rezept-Wandlers (LIBAR-107). Alle Texte sind erfunden, nicht aus einem Buch."""
import json
from pathlib import Path

import pytest

from kochassistent.extraktion import einheiten
from kochassistent.extraktion.rezept_wandler import (
    lese_name, pruefe_rezept_1, schreibe_stichprobe, summen_nachher, summen_vorher, wandle,
)

ROH = Path(__file__).resolve().parents[1] / "daten" / "roh" / "G1"


def abschnitt(text, titel="3. Erfundener Kuchen.", bereich="backen", id="T-0001"):
    return {
        "id": id, "quelle": "G1", "typ": "Rezept", "bereich": bereich, "titel": titel, "text": text,
        "fundstelle": {"kapitel": ["F. Aufläufe."]}, "fundstelle_text": "Testbuch, S. 1",
        "mengen": [m.als_dict() for m in einheiten.finde_mengen(text, "G1")],
    }


def gueltig(z):
    return pruefe_rezept_1({"format": "rezept/1", "rezepte": [z["rezept"]]})


TEXT = (
    "Ein halbes Pfund Mehl, 4 Loth Butter, ¼ Maß Milch und 2 Eier werden verrührt. "
    "Dazu kommen 3 Esslöffel Zucker und etwas Salz. Man backt es eine Stunde."
)


def test_rezept_ist_gueltig_und_name_kategorie():
    z = wandle(abschnitt(TEXT))
    assert gueltig(z) == []
    r = z["rezept"]
    assert r["name"] == "Erfundener Kuchen"
    assert r["kategorie"] == "Backen" and r["unterkategorie"] == "Aufläufe"
    assert r["quelle"] == "Testbuch, S. 1"
    assert [s["nr"] for s in r["phasen"][0]["schritte"]] == [1, 2, 3]


def test_summe_der_mengen_vorher_nachher_gleich():
    a = abschnitt(TEXT)
    z = wandle(a)
    vorher, nachher = summen_vorher(a), summen_nachher(z["rezept"])
    assert vorher["g"] == pytest.approx(233.856 + 58.464, rel=1e-12)
    assert vorher["ml"] == pytest.approx(286.25 + 45.0, rel=1e-12)
    assert nachher["g"] == pytest.approx(vorher["g"], rel=1e-12)
    assert nachher["ml"] == pytest.approx(vorher["ml"], rel=1e-12)
    assert nachher["stk"] == 2


def test_basis_ist_groesste_grammzutat_und_prozent_ist_faktor():
    r = wandle(abschnitt(TEXT))["rezept"]
    assert r["basisName"] == "Mehl" and r["basisMengeG"] == pytest.approx(233.856)
    mehl = r["phasen"][0]["zutaten"][0]
    assert mehl["prozent"] == pytest.approx(1.0) and mehl["einheit"] == "g"


def test_vage_menge_wird_gemeldet_nicht_uebernommen():
    z = wandle(abschnitt(TEXT))
    assert {"art": "menge", "original": "etwas Salz", "grund": "vage_menge"} in z["unklar"]
    assert all(zu["name"] != "Salz" for zu in z["rezept"]["phasen"][0]["zutaten"])


def test_nicht_zutatenmengen_stehen_in_unklar_mit_grund():
    z = wandle(abschnitt("Für 2 Sgr. Weissbrot und 1 Pfund Zucker, 1 Zoll dick ausgerollt, bei 3 Grad Hitze."))
    gruende = {u["grund"] for u in z["unklar"] if u["art"] == "menge"}
    assert "keine_zutatenmenge:preis" in gruende and "keine_zutatenmenge:laenge" in gruende
    assert len(z["rezept"]["phasen"][0]["zutaten"]) == 1


def test_spanne_nimmt_untere_grenze_und_meldet_sie():
    a = abschnitt("4 bis 6 Loth Butter werden gerührt.")
    z = wandle(a)
    assert z["rezept"]["basisMengeG"] == pytest.approx(58.464)
    assert any(u["art"] == "spanne" for u in z["unklar"])


def test_name_nicht_lesbar_wird_markiert_nie_geraten():
    z = wandle(abschnitt("4 Loth oder für 2 Pfennige Brot, 2 Pfund Mehl."))
    namen = [x["name"] for x in z["rezept"]["phasen"][0]["zutaten"]]
    assert "unbenannt" in namen
    assert any(u["art"] == "zutat_ohne_name" for u in z["unklar"])


def test_ohne_gramm_zutat_keine_basis_geraten():
    z = wandle(abschnitt("Man nimmt ¼ Maß Milch und 2 Eier."))
    assert z["rezept"]["basisName"] == "keine Basiszutat"
    assert any(u["art"] == "feld" and u["original"] == "basisName" for u in z["unklar"])
    assert gueltig(z) == []


def test_rezept_ohne_jede_menge_bleibt_gueltig():
    z = wandle(abschnitt("Die Erbsen werden eingeweicht und weich gekocht."))
    assert gueltig(z) == [] and z["rezept"]["phasen"][0]["zutaten"] == []


def test_portionen_aus_text_sonst_markiert():
    z = wandle(abschnitt("Für 8 Personen rechnet man 2 Pfund Mehl."))
    assert z["rezept"]["portionen"] == 8
    z2 = wandle(abschnitt("2 Pfund Mehl."))
    assert z2["rezept"]["portionen"] == 1
    assert any(u["original"] == "portionen" for u in z2["unklar"])


def test_abkuerzung_trennt_keinen_schritt():
    r = wandle(abschnitt("Man nimmt für 1 Sgr. Brot. Dann wird es gebacken."))["rezept"]
    assert len(r["phasen"][0]["schritte"]) == 2


@pytest.mark.parametrize("rest, name", [
    (" mageres Rindfleisch und", "mageres Rindfleisch"),
    (" Butter, Zucker", "Butter"),
    (" von feinem Mehl.", "feinem Mehl"),
    (" oder für 2 Pfennige", None),
    (" werden gekocht", None),
])
def test_lese_name(rest, name):
    assert lese_name(rest) == name


def test_pruefung_erkennt_verstoesse():
    z = wandle(abschnitt(TEXT))["rezept"]
    kaputt = json.loads(json.dumps(z))
    kaputt["phasen"][0]["zutaten"][0]["prozent"] = 0
    kaputt["phasen"][0]["zutaten"][1]["einheit"] = "Loth"
    kaputt["name"] = " "
    pfade = {f["pfad"] for f in pruefe_rezept_1({"format": "rezept/1", "rezepte": [kaputt]})}
    assert pfade == {"rezepte[0].name", "rezepte[0].phasen[0].zutaten[0].prozent", "rezepte[0].phasen[0].zutaten[1].einheit"}
    assert pruefe_rezept_1({"format": "rezept/2", "rezepte": []})


def test_stichprobe_haengt_an_und_ersetzt_nur_den_eigenen_abschnitt(tmp_path):
    zeilen = [wandle(abschnitt(TEXT, id=f"T-{i:04d}")) for i in range(40)]
    blatt = tmp_path / "blatt.md"
    blatt.write_text("# Erste Tabelle\n\n| a |\n", "utf-8")
    auswahl = schreibe_stichprobe(zeilen, blatt)
    assert len(auswahl) == 30
    inhalt = blatt.read_text("utf-8")
    assert inhalt.startswith("# Erste Tabelle") and "ok/falsch" in inhalt
    schreibe_stichprobe(zeilen, blatt)
    assert blatt.read_text("utf-8").count("## Stichprobe Überführung") == 1
    zeilen_tab = [z for z in blatt.read_text("utf-8").splitlines() if z.startswith("| ") and "T-00" in z]
    assert len(zeilen_tab) == 30 and all(z.rstrip().endswith("|  |") for z in zeilen_tab)


@pytest.mark.skipif(not (ROH / "rezepte.jsonl").exists(), reason="Pilotdaten lokal nicht vorhanden")
def test_pilotbuch_alle_rezepte_gueltig_und_mengentreu():
    ab = {json.loads(z)["id"]: json.loads(z) for z in (ROH / "abschnitte.jsonl").read_text("utf-8").splitlines()}
    rezeptabschnitte = [a for a in ab.values() if a["typ"] == "Rezept"]
    zeilen = [json.loads(z) for z in (ROH / "rezepte.jsonl").read_text("utf-8").splitlines()]
    assert len(zeilen) == len(rezeptabschnitte) > 0
    for z in zeilen:
        assert gueltig(z) == [], z["abschnitt"]
        v, n = summen_vorher(ab[z["abschnitt"]]), summen_nachher(z["rezept"])
        for k in ("g", "ml"):
            assert n.get(k, 0) == pytest.approx(v.get(k, 0), rel=1e-9), (z["abschnitt"], k)
