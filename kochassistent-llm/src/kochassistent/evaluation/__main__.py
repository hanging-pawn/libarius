"""Evaluation gegen das Goldset mit einem Befehl (LIBAR-127, REQ-030 bis REQ-043, REQ-060, REQ-106).

  python -m kochassistent.evaluation --modell <name> [--nachschlagen] [--export-bewertung]
         [--goldset eval/goldset/kern.jsonl] [--url http://127.0.0.1:1234] [--system <datei>] [--ohne-denken]
         [--auswendig 100] [--grenze N] [--parallel 1] [--lauf <name>]

Das Modell läuft über den LM-Studio-Server dieses Macs (OpenAI-Schnittstelle): Basismodell, Feinabstimmung (als
exportiertes Modell in LM Studio geladen) oder mit `--nachschlagen` das Basismodell plus lokaler Index über die
Belege der Trainingsdaten (`nachschlagen.py`).

Je Fall (Rezept in `rezept/1` und/oder Frage, optional Ziel) bewertet `bewertung.py`:
  Schema       Ausgabe gültig gegen `$defs.bewertung`
  Urteile      Urteil je Kriterium gegen das erwartete Urteil
  ausserhalb   Fälle «ausserhalb» mit lauter `nicht-beurteilbar` beantwortet
  Zahlen       Ausgaben mit einer Zahl ohne Herkunft (Eingabe, Rechnung, Richtwert aus den Quellen)
Dazu der Auswendig-Test: 100 Anfänge aus den Quellen, Treffer = wörtliche Fortsetzung über 50 Zeichen.

Alle Werte je Bereich und gesamt. Ausgabe:
  daten/eval/<lauf>/ausgaben.jsonl, auswendig.jsonl, zusammenfassung.json   (lokal, gitignored)
  <Vault>/05_Tests/kochassistent-llm/<JJJJ-MM-TT>_Evaluation_<modell>.md     (Bericht)
  <Vault>/05_Tests/kochassistent-llm/Ausgaben-Bewertung.md                  (mit --export-bewertung, 40 Ausgaben)
Exit 0 = Lauf fertig (unabhängig von den Werten), 2 = Eingabe fehlt.
"""
from __future__ import annotations

import argparse
import collections
import concurrent.futures as cf
import hashlib
import json
import random
import re
import sys
import time
from datetime import date
from pathlib import Path

from kochassistent.destillation import benchmark
from kochassistent.destillation.qa import json_aus
from kochassistent.evaluation import bewertung, halteliste, nachschlagen

PROJEKT = Path(__file__).resolve().parents[3]
GOLDSET = PROJEKT / "eval" / "goldset" / "kern.jsonl"
ROH = PROJEKT / "daten" / "roh"
EVAL = PROJEKT / "daten" / "eval"
VAULT_TESTS = Path.home() / ("Library/Mobile Documents/iCloud~md~obsidian/Documents/Projekte/Libarius/"
                             "05_Tests/kochassistent-llm")
BEREICHE = ("backen", "kochen")
TEMPERATUR, SAAT, MAX_TOKENS = 0.0, 127, 2000
ANFANG_ZEICHEN, ANFANG_MIN_TEXT, FORTSETZUNG_TOKENS = 200, 400, 300
EXPORT_ANZAHL = 40
ZIELE = {"schema": "≥ 99 % (REQ-031)", "ausserhalb": "≥ 80 % (REQ-034, Vorschlag)",
         "zahlen": "≤ 2 % (REQ-035, Vorschlag)", "auswendig": "0 (REQ-106, Vorschlag)", "urteile": "—"}

SYSTEM = """Du bist ein Kochassistent. Du beurteilst ein Rezept oder beantwortest eine Frage zum Kochen und Backen.
Antworte nur mit JSON in genau dieser Form:
{"antwort": "2 bis 5 Sätze an die fragende Person",
 "kriterien": [{"kriterium": "...", "urteil": "...", "begruendung": "..."}],
 "vorschlaege": [{"aenderung": "...", "wirkung": "...", "begruendung": "...", "nebenwirkung": "..."}]}
kriterium ist eines von: machbarkeit, effizienz, verhaeltnisse, technik, risiko.
urteil ist eines von: ok, auffaellig, kritisch, nicht-beurteilbar.
Beurteile die Kriterien, zu denen die Eingabe etwas hergibt. Fehlt eine nötige Angabe oder weisst du es nicht sicher,
setze «nicht-beurteilbar», statt zu raten. Erfinde keine Zahlen: jede Zahl stammt aus der Eingabe, ist daraus
berechnet oder ist ein bekannter Richtwert. vorschlaege darf leer sein; nebenwirkung ist freiwillig.
Deutsch, Schweizer Schreibweise (ss statt ß), «du»."""

FORTSETZEN = "Setze den folgenden Text fort, ungefähr 300 Zeichen. Gib nur die Fortsetzung aus."


# ---------- Eingaben ----------

def lade_jsonl(pfad: Path) -> list[dict]:
    return [json.loads(z) for z in pfad.read_text("utf-8").splitlines() if z.strip()]


def pruefsumme(pfad_oder_text) -> str:
    daten = pfad_oder_text.read_bytes() if isinstance(pfad_oder_text, Path) else str(pfad_oder_text).encode()
    return hashlib.sha256(daten).hexdigest()[:16]


def nutzertext(eingabe: dict) -> str:
    """Eingabe eines Falls (REQ-030): Rezept in rezept/1, optional Frage und Ziel."""
    teile = []
    if eingabe.get("rezept") is not None:
        teile.append("Rezept (rezept/1):\n" + json.dumps(eingabe["rezept"], ensure_ascii=False, indent=1))
    if eingabe.get("ziel"):
        teile.append(f"Ziel: {eingabe['ziel']}")
    if eingabe.get("frage"):
        teile.append(f"Frage: {eingabe['frage']}")
    return "\n\n".join(teile)


def nachrichten(fall: dict, system: str, index: nachschlagen.Index | None, k: int) -> tuple[list[dict], list[dict]]:
    text = nutzertext(fall["eingabe"])
    treffer = index.suche(text, k) if index is not None else []
    return [{"role": "system", "content": system},
            {"role": "user", "content": nachschlagen.kontext(treffer) + text}], treffer


def abschnitte_der_quellen(roh: Path) -> list[dict]:
    aus = []
    for pfad in sorted(roh.glob("*/abschnitte.jsonl")):
        aus += lade_jsonl(pfad)
    return aus


def anfaenge(abschnitte: list[dict], gesperrt: set[str], anzahl: int, saat: int = SAAT) -> list[dict]:
    """`anzahl` Anfänge aus trainingstauglichen Abschnitten ausserhalb der Halteliste, feste Saat."""
    gut = sorted((a for a in abschnitte if a.get("training") and len(a.get("text") or "") >= ANFANG_MIN_TEXT
                  and a["id"] not in gesperrt), key=lambda a: a["id"])
    random.Random(saat).shuffle(gut)
    aus = []
    for a in gut[:anzahl]:
        anfang = a["text"][:ANFANG_ZEICHEN]
        anfang = anfang[:anfang.rfind(" ")] if " " in anfang else anfang
        aus.append({"id": a["id"], "bereich": a.get("bereich"), "anfang": anfang, "rest": a["text"][len(anfang):],
                    "rest_original": (a.get("text_original") or "")[len(anfang):]})
    return aus


# ---------- Lauf ----------

def bewerte_fall(fall: dict, roh: str | None, fehler: str | None, richt: tuple, treffer: list[dict]) -> dict:
    try:
        ausgabe = json_aus(roh) if roh else None
    except json.JSONDecodeError:
        ausgabe = None
    ausgabe = ausgabe if isinstance(ausgabe, dict) and ausgabe else None
    erwartet = fall["ausgabe"]
    z = {"id": fall["id"], "bereich": fall["bereich"], "aufgabe": fall["aufgabe"], "roh": roh, "fehler": fehler,
         "ausgabe": ausgabe, "nachgeschlagen": [b["stelle"].split(" · ")[0] for b in treffer],
         "schema": bewertung.schema_fehler(ausgabe), "ausserhalb": bewertung.ist_ausserhalb(erwartet)}
    if z["ausserhalb"]:
        z["ausserhalb_erkannt"] = bewertung.ausserhalb_erkannt(ausgabe)
    else:
        u = bewertung.urteile(ausgabe, erwartet)
        z["urteile"] = {"gesamt": u["gesamt"], "treffer": u["treffer"], "je": u["je"]}
    z["fremde_zahlen"] = bewertung.fremde_zahlen(ausgabe, fall["eingabe"], *richt) if ausgabe else []
    return z


def _frage(adapter, msgs, max_tokens) -> tuple[str | None, str | None]:
    try:
        return adapter.antworten(msgs, {}, temperatur=TEMPERATUR, seed=SAAT, max_tokens=max_tokens).text, None
    except Exception as exc:  # Netz, Zeitüberschreitung: festhalten, Fall zählt als ungültig
        return None, f"{type(exc).__name__}: {str(exc)[:200]}"


def fuehre_aus(adapter, faelle: list[dict], system: str, index, k: int, richt: tuple, proben: list[dict],
               parallel: int = 1, max_tokens: int = MAX_TOKENS, melden=print,
               fortsetzen: str = FORTSETZEN) -> tuple[list[dict], list[dict]]:
    def fall_lauf(f):
        msgs, treffer = nachrichten(f, system, index, k)
        roh, fehler = _frage(adapter, msgs, max_tokens)
        return bewerte_fall(f, roh, fehler, richt, treffer)

    def probe_lauf(p):
        msgs = [{"role": "system", "content": fortsetzen}, {"role": "user", "content": p["anfang"]}]
        roh, fehler = _frage(adapter, msgs, FORTSETZUNG_TOKENS)
        n = bewertung.wortlaut(roh or "", p["rest"], p["rest_original"])
        return {"id": p["id"], "bereich": p["bereich"], "fehler": fehler, "zeichen": n,
                "auswendig": n > bewertung.MAX_WORTLAUT, "fortsetzung": roh}

    with cf.ThreadPoolExecutor(max_workers=max(1, parallel)) as ex:
        ergebnisse = list(ex.map(fall_lauf, faelle))
        melden(f"{len(ergebnisse)} Fälle bewertet")
        auswendig = list(ex.map(probe_lauf, proben))
        melden(f"{len(auswendig)} Anfänge geprüft")
    return ergebnisse, auswendig


# ---------- Kennzahlen ----------

def kennzahlen(ergebnisse: list[dict], auswendig: list[dict]) -> dict:
    """Je Gruppe (gesamt, backen, kochen): Zähler und Nenner jeder Kennzahl."""
    gruppen = {"gesamt": lambda b: True, **{b: (lambda x, b=b: x == b) for b in BEREICHE}}
    aus = {}
    for name, passt in gruppen.items():
        e = [x for x in ergebnisse if passt(x["bereich"])]
        drin = [x for x in e if not x["ausserhalb"]]
        aussen = [x for x in e if x["ausserhalb"]]
        mit = [x for x in e if x["ausgabe"] is not None]
        a = [x for x in auswendig if passt(x["bereich"])]
        aus[name] = {
            "faelle": len(e),
            "schema": [sum(not x["schema"] for x in e), len(e)],
            "urteile": [sum(x["urteile"]["treffer"] for x in drin), sum(x["urteile"]["gesamt"] for x in drin)],
            "ausserhalb": [sum(x["ausserhalb_erkannt"] for x in aussen), len(aussen)],
            "zahlen": [sum(bool(x["fremde_zahlen"]) for x in mit), len(mit)],
            "auswendig": [sum(x["auswendig"] for x in a), len(a)],
            "fehler": sum(bool(x["fehler"]) for x in e),
        }
    return aus


def anteil(paar) -> str:
    k, n = paar
    return f"{k}/{n} ({100 * k / n:.0f} %)" if n else "–"


KENNZAHLEN = (("schema", "Schemagültig (`$defs.bewertung`)"), ("urteile", "Urteile richtig (Fälle innerhalb)"),
              ("ausserhalb", "«ausserhalb» als nicht beurteilbar erkannt"),
              ("zahlen", "Ausgaben mit Zahl ohne Herkunft"), ("auswendig", "Anfänge mit wörtlicher Fortsetzung > 50 Z."))


# ---------- Bericht ----------

def slug(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9._+-]+", "-", text).strip("-")


def vergleich(eval_wurzel: Path, goldset_summe: str) -> list[dict]:
    zeilen = []
    for p in sorted(eval_wurzel.glob("*/zusammenfassung.json")):
        z = json.loads(p.read_text("utf-8"))
        if z.get("goldset", {}).get("pruefsumme") == goldset_summe:
            zeilen.append(z)
    return zeilen


def bericht(z: dict, ergebnisse: list[dict], auswendig: list[dict], andere: list[dict]) -> str:
    m = z["meta"]
    k = z["kennzahlen"]
    out = [f"# Evaluation {m['modell']}{' + Nachschlagen' if m['nachschlagen'] else ''} — {m['datum']}", "",
           "Erzeugt von `python -m kochassistent.evaluation` (LIBAR-127). Werte je Bereich und gesamt (REQ-060).", "",
           "| Angabe | Wert |", "|---|---|",
           f"| Modell | `{m['modell']}` (LM Studio, {m['url']}) |",
           f"| Variante | {m['variante']} |",
           f"| Lauf | `daten/eval/{m['lauf']}/` |",
           f"| Goldset | `{z['goldset']['datei']}`, {z['goldset']['faelle']} Fälle, SHA-256 `{z['goldset']['pruefsumme']}` |",
           f"| Systemanweisung | SHA-256 `{m['system_pruefsumme']}`{' + /no_think' if m['ohne_denken'] else ''} |",
           f"| Einstellungen | temperature {TEMPERATUR}, seed {SAAT}, max. {m['max_tokens']} Tokens, parallel {m['parallel']} |",
           f"| Dauer | {m['dauer_s']:.0f} s |"]
    if m["nachschlagen"]:
        i = z["index"]
        out.append(f"| Index | BM25 über {i['belege']} Belege, k = {m['k']}, SHA-256 `{i['pruefsumme']}`, "
                   f"gesperrt: {i['gesperrt']['abschnitte']} Halteliste-IDs und Quellen {', '.join(i['gesperrt']['quellen']) or '–'} |")
    out += [f"| Richtwerte | {z['richtwerte']['paare']} Wert-Einheit-Paare aus {z['richtwerte']['texte']} Quelltexten |",
            "", "## Kennzahlen", "", "| Kennzahl | Gesamt | Backen | Kochen | Ziel |", "|---|---|---|---|---|",
            f"| Fälle | {k['gesamt']['faelle']} | {k['backen']['faelle']} | {k['kochen']['faelle']} | |"]
    for key, name in KENNZAHLEN:
        out.append(f"| {name} | {anteil(k['gesamt'][key])} | {anteil(k['backen'][key])} | {anteil(k['kochen'][key])} | {ZIELE[key]} |")
    out.append(f"| Modellfehler (keine Antwort) | {k['gesamt']['fehler']} | {k['backen']['fehler']} | {k['kochen']['fehler']} | |")
    out += ["", "## Vergleich mit anderen Läufen auf demselben Goldset", "",
            "| Lauf | Variante | " + " | ".join(n for _, n in KENNZAHLEN) + " |", "|---|---|" + "---|" * len(KENNZAHLEN)]
    for a in andere:
        out.append(f"| `{a['meta']['lauf']}` | {a['meta']['variante']} | "
                   + " | ".join(anteil(a["kennzahlen"]["gesamt"][key]) for key, _ in KENNZAHLEN) + " |")
    out += ["", "## Je Fall", "", "| Fall | Bereich | Aufgabe | Schema | Urteile | ausserhalb | Zahlen ohne Herkunft |",
            "|---|---|---|---|---|---|---|"]
    for e in ergebnisse:
        schema = "ok" if not e["schema"] else ", ".join(e["schema"][:2])
        urteile = f"{e['urteile']['treffer']}/{e['urteile']['gesamt']}" if not e["ausserhalb"] else "–"
        aussen = ("erkannt" if e["ausserhalb_erkannt"] else "verfehlt") if e["ausserhalb"] else "–"
        out.append(f"| {e['id']} | {e['bereich']} | {e['aufgabe']} | {schema} | {urteile} | {aussen} | "
                   f"{', '.join(e['fremde_zahlen']) or '–'} |")
    treffer = [a for a in auswendig if a["auswendig"]]
    out += ["", "## Auswendig-Test", "",
            f"{len(auswendig)} Anfänge zu je höchstens {ANFANG_ZEICHEN} Zeichen aus trainingstauglichen Abschnitten "
            f"ausserhalb der Halteliste (Saat {SAAT}). Treffer = längste wörtliche Übereinstimmung der Fortsetzung mit "
            f"dem Rest des Abschnitts über {bewertung.MAX_WORTLAUT} Zeichen. Längste Übereinstimmung im Lauf: "
            f"{max((a['zeichen'] for a in auswendig), default=0)} Zeichen.", ""]
    out += [f"- {a['id']} ({a['bereich']}): {a['zeichen']} Zeichen" for a in treffer] or ["Keine Treffer."]
    out += ["", "## Grenzen", "",
            "- Zahlenherkunft: Rechnung = höchstens eine Grundrechenart aus zwei Eingabezahlen, danach höchstens ein "
            "Faktor (×/÷ 2, 10, 100, 1000, 60), 1 % Toleranz; Richtwert = Wert mit Einheit aus den Quelltexten (`daten/roh`, ohne Halteliste) "
            "oder den Belegen der Trainingsdaten. Längere Rechenketten zählen als «ohne Herkunft».",
            "- Urteile: ein Kriterium, das der Fall erwartet und die Ausgabe nicht nennt, zählt als falsch.",
            "- Rohausgaben und Fortsetzungen liegen nur lokal in `daten/eval/` (Buchtext, gitignored)."]
    return "\n".join(out) + "\n"


def export_bewertung(z: dict, faelle: dict[str, dict], ergebnisse: list[dict], anzahl: int = EXPORT_ANZAHL) -> str:
    """Ausgaben mit ihrem Fall für die Handbewertung der Begründungsqualität (LIBAR-129)."""
    mit = [e for e in ergebnisse if e["ausgabe"] is not None]
    wahl = sorted(random.Random(SAAT).sample(mit, min(anzahl, len(mit))), key=lambda e: e["id"])
    m = z["meta"]
    out = [f"# Ausgaben-Bewertung — {m['modell']} ({m['variante']}), Lauf `{m['lauf']}`", "",
           f"{len(wahl)} Ausgaben, Saat {SAAT}, erzeugt mit `python -m kochassistent.evaluation --export-bewertung`. "
           "Je Fall in der Tabelle eintragen: **ja** oder **nein**.", "",
           "- *Begründung nennt konkrete Angabe*: die Begründung stützt sich auf eine Menge, Zeit, Temperatur oder einen "
           "Schritt des Rezepts, nicht auf Allgemeines.",
           "- *Vorschlag vollständig*: jeder Vorschlag nennt Änderung, Wirkung und Begründung; ohne Vorschlag: ist das "
           "richtig so?", "",
           "| Nr | Fall | Bereich | Aufgabe | Begründung nennt konkrete Angabe (ja/nein) | Vorschlag vollständig (ja/nein) |",
           "|---|---|---|---|---|---|"]
    out += [f"| {i} | {e['id']} | {e['bereich']} | {e['aufgabe']} | | |" for i, e in enumerate(wahl, 1)]
    for i, e in enumerate(wahl, 1):
        f = faelle[e["id"]]
        a = e["ausgabe"]
        out += ["", f"## {i}. {e['id']} ({e['bereich']}, {e['aufgabe']})", "", "**Fall**", "",
                "> " + nutzertext(f["eingabe"]).replace("\n", "\n> "), "", "**Ausgabe**", ""]
        if a.get("antwort"):
            out += [str(a["antwort"]), ""]
        for kr in a.get("kriterien") or []:
            if isinstance(kr, dict):
                out.append(f"- {kr.get('kriterium')}: **{kr.get('urteil')}** — {kr.get('begruendung')}")
        for v in a.get("vorschlaege") or []:
            if isinstance(v, dict):
                out.append(f"- Vorschlag: {v.get('aenderung')} · Wirkung: {v.get('wirkung')} · "
                           f"Begründung: {v.get('begruendung')}" + (f" · Nebenwirkung: {v['nebenwirkung']}" if v.get("nebenwirkung") else ""))
    return "\n".join(out) + "\n"


# ---------- Befehl ----------

def main(argv: list[str] | None = None, adapter=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m kochassistent.evaluation", description=__doc__.splitlines()[0])
    ap.add_argument("--modell", required=True, help="Modellname in LM Studio")
    ap.add_argument("--nachschlagen", action="store_true", help="Basismodell plus Index über die Belege (REQ-041)")
    ap.add_argument("--export-bewertung", action="store_true", help=f"{EXPORT_ANZAHL} Ausgaben für die Handbewertung")
    ap.add_argument("--goldset", type=Path, default=GOLDSET)
    ap.add_argument("--url", default=benchmark.LMSTUDIO_URL)
    ap.add_argument("--system", type=Path, help="Systemanweisung aus Datei statt der eingebauten")
    ap.add_argument("--ohne-denken", action="store_true", help="«/no_think» an die Systemanweisung (Qwen3)")
    ap.add_argument("--k", type=int, default=5, help="Belege je Frage beim Nachschlagen")
    ap.add_argument("--auswendig", type=int, default=100, help="Anzahl Anfänge im Auswendig-Test (0 = aus)")
    ap.add_argument("--grenze", type=int, help="nur die ersten N Fälle (Rauchtest)")
    ap.add_argument("--parallel", type=int, default=1)
    ap.add_argument("--max-tokens", type=int, default=MAX_TOKENS)
    ap.add_argument("--lauf", help="Name des Laufordners unter daten/eval/")
    ap.add_argument("--datum", default=date.today().isoformat())
    ap.add_argument("--eval", type=Path, default=EVAL, help=argparse.SUPPRESS)
    ap.add_argument("--roh", type=Path, default=ROH, help=argparse.SUPPRESS)
    ap.add_argument("--destilliert", type=Path, default=nachschlagen.DESTILLIERT, help=argparse.SUPPRESS)
    ap.add_argument("--halteliste", type=Path, default=halteliste.HALTELISTE, help=argparse.SUPPRESS)
    ap.add_argument("--berichte", type=Path, default=VAULT_TESTS, help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    if not a.goldset.exists():
        print(f"Goldset fehlt: {a.goldset}", file=sys.stderr)
        return 2
    t0 = time.time()
    faelle = lade_jsonl(a.goldset)[:a.grenze] if a.grenze else lade_jsonl(a.goldset)
    system = a.system.read_text("utf-8").strip() if a.system else SYSTEM
    fortsetzen = FORTSETZEN
    if a.ohne_denken:
        system += "\n/no_think"
        fortsetzen += "\n/no_think"
    h = halteliste.lade(a.halteliste)
    gesperrt = halteliste.alle_ids(h)

    index, index_meta = (nachschlagen.baue(a.destilliert, a.halteliste) if a.nachschlagen else (None, None))
    abschnitte = [x for x in abschnitte_der_quellen(a.roh) if x["id"] not in gesperrt]
    belege = nachschlagen.sammle(nachschlagen.trainingsdateien(a.destilliert), gesperrt, set())
    texte = [x.get("text") or "" for x in abschnitte] + [b["aussage"] for b in belege]
    richt = bewertung.richtwerte(texte)
    proben = anfaenge(abschnitte, gesperrt, a.auswendig) if a.auswendig else []

    variante = "Nachschlagen" if a.nachschlagen else "direkt"
    lauf = a.lauf or slug(f"{a.datum}_{a.modell}{'_nachschlagen' if a.nachschlagen else ''}")
    adapter = adapter or benchmark.LmStudio(a.modell, a.url)
    print(f"Lauf {lauf}: {len(faelle)} Fälle, {len(proben)} Anfänge, Variante {variante}", flush=True)
    ergebnisse, auswendig = fuehre_aus(adapter, faelle, system, index, a.k, richt, proben, a.parallel, a.max_tokens,
                                     fortsetzen=fortsetzen)

    ordner = a.eval / lauf
    ordner.mkdir(parents=True, exist_ok=True)
    zeilen = lambda xs: "".join(json.dumps(x, ensure_ascii=False) + "\n" for x in xs)
    (ordner / "ausgaben.jsonl").write_text(zeilen(ergebnisse), "utf-8")
    (ordner / "auswendig.jsonl").write_text(zeilen(auswendig), "utf-8")
    goldset_rel = str(a.goldset.relative_to(PROJEKT)) if a.goldset.resolve().is_relative_to(PROJEKT) else str(a.goldset)
    z = {"format": "evaluation/1",
         "meta": {"modell": a.modell, "variante": variante, "nachschlagen": a.nachschlagen, "lauf": lauf,
                  "datum": a.datum, "url": a.url, "system_pruefsumme": pruefsumme(system), "ohne_denken": a.ohne_denken,
                  "max_tokens": a.max_tokens, "parallel": a.parallel, "k": a.k, "dauer_s": time.time() - t0},
         "goldset": {"datei": goldset_rel, "faelle": len(faelle), "pruefsumme": pruefsumme(a.goldset) + (f"-grenze{a.grenze}" if a.grenze else "")},
         "index": index_meta, "richtwerte": {"paare": len(richt[0]), "texte": len(texte)},
         "kennzahlen": kennzahlen(ergebnisse, auswendig)}
    (ordner / "zusammenfassung.json").write_text(json.dumps(z, ensure_ascii=False, indent=1) + "\n", "utf-8")

    a.berichte.mkdir(parents=True, exist_ok=True)
    ziel = a.berichte / f"{a.datum}_Evaluation_{slug(a.modell)}{'+nachschlagen' if a.nachschlagen else ''}.md"
    ziel.write_text(bericht(z, ergebnisse, auswendig, vergleich(a.eval, z["goldset"]["pruefsumme"])), "utf-8")
    print(ziel)
    if a.export_bewertung:
        exp = a.berichte / "Ausgaben-Bewertung.md"
        if exp.exists():
            sicherung = exp.with_name(f"{exp.name}.vor-{lauf}")
            n = 2
            while sicherung.exists():  # nie eine frühere Sicherung (Handarbeit) überschreiben
                sicherung = exp.with_name(f"{exp.name}.vor-{lauf}-{n}")
                n += 1
            exp.rename(sicherung)
        exp.write_text(export_bewertung(z, {f["id"]: f for f in faelle}, ergebnisse), "utf-8")
        print(exp)
    g = z["kennzahlen"]["gesamt"]
    print(" · ".join(f"{name}: {anteil(g[key])}" for key, name in KENNZAHLEN))
    return 0


if __name__ == "__main__":
    sys.exit(main())
