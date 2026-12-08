"""Destillations-Pipeline: Abschnitte einer Quelle → geprüfte Trainingsbeispiele (LIBAR-113).

  python -m kochassistent.destillation --quelle G1 --limit 20 [--modell <name>] [--anbieter lmstudio|cloud]
                                       [--lauf <name>] [--seed 113] [--parallel 1]

Je Abschnitt (aus `daten/roh/<quelle>/abschnitte.jsonl`, nur `training: true`) schreibt das Lehrer-Modell
höchstens ein Beispiel je Aufgabe `bewerten`, `aendern`, `fehlerbild`, `wissen` im Schema
`schema/trainingsbeispiel.schema.json`. Die Lösung kommt aus dem Abschnitt, der Lehrer formuliert nur.
Quelle, Stelle, Bereich, Rechtsstatus und ID setzt die Pipeline selbst. Danach laufen die vier Prüfungen aus
`pruefungen.py`; wer eine nicht besteht, wird verworfen, nie angepasst (REQ-013).

Ausgabe nach `daten/destilliert/<lauf>/` (gitignored): `beispiele.jsonl` (behalten), `verworfen.jsonl` (mit
Gründen je Prüfung), `protokoll.json` (Modell, Quellen, Zahlen je Prüfung und je Aufgabe).

Halteliste (LIBAR-114): Abschnitte, Rezepte und Varianten aus `daten/splits/halteliste.json` gehören dem Goldset und
werden nie ausgewählt (`waehle`); das Protokoll nennt, wie viele übersprungen wurden.

Abfluss (REQ-109): Mit einem Cloud-Lehrer wird eine Quelle mit Rechtsstatus `geschuetzt` (oder unbekanntem
Status) abgelehnt, bevor ein Abschnitt gelesen oder gesendet wird.
"""
from __future__ import annotations

import argparse
import collections
import concurrent.futures as cf
import hashlib
import json
import random
import sys
import time
from datetime import datetime
from pathlib import Path

from kochassistent.destillation import benchmark, pruefungen
from kochassistent.destillation.qa import json_aus, schweiz
from kochassistent.evaluation import halteliste as halteliste_modul

PROJEKT = Path(__file__).resolve().parents[3]
REGISTER = PROJEKT / "konfig" / "quellen.json"
ROH = PROJEKT / "daten" / "roh"
DESTILLIERT = PROJEKT / "daten" / "destilliert"
AUFGABEN = ("bewerten", "aendern", "fehlerbild", "wissen")
STANDARD_MODELL = "mistral-small-3.2-24b-instruct-2506"  # bis LIBAR-112 den Lehrer festlegt
TEMPERATUR, SAAT, MAX_TOKENS = 0.2, 113, 3000


class AbflussVerboten(RuntimeError):
    """Quelle darf nicht an ein Cloud-Lehrer-Modell (REQ-109)."""


# ---------- Laden ----------

def lade_register(pfad: Path = REGISTER) -> dict:
    return json.loads(pfad.read_text("utf-8"))["quellen"]


def lade_abschnitte(quelle: str, roh: Path = ROH) -> list[dict]:
    pfad = roh / quelle / "abschnitte.jsonl"
    if not pfad.exists():
        raise FileNotFoundError(f"{pfad} fehlt — zuerst `python -m kochassistent.extraktion {quelle}`")
    return [json.loads(z) for z in pfad.read_text("utf-8").splitlines() if z.strip()]


def waehle(abschnitte: list[dict], limit: int | None, seed: int, gehalten: set[str] | frozenset[str] = frozenset()) -> list[dict]:
    """Nur trainingstaugliche Abschnitte ausserhalb der Halteliste, gemischt mit fester Saat, die ersten `limit`."""
    gut = [a for a in abschnitte if a.get("training") and a.get("text", "").strip() and a["id"] not in gehalten]
    random.Random(seed).shuffle(gut)
    return gut[:limit] if limit else gut


def pruefe_abfluss(register_eintrag: dict, quelle: str, cloud: bool) -> None:
    if cloud and register_eintrag.get("rechtsstatus") not in benchmark.ERLAUBT_CLOUD:
        raise AbflussVerboten(f"Quelle {quelle} hat Rechtsstatus «{register_eintrag.get('rechtsstatus')}» und darf nicht "
                              f"an ein Cloud-Lehrer-Modell (REQ-109)")


# ---------- Lehrer ----------

SYSTEM = ("Du bist Redaktor für einen Kochassistenten. Du formulierst Lernbeispiele ausschliesslich aus dem Abschnitt, "
          "den du bekommst. Die Lösung steht im Abschnitt; du formulierst sie nur. Dein eigenes Wissen ist keine Quelle. "
          "Du antwortest nur mit JSON.")

AUFTRAG = """Quelle: {titel}. Stelle: {stelle}.

ABSCHNITT
\"\"\"
{text}
\"\"\"

Schreibe je Aufgabe höchstens ein Lernbeispiel aus diesem Abschnitt. Gibt der Abschnitt eine Aufgabe nicht her, setze
sie auf null. Lieber null als ein schwaches Beispiel.

Aufgaben:
- "bewerten": Die Frage nennt ein kurzes Rezept oder Mengen aus dem Abschnitt. Die Ausgabe beurteilt es in "kriterien"
  (kriterium eine von machbarkeit, effizienz, verhaeltnisse, technik, risiko; urteil eine von ok, auffaellig, kritisch,
  nicht-beurteilbar; begruendung).
- "aendern": Die Frage nennt ein Vorhaben oder Rezept. Die Ausgabe nennt in "vorschlaege" die Änderung aus dem Abschnitt
  (aenderung, wirkung, begruendung).
- "fehlerbild": Die Frage beschreibt einen Fehler. Die Ausgabe nennt in "vorschlaege": aenderung = die Abhilfe,
  begruendung = die Ursache, wirkung = was danach besser wird. Ursache und Abhilfe stehen im Abschnitt.
- "wissen": Die Frage fragt nach einer Regel, einem Verhältnis oder einer Technik. Die Ausgabe erklärt es in "antwort".

Regeln für alle:
- Die Lösung (Mengen, Temperaturen, Zeiten, Ursache, Abhilfe) steht genau so im Abschnitt. Zahlen und Einheiten wie im
  Abschnitt, als Ziffern, nicht umrechnen. Ausnahme: eine Rechnung im Denkweg.
- Eigene Worte. Keine Sätze aus dem Abschnitt übernehmen. Kein Verweis auf Text, Buch, Quelle oder Autor.
- Heutiges Deutsch, Schweizer Schreibweise (ss statt ß), «du».
- "antwort" in der Ausgabe: 2 bis 5 Sätze, die Antwort an die fragende Person (bei allen Aufgaben).
- "belege": 1 bis 2 Belege mit "id" (b1, b2), "art" (eine von rezept, technik, grundverhaeltnis, fehlerbild,
  warenkunde, befund) und "aussage" (was der Abschnitt sagt, in eigenen Worten); bei befund zusätzlich "bedingungen".
- "denkweg": 1 bis 4 Schritte; jeder Schritt hat "text" und "stuetze" mit "art": "beleg" (mit "belegId"),
  "eingabe" (Angabe aus der Frage) oder "rechnung" (mit "rechnung" als nachrechenbarem Ausdruck, z. B. "400 / 500 = 0.8").

Antwort nur als JSON:
{{"bewerten": BEISPIEL oder null, "aendern": BEISPIEL oder null, "fehlerbild": BEISPIEL oder null, "wissen": BEISPIEL oder null}}
BEISPIEL = {{"eingabe": {{"frage": "..."}},
  "denkweg": [{{"text": "...", "stuetze": {{"art": "beleg", "belegId": "b1"}}}}],
  "ausgabe": {{"antwort": "...", "kriterien": [], "vorschlaege": []}},
  "belege": [{{"id": "b1", "art": "...", "aussage": "..."}}]}}"""


def nachrichten_fuer(abschnitt: dict, register_eintrag: dict) -> list[dict]:
    return [{"role": "system", "content": SYSTEM},
            {"role": "user", "content": AUFTRAG.format(titel=register_eintrag.get("kurz") or register_eintrag.get("titel", ""),
                                                       stelle=abschnitt.get("fundstelle_text") or abschnitt["id"],
                                                       text=abschnitt["text"])}]


def auftrag_pruefsumme() -> str:
    return hashlib.sha256((SYSTEM + AUFTRAG).encode()).hexdigest()[:16]


def _schweiz_tief(x):
    if isinstance(x, str):
        return schweiz(x)
    if isinstance(x, list):
        return [_schweiz_tief(v) for v in x]
    if isinstance(x, dict):
        return {k: _schweiz_tief(v) for k, v in x.items()}
    return x


def baue_beispiel(roh: dict, aufgabe: str, abschnitt: dict, register_eintrag: dict, lauf: str) -> dict:
    """Lehrer-Entwurf → Trainingsbeispiel. Quelle, Stelle, Bereich, Rechtsstatus und ID setzt die Pipeline."""
    roh = _schweiz_tief(roh)
    belege = []
    for bel in roh.get("belege") or []:
        if isinstance(bel, dict):
            belege.append({**bel, "quelleId": abschnitt["quelle"],
                           "stelle": f"{abschnitt['id']} · {abschnitt.get('fundstelle_text') or ''}".strip(" ·")})
        else:
            belege.append(bel)
    return {
        "id": f"{lauf}-{abschnitt['id']}-{aufgabe}", "aufgabe": aufgabe, "bereich": abschnitt.get("bereich"),
        "rechtsstatus": register_eintrag.get("rechtsstatus"), "eingabe": roh.get("eingabe"),
        "denkweg": roh.get("denkweg"), "ausgabe": roh.get("ausgabe"), "belege": belege,
    }


def verarbeite(abschnitt: dict, register: dict, abschnitte: dict, adapter, lauf: str) -> dict:
    """Ein Abschnitt: Lehrer fragen, Beispiele bauen, prüfen. Ergebnis für Protokoll und Dateien."""
    eintrag = register[abschnitt["quelle"]]
    passage = {"id": abschnitt["id"], "rechtsstatus": eintrag.get("rechtsstatus")}
    t0 = time.monotonic()
    try:
        a = adapter.antworten(nachrichten_fuer(abschnitt, eintrag), passage, temperatur=TEMPERATUR, seed=SAAT,
                              max_tokens=MAX_TOKENS)
        roh = json_aus(a.text)
    except (benchmark.AbflussVerboten, benchmark.CloudGesperrt):
        raise
    except Exception as exc:  # Netz, Zeitüberschreitung, kaputtes JSON: festhalten, weiter
        return {"abschnitt": abschnitt["id"], "fehler": f"{type(exc).__name__}: {str(exc)[:200]}",
                "dauer_s": round(time.monotonic() - t0, 2), "beispiele": []}
    ergebnisse = []
    for aufgabe in AUFGABEN:
        entwurf = roh.get(aufgabe) if isinstance(roh, dict) else None
        if not isinstance(entwurf, dict):
            continue
        try:
            b = baue_beispiel(entwurf, aufgabe, abschnitt, eintrag, lauf)
            gruende = pruefungen.pruefe_alle(b, abschnitt, register, abschnitte)
        except Exception as exc:  # falsch getypte Lehrer-Ausgabe: dieses Beispiel verwerfen, Lauf geht weiter
            b = {"id": f"{lauf}-{abschnitt['id']}-{aufgabe}", "aufgabe": aufgabe, "entwurf": entwurf}
            gruende = {p: [] for p in pruefungen.PRUEFUNGEN}
            gruende["schema"] = [f"schema:Typfehler: {type(exc).__name__}: {str(exc)[:120]}"]
        ergebnisse.append({"beispiel": b, "gruende": gruende})
    return {"abschnitt": abschnitt["id"], "dauer_s": round(time.monotonic() - t0, 2),
            "tokens_ein": getattr(a, "tokens_ein", 0), "tokens_aus": getattr(a, "tokens_aus", 0), "beispiele": ergebnisse}


# ---------- Protokoll ----------

def zaehle(ergebnisse: list[dict]) -> dict:
    """Zahlen fürs Protokoll: erzeugt, verworfen je Prüfung, verworfen, behalten — gesamt und je Aufgabe.

    Ein Beispiel kann an mehreren Prüfungen scheitern; es zählt dann bei jeder, aber nur einmal bei «verworfen»."""
    def leer():
        return {"erzeugt": 0, "verworfen_je_pruefung": {p: 0 for p in pruefungen.PRUEFUNGEN}, "verworfen": 0, "behalten": 0}
    gesamt, je = leer(), {a: leer() for a in AUFGABEN}
    gruende = collections.Counter()
    for e in ergebnisse:
        for x in e["beispiele"]:
            for z in (gesamt, je[x["beispiel"]["aufgabe"]]):
                z["erzeugt"] += 1
                for p, g in x["gruende"].items():
                    z["verworfen_je_pruefung"][p] += bool(g)
                z["verworfen" if any(x["gruende"].values()) else "behalten"] += 1
            for g in (g for gs in x["gruende"].values() for g in gs):
                gruende[":".join(g.split(":")[:2])] += 1
    return {**gesamt, "je_aufgabe": je, "verwerfgruende": dict(gruende.most_common())}


def protokoll(lauf: str, modell: str, anbieter: str, quelle: str, eintrag: dict, ausgewaehlt: list[dict],
              ergebnisse: list[dict], dauer_s: float, seed: int) -> dict:
    return {
        "lauf": lauf, "datum": datetime.now().isoformat(timespec="seconds"),
        "modell": modell, "anbieter": anbieter, "temperatur": TEMPERATUR, "seed_lehrer": SAAT, "seed_auswahl": seed,
        "max_tokens": MAX_TOKENS, "auftrag_pruefsumme": auftrag_pruefsumme(),
        "quellen": [{"id": quelle, "titel": eintrag.get("titel"), "rechtsstatus": eintrag.get("rechtsstatus")}],
        "abschnitte": {"ausgewaehlt": len(ausgewaehlt), "beantwortet": sum(1 for e in ergebnisse if "fehler" not in e),
                       "lehrer_fehler": sum(1 for e in ergebnisse if "fehler" in e),
                       "ohne_beispiel": sum(1 for e in ergebnisse if "fehler" not in e and not e["beispiele"]),
                       "ids": [a["id"] for a in ausgewaehlt]},
        "beispiele": zaehle(ergebnisse),
        "dauer_s": round(dauer_s, 1),
        "tokens": {"ein": sum(e.get("tokens_ein", 0) for e in ergebnisse), "aus": sum(e.get("tokens_aus", 0) for e in ergebnisse)},
        "pruefungen": {"quellen": "Beleg mit quelleId im Register und Stelle in den Abschnitten; höchstens "
                                  f"{pruefungen.MAX_WORTLAUT} gleiche Zeichen am Stück mit dem Quelltext",
                       "loesung": "Mengen, Temperaturen, Zeiten mit Einheit, Ursache und Abhilfe stehen im Abschnitt",
                       "denkweg": "jeder Schritt mit Stütze, jede Rechnung nachgerechnet",
                       "schema": "schema/trainingsbeispiel.schema.json"},
    }


# ---------- Lauf ----------

def lauf(quelle: str, limit: int | None, adapter, modell: str, anbieter: str, lauf_name: str | None = None,
         seed: int = SAAT, parallel: int = 1, register_pfad: Path | None = None, roh: Path | None = None,
         ziel: Path | None = None, halteliste: Path | None = None) -> dict:
    register_pfad, roh, ziel = register_pfad or REGISTER, roh or ROH, ziel or DESTILLIERT
    register = lade_register(register_pfad)
    if quelle not in register:
        raise KeyError(f"Quelle {quelle} steht nicht im Register {register_pfad}")
    eintrag = register[quelle]
    pruefe_abfluss(eintrag, quelle, getattr(adapter, "cloud", False))  # vor jedem Lesen und Senden
    alle = lade_abschnitte(quelle, roh)
    abschnitte = {quelle: {a["id"]: a for a in alle}}
    if not (halteliste or halteliste_modul.HALTELISTE).exists():
        print(f"Warnung: keine Halteliste ({halteliste or halteliste_modul.HALTELISTE}) — es wird nichts für das Goldset zurückgehalten",
              file=sys.stderr, flush=True)
    gehalten = halteliste_modul.alle_ids(halteliste_modul.lade(halteliste))
    uebersprungen = sorted(a["id"] for a in alle if a["id"] in gehalten and a.get("training") and a.get("text", "").strip())
    ausgewaehlt = waehle(alle, limit, seed, gehalten)
    lauf_name = lauf_name or f"{quelle}-{datetime.now():%Y%m%d-%H%M%S}"
    aus = ziel / lauf_name
    aus.mkdir(parents=True, exist_ok=True)
    print(f"{lauf_name}: {len(ausgewaehlt)} Abschnitte aus {quelle} → {aus}", flush=True)
    t0 = time.monotonic()
    ergebnisse: list[dict] = []
    with (aus / "beispiele.jsonl").open("w", encoding="utf-8") as f_gut, \
            (aus / "verworfen.jsonl").open("w", encoding="utf-8") as f_schlecht, \
            cf.ThreadPoolExecutor(parallel) as pool:
        zukunft = [pool.submit(verarbeite, a, register, abschnitte, adapter, lauf_name) for a in ausgewaehlt]
        for i, fu in enumerate(cf.as_completed(zukunft), 1):
            e = fu.result()
            ergebnisse.append(e)
            for x in e["beispiele"]:
                if any(x["gruende"].values()):
                    f_schlecht.write(json.dumps({**x["beispiel"], "gruende": x["gruende"]}, ensure_ascii=False) + "\n")
                else:
                    f_gut.write(json.dumps(x["beispiel"], ensure_ascii=False) + "\n")
            f_gut.flush(); f_schlecht.flush()
            print(f"{i}/{len(ausgewaehlt)} · {time.monotonic() - t0:.0f} s"
                  + (f" · Fehler {e['fehler']}" if "fehler" in e else f" · {len(e['beispiele'])} Beispiele"), flush=True)
    p = protokoll(lauf_name, modell, anbieter, quelle, eintrag, ausgewaehlt, ergebnisse, time.monotonic() - t0, seed)
    p["halteliste"] = {"ids": len(gehalten), "uebersprungen": len(uebersprungen)}
    (aus / "protokoll.json").write_text(json.dumps(p, ensure_ascii=False, indent=2) + "\n", "utf-8")
    return p


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m kochassistent.destillation", description=__doc__.splitlines()[0])
    ap.add_argument("--quelle", required=True, help="quelleId aus konfig/quellen.json")
    ap.add_argument("--limit", type=int, help="höchstens N Abschnitte")
    ap.add_argument("--modell", default=STANDARD_MODELL, help="Lehrer-Modell (Name wie im LM-Studio-Server)")
    ap.add_argument("--anbieter", choices=["lmstudio", "cloud"], default="lmstudio")
    ap.add_argument("--url", default=benchmark.LMSTUDIO_URL)
    ap.add_argument("--lauf", help="Name des Laufs (Ordner unter daten/destilliert/)")
    ap.add_argument("--seed", type=int, default=SAAT, help="Saat der Abschnittsauswahl")
    ap.add_argument("--parallel", type=int, default=1)
    a = ap.parse_args(argv)
    adapter = benchmark.LmStudio(a.modell, a.url) if a.anbieter == "lmstudio" else benchmark.Cloud(a.modell)
    try:
        p = lauf(a.quelle, a.limit, adapter, a.modell, a.anbieter, a.lauf, a.seed, a.parallel)
    except (AbflussVerboten, benchmark.AbflussVerboten) as exc:
        print(f"abgelehnt: {exc}", file=sys.stderr)
        return 3
    except benchmark.CloudGesperrt as exc:
        print(f"gesperrt: {exc}", file=sys.stderr)
        return 4
    except (KeyError, FileNotFoundError) as exc:
        print(f"Fehler: {exc}", file=sys.stderr)
        return 2
    print(json.dumps({k: p[k] for k in ("lauf", "modell", "abschnitte")} | {"beispiele": {k: p["beispiele"][k] for k in
          ("erzeugt", "verworfen_je_pruefung", "verworfen", "behalten")}}, ensure_ascii=False, indent=2))
    return 0
