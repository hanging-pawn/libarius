"""Halteliste, Überschneidungsprüfung und Goldset-Prüfung (LIBAR-114). Alle Texte und IDs erfunden."""
import copy
import json

import pytest

from kochassistent.destillation import pipeline
from kochassistent.evaluation import goldset, halteliste, ueberschneidung
from test_destillation_pipeline import ABSCHNITT, REGISTER, FalscherLehrer, entwurf_fehlerbild  # noqa: F401


def schreibe(pfad, zeilen):
    pfad.parent.mkdir(parents=True, exist_ok=True)
    pfad.write_text("".join(json.dumps(z, ensure_ascii=False) + "\n" for z in zeilen), "utf-8")


@pytest.fixture
def ablage(tmp_path):
    (tmp_path / "quellen.json").write_text(json.dumps({"quellen": REGISTER}), "utf-8")
    zeilen = [{**ABSCHNITT, "id": f"X1-{i:04d}"} for i in range(1, 6)]
    schreibe(tmp_path / "roh" / "X1" / "abschnitte.jsonl", zeilen)
    return tmp_path


def halte(pfad, ids, **mehr):
    pfad.parent.mkdir(parents=True, exist_ok=True)
    pfad.write_text(json.dumps({"format": "halteliste/1", "quelle": "X1", "abschnitte": ids, "rezepte": [], "varianten": [], **mehr}), "utf-8")
    return pfad


# ---------- Destillation überspringt die Halteliste ----------

def test_destillation_ueberspringt_halteliste(ablage):
    h = halte(ablage / "halteliste.json", ["X1-0002", "X1-0004"])
    lehrer = FalscherLehrer({"fehlerbild": entwurf_fehlerbild()})
    p = pipeline.lauf("X1", None, lehrer, "m", "lmstudio", "h1", register_pfad=ablage / "quellen.json",
                      roh=ablage / "roh", ziel=ablage / "destilliert", halteliste=h)
    assert p["abschnitte"]["ids"] == ["X1-0001", "X1-0003", "X1-0005"] or sorted(p["abschnitte"]["ids"]) == ["X1-0001", "X1-0003", "X1-0005"]
    assert lehrer.aufrufe == 3
    assert p["halteliste"] == {"ids": 2, "uebersprungen": 2}
    gut = [json.loads(x) for x in (ablage / "destilliert" / "h1" / "beispiele.jsonl").read_text("utf-8").splitlines()]
    assert gut and not any(b["id"].split("-")[1] + "-" + b["id"].split("-")[2] in ("X1-0002", "X1-0004") for b in gut)


def test_waehle_uebergeht_gehaltene_auch_mit_limit():
    abschnitte = [{**ABSCHNITT, "id": f"X1-{i:04d}"} for i in range(1, 11)]
    gehalten = {"X1-0001", "X1-0002", "X1-0003"}
    for seed in range(5):
        ids = {a["id"] for a in pipeline.waehle(abschnitte, 10, seed, gehalten)}
        assert ids == {f"X1-{i:04d}" for i in range(4, 11)}
        assert not ids & gehalten


def test_rezept_und_variante_auf_der_liste_werden_uebersprungen(ablage):
    h = halte(ablage / "halteliste.json", [], rezepte=["X1-0001"], varianten=["X1-0003"])
    p = pipeline.lauf("X1", None, FalscherLehrer({}), "m", "lmstudio", "h2", register_pfad=ablage / "quellen.json",
                      roh=ablage / "roh", ziel=ablage / "destilliert", halteliste=h)
    assert sorted(p["abschnitte"]["ids"]) == ["X1-0002", "X1-0004", "X1-0005"]


def test_fehlende_halteliste_warnt(ablage, capsys):
    pipeline.lauf("X1", 1, FalscherLehrer({}), "m", "lmstudio", "h3", register_pfad=ablage / "quellen.json",
                  roh=ablage / "roh", ziel=ablage / "destilliert", halteliste=ablage / "gibtsnicht.json")
    assert "keine Halteliste" in capsys.readouterr().err


def test_halteliste_format_wird_geprueft(tmp_path):
    (tmp_path / "h.json").write_text(json.dumps({"format": "x/9"}), "utf-8")
    with pytest.raises(ValueError):
        halteliste.lade(tmp_path / "h.json")


def test_vorschlag_ist_deterministisch_und_haelt_ausschluss_fern(ablage):
    a = halteliste.vorschlag("X1", 3, 7, {"X1-0001"}, ablage / "roh")
    assert a == halteliste.vorschlag("X1", 3, 7, {"X1-0001"}, ablage / "roh")
    assert "X1-0001" not in a and len(a) <= 3


# ---------- Überschneidung ----------

def beispiel_mit(abschnitt, lauf="L"):
    return {"id": f"{lauf}-{abschnitt}-fehlerbild", "belege": [{"id": "b1", "stelle": f"{abschnitt} · Erfundenes Buch, S. 1"}]}


def gold_fall(abschnitt, nr=1):
    return {"id": f"kern-{nr:03d}", "belege": [{"id": "b1", "stelle": f"{abschnitt} · Erfundenes Buch, S. 2"}]}


def aufbau(tmp_path, training, gold, gehalten):
    schreibe(tmp_path / "destilliert" / "lauf1" / "beispiele.jsonl", [beispiel_mit(i) for i in training])
    schreibe(tmp_path / "goldset" / "kern.jsonl", [gold_fall(i, n) for n, i in enumerate(gold, 1)])
    return ["--training", str(tmp_path / "destilliert"), "--goldset", str(tmp_path / "goldset"),
            "--halteliste", str(halte(tmp_path / "halteliste.json", gehalten))]


def test_ueberschneidung_exit_0_ohne_gemeinsame_id(tmp_path, capsys):
    argv = aufbau(tmp_path, ["X1-0001", "X1-0002"], ["X1-0010", "X1-0011"], ["X1-0010", "X1-0011", "X1-0012"])
    assert ueberschneidung.main(argv) == 0
    assert "ok" in capsys.readouterr().out


def test_ueberschneidung_exit_1_bei_gemeinsamer_id_im_goldset(tmp_path, capsys):
    argv = aufbau(tmp_path, ["X1-0001", "X1-0010"], ["X1-0010"], ["X1-0010"])
    assert ueberschneidung.main(argv) == 1
    assert "X1-0010" in capsys.readouterr().err


def test_ueberschneidung_exit_1_wenn_nur_die_halteliste_trifft(tmp_path, capsys):
    argv = aufbau(tmp_path, ["X1-0001", "X1-0012"], ["X1-0010"], ["X1-0010", "X1-0012"])
    assert ueberschneidung.main(argv) == 1
    assert "X1-0012" in capsys.readouterr().err


def test_ueberschneidung_exit_1_wenn_goldset_nicht_gehaltene_id_nennt(tmp_path, capsys):
    argv = aufbau(tmp_path, ["X1-0001"], ["X1-0010", "X1-0099"], ["X1-0010"])
    assert ueberschneidung.main(argv) == 1
    assert "X1-0099" in capsys.readouterr().err


def test_ueberschneidung_erkennt_id_in_stueck_abschnitt_und_beispiel_id(tmp_path):
    schreibe(tmp_path / "destilliert" / "l" / "beispiele.jsonl",
             [{"stueck": "X1-0001"}, {"abschnitt": "X1-0002"}, {"id": "lauf-1-X1-0003-wissen"}])
    assert ueberschneidung.ids_im_training(tmp_path / "destilliert") == {"X1-0001", "X1-0002", "X1-0003"}


def test_ueberschneidung_exit_2_ohne_goldset(tmp_path):
    assert ueberschneidung.main(["--goldset", str(tmp_path / "leer"), "--halteliste", str(halte(tmp_path / "h.json", []))]) == 2


def test_variantenquelle_im_training_ist_hinweis_streng_ist_fehler(tmp_path, capsys):
    argv = aufbau(tmp_path, ["X1-0001"], ["X1-0010"], ["X1-0010"])
    argv[-1] = str(halte(tmp_path / "halteliste.json", ["X1-0010"], variantenQuellen=["V1"]))
    schreibe(tmp_path / "destilliert" / "lauf2" / "beispiele.jsonl", [{"id": "a-b", "quelle": "V1"}])
    assert ueberschneidung.main(argv) == 0
    assert "V1 1 Beispiele" in capsys.readouterr().err
    assert ueberschneidung.main(argv + ["--streng"]) == 1


# ---------- Goldset ----------

def fall(nr, aufgabe="bewerten", bereich="kochen", urteile=("ok",) * 5):
    kr = ["machbarkeit", "effizienz", "verhaeltnisse", "technik", "risiko"]
    return {"id": f"kern-{nr:03d}", "aufgabe": aufgabe, "bereich": bereich, "rechtsstatus": "gemeinfrei",
            "eingabe": {"frage": "Frage?"}, "denkweg": [{"text": "Schritt", "stuetze": {"art": "eingabe"}}],
            "ausgabe": {"antwort": "A", "kriterien": [{"kriterium": k, "urteil": u, "begruendung": "b"} for k, u in zip(kr, urteile)],
                        "vorschlaege": []},
            "belege": [{"id": "b1", "quelleId": "X1", "stelle": f"X1-{nr:04d}", "art": "rezept", "aussage": "a"}],
            "pruefung": {"loesungAusQuelle": True, "rechnungenGeprueft": True, "status": "automatisch"}}


def gueltiges_goldset(n=12):
    faelle = []
    for i in range(1, n + 1):
        aufgabe = goldset.AUFGABEN[i % 4]
        urteile = ("nicht-beurteilbar",) * 5 if i <= 8 else ("ok",) * 5
        faelle.append(fall(i, aufgabe, "backen" if i % 2 else "kochen", urteile))
    return faelle


def test_goldset_gueltig(tmp_path):
    schreibe(tmp_path / "k.jsonl", gueltiges_goldset())
    mangel, faelle = goldset.pruefe(tmp_path / "k.jsonl", 12)
    assert mangel == [] and sum(goldset.ist_ausserhalb(f) for f in faelle) == 8
    assert goldset.main(["--datei", str(tmp_path / "k.jsonl"), "--erwartet", "12"]) == 0


def test_goldset_falsche_anzahl_und_schemafehler(tmp_path):
    faelle = gueltiges_goldset()
    faelle[0]["aufgabe"] = "erfinden"
    schreibe(tmp_path / "k.jsonl", faelle)
    mangel, _ = goldset.pruefe(tmp_path / "k.jsonl", 50)
    assert any("erfinden" in m for m in mangel) and any("12 Fälle statt 50" in m for m in mangel)


def test_goldset_zu_wenig_ausserhalb_und_luecke_in_der_abdeckung(tmp_path):
    faelle = [fall(i, goldset.AUFGABEN[i % 4], "backen" if i % 2 else "kochen") for i in range(1, 13)]
    schreibe(tmp_path / "k.jsonl", faelle)
    mangel, _ = goldset.pruefe(tmp_path / "k.jsonl", 12)
    assert any("nur 0 Fälle ausserhalb" in m for m in mangel)
    kaputt = copy.deepcopy(faelle)
    for f in kaputt:
        f["ausgabe"]["kriterien"] = [k for k in f["ausgabe"]["kriterien"] if k["kriterium"] != "risiko" or f["aufgabe"] != "wissen"]
    schreibe(tmp_path / "k2.jsonl", kaputt)
    mangel, _ = goldset.pruefe(tmp_path / "k2.jsonl", 12)
    assert any("wissen × risiko" in m for m in mangel)


def test_goldset_tabelle_zaehlt(tmp_path):
    t = goldset.tabelle(gueltiges_goldset())
    assert "| gesamt | 12 | 12 | 12 | 12 | 12 | 12 |" in t
