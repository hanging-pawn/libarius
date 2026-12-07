"""Tests des Lehrer-Benchmarks (LIBAR-109). Alle Texte sind erfunden, nicht aus einem Buch."""
import json
from pathlib import Path

import pytest

from kochassistent.destillation import benchmark as bm
from kochassistent.destillation import stichprobe as sp

TEXT = ("Mehl und Wasser werden im Verhältnis 5 zu 3 gemischt, weil der Teig sonst zu fest wird. "
        "Der Teig ruht 30 Minuten bei 24 Grad und wird danach weich und dehnbar. " * 4)


def passage(id="T-1", status="gemeinfrei", hist=False, art="lehrbuch"):
    return {"id": id, "quelle": "TQ", "stelle": "Testbuch, S. 1", "art": art, "rechtsstatus": status, "historisch": hist,
            "typ": None, "bereich": None, "text": TEXT, "lizenz": None}


GUTES_BEISPIEL = {
    "aufgabe": "wissen", "bereich": "backen", "frage": "Wie fest wird ein Teig mit 500 g Mehl und 300 g Wasser?",
    "antwort": "Das Verhältnis von 500 zu 300 ergibt einen Teig, der nach 30 Minuten Ruhe weich und dehnbar wird, bei 24 Grad.",
    "denkweg": [{"text": "Mehl zu Wasser", "art": "eingabe"}, {"text": "Verhältnis", "art": "rechnung", "rechnung": "300 / 500 = 0.6"}],
    "beleg": {"art": "grundverhaeltnis", "aussage": "Verhältnis 5 zu 3 macht den Teig weich."},
}


class Fest:
    cloud = False

    def __init__(self, text):
        self.text, self.aufrufe = text, 0

    def antworten(self, nachrichten, passage, **_):
        self.aufrufe += 1
        return bm.Antwort(self.text, 100, 50)


def test_bewertung_gutes_beispiel():
    r = bm.bewerte_beispiel(GUTES_BEISPIEL, passage())
    assert r["schema_gueltig"] and r["rechnungen"] == 1 and r["rechenfehler"] == 0 and r["schritte_ohne_stuetze"] == 0


def test_rechenfehler_wird_erkannt():
    b = json.loads(json.dumps(GUTES_BEISPIEL))
    b["denkweg"][1]["rechnung"] = "300 / 500 = 0.9"
    r = bm.bewerte_beispiel(b, passage())
    assert r["rechenfehler"] == 1 and r["schritte_ohne_stuetze"] == 1 and "rechnung-falsch" in r["gruende"]


def test_schritt_ohne_stuetze_und_schema_fehler():
    b = json.loads(json.dumps(GUTES_BEISPIEL))
    b["denkweg"].append({"text": "weil man das so macht"})
    r = bm.bewerte_beispiel(b, passage())
    assert r["schritte_ohne_stuetze"] == 1 and not r["schema_gueltig"]
    kaputt = {k: v for k, v in GUTES_BEISPIEL.items() if k != "frage"}
    assert not bm.bewerte_beispiel(kaputt, passage())["schema_gueltig"]


def test_fremdzahl_wird_gezaehlt():
    b = json.loads(json.dumps(GUTES_BEISPIEL))
    b["antwort"] += " Backe es 77 Minuten."
    assert bm.bewerte_beispiel(b, passage())["fremdzahlen"]


def test_ausgabe_parsen():
    assert bm.werte_ausgabe('{"beispiele": []}') == (True, [])
    assert bm.werte_ausgabe("```json\n" + json.dumps({"beispiele": [GUTES_BEISPIEL]}) + "\n```")[0]
    assert bm.werte_ausgabe("kein json")[0] is False
    assert bm.werte_ausgabe('{"anderes": 1}')[0] is False


def test_lauf_schreibt_ausgaben_und_alle_kennzahlen(tmp_path, monkeypatch):
    monkeypatch.setattr(bm.stichprobe, "stichprobe_pruefsumme", lambda: "x")
    adapter = Fest(json.dumps({"beispiele": [GUTES_BEISPIEL]}))
    b = bm.lauf(adapter, "test/modell:1", [passage("T-1"), passage("T-2")], aus=tmp_path)
    assert (tmp_path / "ausgaben.jsonl").exists() and json.loads((tmp_path / "bericht.json").read_text()) == b
    for k in ("schemagueltigkeit", "rechenfehler", "schritte_ohne_stuetze", "fremdzahlen", "dauer", "tokens", "kosten"):
        assert k in b
    assert b["passagen_beantwortet"] == 2 and b["schemagueltigkeit"]["beispiele_schemagueltig_quote"] == 1.0
    assert b["rechenfehler"]["rechnungen"] == 2 and b["rechenfehler"]["falsch"] == 0
    assert b["tokens"]["je_1000_passagen_ein"] == 100000.0 and b["kosten"]["je_1000_passagen"] == 0.0
    # fortsetzbar: zweiter Lauf ruft das Modell nicht noch einmal
    bm.lauf(adapter, "test/modell:1", [passage("T-1"), passage("T-2")], aus=tmp_path)
    assert adapter.aufrufe == 2


def test_modellfehler_wird_festgehalten_und_spaeter_wiederholt(tmp_path, monkeypatch):
    monkeypatch.setattr(bm.stichprobe, "stichprobe_pruefsumme", lambda: "x")

    class Kaputt(Fest):
        def antworten(self, *a, **k):
            raise TimeoutError("zu langsam")

    b = bm.lauf(Kaputt(""), "m", [passage()], aus=tmp_path)
    assert b["passagen_fehler"] == 1 and b["passagen_beantwortet"] == 0
    ok = Fest(json.dumps({"beispiele": []}))
    assert bm.lauf(ok, "m", [passage()], aus=tmp_path)["passagen_beantwortet"] == 1 and ok.aufrufe == 1


# --- Abfluss (REQ-109) ---------------------------------------------------------------------------------

@pytest.mark.parametrize("status", ["geschuetzt", None, "unbekannt"])
@pytest.mark.parametrize("freigabe", [False, True])
def test_cloud_lehnt_geschuetzte_passagen_ab_bevor_etwas_gesendet_wird(monkeypatch, status, freigabe):
    gesendet = []
    monkeypatch.setattr(bm, "CLOUD_FREIGABE", freigabe)
    monkeypatch.setattr(bm.Cloud, "_senden", lambda self, n: gesendet.append(n))
    with pytest.raises(bm.AbflussVerboten):
        bm.Cloud("cloud-x").antworten([{"role": "user", "content": "x"}], passage(status=status))
    assert gesendet == []


def test_cloud_bleibt_gesperrt_bis_freigabe(monkeypatch):
    with pytest.raises(bm.CloudGesperrt):
        bm.Cloud("cloud-x").antworten([], passage(status="gemeinfrei"))
    gesendet = []
    monkeypatch.setattr(bm, "CLOUD_FREIGABE", True)
    monkeypatch.setattr(bm.Cloud, "_senden", lambda self, n: gesendet.append(n) or bm.Antwort("{}"))
    bm.Cloud("cloud-x").antworten([], passage(status="offen"))
    assert len(gesendet) == 1
    assert bm.CLOUD_FREIGABE is True  # nur im Test; im Modul bleibt der Wert False


def test_freigabe_im_modul_ist_aus():
    import importlib
    assert importlib.reload(bm).CLOUD_FREIGABE is False


def test_lauf_mit_cloud_haelt_geschuetzte_passage_als_abgelehnt_fest(tmp_path, monkeypatch):
    monkeypatch.setattr(bm.stichprobe, "stichprobe_pruefsumme", lambda: "x")
    monkeypatch.setattr(bm, "CLOUD_FREIGABE", True)
    monkeypatch.setattr(bm.Cloud, "_senden", lambda self, n: bm.Antwort(json.dumps({"beispiele": []})))
    b = bm.lauf(bm.Cloud("c"), "c", [passage("A", "geschuetzt"), passage("B", "gemeinfrei")], aus=tmp_path, anbieter="cloud")
    assert b["passagen_abgelehnt_rechtsstatus"] == 1 and b["passagen_beantwortet"] == 1


# --- Stichprobe ----------------------------------------------------------------------------------------

def test_stichprobe_konfig_hat_mindestens_50_ids_und_keinen_text():
    doc = json.loads((Path(__file__).resolve().parents[1] / "konfig" / "lehrer_stichprobe.json").read_text("utf-8"))
    ids = [a["id"] for a in doc["abschnitte"]]
    assert len(ids) >= 50 and len(set(ids)) == len(ids)
    assert doc["quellen"] >= 3
    assert all(set(a) <= {"id", "quelle", "art", "rechtsstatus", "typ"} for a in doc["abschnitte"])


def test_auswahl_ist_mit_gleicher_saat_gleich_und_gestreut():
    passagen = []
    for q in range(8):
        for i in range(12):
            art = ["lehrbuch", "leitfaden", "artikel", "paper"][q % 4]
            passagen.append({**passage(f"Q{q}-{i}", "offen", art=art), "quelle": f"Q{q}"})
    a, b = sp.waehle(passagen, 1), sp.waehle(passagen, 1)
    assert [p["id"] for p in a] == [p["id"] for p in b]
    assert [p["id"] for p in sp.waehle(passagen, 2)] != [p["id"] for p in a]
    assert len({p["quelle"] for p in a}) >= 3


def test_referenzentwurf_nimmt_saetze_mit_zahlen():
    ref, zs = sp.referenz_entwurf(TEXT)
    assert ref and "5" in ref and 30 in zs and 24 in zs


def test_referenzblatt_hat_eine_zeile_je_passage(tmp_path):
    ps = [passage(f"T-{i}") for i in range(5)]
    ziel = tmp_path / "Lehrer-Stichprobe.md"
    sp.schreibe_referenzblatt(ps, ziel)
    zeilen = [z for z in ziel.read_text("utf-8").splitlines() if z.startswith("| ") and "T-" in z]
    assert len(zeilen) == 5 and all(z.endswith("|  |") for z in zeilen)
    assert "ok/falsch/Korrektur" in ziel.read_text("utf-8")
