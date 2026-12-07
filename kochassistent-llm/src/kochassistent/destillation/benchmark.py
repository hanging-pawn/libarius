"""Lehrer-Benchmark: mehrere Modelle destillieren dieselben Passagen, das Ergebnis wird bewertet (LIBAR-109, REQ-050/051).

  python -m kochassistent.destillation.benchmark --modell <name> [--anbieter lmstudio|cloud] [--grenze N]

Je Passage der festen Stichprobe (konfig/lehrer_stichprobe.json) geht derselbe Auftrag an das Modell
(`qa.SYSTEM` + `qa.AUFTRAG`, Temperatur und Saat fest). Ausgaben landen in
`daten/destilliert/benchmark/<modell>/ausgaben.jsonl` (fortsetzbar), die Kennzahlen in `bericht.json` daneben.

Automatische Kennzahlen je Modell:
  Schemagültigkeit   Antwort ist JSON mit `beispiele`; je Beispiel Pflichtfelder, Aufgabe, Bereich, Beleg, Stützen gültig
  Rechenfehler       jede `rechnung` im Denkweg wird nachgerechnet (`qa.rechnung_pruefen`); fehlender oder nicht
                     nachrechenbarer Ausdruck zählt als Fehler
  Schritte ohne Stütze  Denkweg-Schritte ohne gültige Stütze (art beleg/eingabe/rechnung) oder Rechnung ohne Ausdruck
  Fremdzahlen        Beispiele mit Zahlen, die weder in Passage noch Frage noch Rechnung vorkommen (Näherung für
                     eingemischtes Fremdwissen; die Quellentreue selbst prüft ein Mensch am Referenzblatt)
  Kosten, Dauer      Dauer und Tokens je 1000 Passagen; lokal 0 CHF, Cloud nach Preistabelle des Adapters

Abfluss (REQ-109): Der Cloud-Adapter lehnt jede Passage mit Rechtsstatus `geschuetzt` (oder unbekanntem Status) ab,
bevor irgendetwas gesendet wird. Er bleibt ausserdem gesperrt (`CLOUD_FREIGABE = False`), bis der Budgetentscheid
(LIBAR-110) Fertig ist.
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import hashlib
import json
import re
import sys
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from kochassistent.destillation import qa, stichprobe

PROJEKT = Path(__file__).resolve().parents[3]
AUSGABE = PROJEKT / "daten" / "destilliert" / "benchmark"
LMSTUDIO_URL = "http://127.0.0.1:1234"
TEMPERATUR, SAAT, MAX_TOKENS = 0.0, 109, 2500
CLOUD_FREIGABE = False  # bleibt False, bis LIBAR-110 (Budgetentscheid Cloud-Lehrer) Fertig ist
ERLAUBT_CLOUD = ("gemeinfrei", "offen")
SCHEMA_GRUENDE = ("fehlt:", "aufgabe", "bereich", "beleg", "befund-ohne-bedingungen", "denkweg", "stuetze")


class AbflussVerboten(RuntimeError):
    """Passage darf nicht an ein Cloud-Modell (Rechtsstatus geschützt oder unbekannt, REQ-109)."""


class CloudGesperrt(RuntimeError):
    """Cloud-Adapter ist gesperrt, bis der Budgetentscheid (LIBAR-110) Fertig ist."""


@dataclass
class Antwort:
    text: str
    tokens_ein: int = 0
    tokens_aus: int = 0


def pruefe_abfluss(passage: dict) -> None:
    status = passage.get("rechtsstatus")
    if status not in ERLAUBT_CLOUD:
        raise AbflussVerboten(f"{passage.get('id')}: Rechtsstatus «{status}» darf nicht an ein Cloud-Modell (REQ-109)")


class LmStudio:
    """Lokales Modell über den LM-Studio-Server dieses Macs (OpenAI-kompatible Schnittstelle)."""
    cloud = False

    def __init__(self, modell: str, url: str = LMSTUDIO_URL, timeout: int = 900):
        self.modell, self.url, self.timeout = modell, url.rstrip("/"), timeout

    def antworten(self, nachrichten: list[dict], passage: dict, temperatur: float = TEMPERATUR, seed: int = SAAT,
                  max_tokens: int = MAX_TOKENS) -> Antwort:
        body = {"model": self.modell, "messages": nachrichten, "temperature": temperatur, "seed": seed,
                "max_tokens": max_tokens, "stream": False}
        req = urllib.request.Request(f"{self.url}/v1/chat/completions", json.dumps(body).encode(),
                                     {"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                d = json.load(r)
        except urllib.error.HTTPError as exc:
            raise RuntimeError(f"HTTP {exc.code}: {exc.read()[:300]!r}") from exc
        text = d["choices"][0]["message"].get("content") or ""
        text = re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()  # Denkmodus-Modelle
        u = d.get("usage") or {}
        return Antwort(text, u.get("prompt_tokens", 0), u.get("completion_tokens", 0))


class Cloud:
    """Cloud-Referenzmodell. Gesperrt bis LIBAR-110; lehnt geschützte Passagen immer ab, vor jedem Senden."""
    cloud = True
    # CHF je 1 Mio. Tokens (ein, aus); mit dem Budgetentscheid eintragen
    PREIS_MIO = {"ein": None, "aus": None}

    def __init__(self, modell: str):
        self.modell = modell

    def antworten(self, nachrichten: list[dict], passage: dict, **_) -> Antwort:
        pruefe_abfluss(passage)
        if not CLOUD_FREIGABE:
            raise CloudGesperrt("Cloud-Adapter gesperrt, bis das Budget (LIBAR-110) entschieden ist")
        return self._senden(nachrichten)

    def _senden(self, nachrichten: list[dict]) -> Antwort:  # pragma: no cover - Endpunkt folgt mit LIBAR-110
        raise NotImplementedError("Cloud-Endpunkt wird mit dem Budgetentscheid (LIBAR-110) angeschlossen")


def nachrichten_fuer(passage: dict) -> list[dict]:
    auftrag = qa.AUFTRAG.format(art=qa.ARTBESCHREIBUNG[passage["art"]], stelle=passage["stelle"], text=passage["text"],
                                zusatz=qa.ZUSATZ_HISTORISCH if passage["historisch"] else "")
    return [{"role": "system", "content": qa.SYSTEM}, {"role": "user", "content": auftrag}]


def auftrag_pruefsumme() -> str:
    leer = {"art": "lehrbuch", "stelle": "{stelle}", "text": "{text}", "historisch": True}
    return hashlib.sha256(json.dumps(nachrichten_fuer(leer), ensure_ascii=False).encode()).hexdigest()[:16]


# ---------- Bewertung ----------

def bewerte_beispiel(b: dict, passage: dict) -> dict:
    """Kennzahlen eines Beispiels: Gründe aus `qa.pruefe`, Rechenfehler und Schritte ohne Stütze."""
    b = json.loads(json.dumps(b))  # pruefe normalisiert am Objekt
    gruende = qa.pruefe(b, passage)
    schritte = b.get("denkweg") if isinstance(b.get("denkweg"), list) else []
    rechnungen = fehler = ohne_stuetze = 0
    for s in schritte:
        if not isinstance(s, dict) or s.get("art") not in qa.STUETZEN:
            ohne_stuetze += 1
            continue
        if s["art"] == "rechnung":
            rechnungen += 1
            ok, _ = qa.rechnung_pruefen(str(s.get("rechnung", "")))
            if not ok:
                fehler += 1
                ohne_stuetze += 1
    return {
        "gruende": gruende,
        "schema_gueltig": not any(g.startswith(SCHEMA_GRUENDE) for g in gruende),
        "schritte": len(schritte), "rechnungen": rechnungen, "rechenfehler": fehler, "schritte_ohne_stuetze": ohne_stuetze,
        "fremdzahlen": any(g.startswith("zahl-nicht-belegt") for g in gruende),
        "ohne_beanstandung": not gruende,
    }


def werte_ausgabe(roh: str) -> tuple[bool, list]:
    """(JSON gültig mit `beispiele`-Liste, Beispiele)."""
    try:
        d = qa.json_aus(roh)
    except Exception:
        return False, []
    if not isinstance(d, dict) or not isinstance(d.get("beispiele"), list):
        return False, []
    return True, [b for b in d["beispiele"] if isinstance(b, dict)] if d["beispiele"] else []


def verarbeite(passage: dict, adapter) -> dict:
    t0 = time.monotonic()
    try:
        a = adapter.antworten(nachrichten_fuer(passage), passage)
    except AbflussVerboten as exc:
        return {"id": passage["id"], "abgelehnt": True, "grund": str(exc), "dauer_s": 0.0}
    except CloudGesperrt:
        raise
    except Exception as exc:  # Netz, Zeitüberschreitung: festhalten, weiter
        return {"id": passage["id"], "fehler": f"{type(exc).__name__}: {str(exc)[:200]}", "dauer_s": round(time.monotonic() - t0, 2)}
    dauer = round(time.monotonic() - t0, 2)
    json_ok, beispiele = werte_ausgabe(a.text)
    return {
        "id": passage["id"], "quelle": passage["quelle"], "rechtsstatus": passage["rechtsstatus"], "dauer_s": dauer,
        "tokens_ein": a.tokens_ein, "tokens_aus": a.tokens_aus, "json_gueltig": json_ok, "antwort_roh": a.text,
        "beispiele": [{"beispiel": b, **bewerte_beispiel(b, passage)} for b in beispiele],
    }


def bericht(zeilen: list[dict], adapter, anzahl_stichprobe: int, meta: dict) -> dict:
    """Alle Kennzahlen aus den Ausgabezeilen; rechnet bei jedem Aufruf neu (fortsetzbar)."""
    ok = [z for z in zeilen if "json_gueltig" in z]
    bsp = [b for z in ok for b in z["beispiele"]]
    n = len(ok)
    je = lambda x: round(x / n * 1000, 1) if n else None  # noqa: E731
    quote = lambda a, b: round(a / b, 4) if b else None  # noqa: E731
    gruende = {}
    for b in bsp:
        for g in b["gruende"]:
            k = g.split(":")[0]
            gruende[k] = gruende.get(k, 0) + 1
    tokens_ein, tokens_aus = sum(z["tokens_ein"] for z in ok), sum(z["tokens_aus"] for z in ok)
    dauer = sum(z["dauer_s"] for z in ok)
    preis = getattr(adapter, "PREIS_MIO", None)
    if getattr(adapter, "cloud", False) and preis and preis["ein"] is not None:
        kosten = round((tokens_ein * preis["ein"] + tokens_aus * preis["aus"]) / 1e6 / n * 1000, 2) if n else None
        kosten_hinweis = "Cloud nach Preistabelle des Adapters"
    else:
        kosten = 0.0 if not getattr(adapter, "cloud", False) else None
        kosten_hinweis = "lokal: keine Tokenkosten; Dauer ist der Preis" if kosten == 0.0 else "Preistabelle fehlt (LIBAR-110)"
    return {
        **meta,
        "passagen_stichprobe": anzahl_stichprobe,
        "passagen_beantwortet": n,
        "passagen_fehler": sum(1 for z in zeilen if "fehler" in z),
        "passagen_abgelehnt_rechtsstatus": sum(1 for z in zeilen if z.get("abgelehnt")),
        "schemagueltigkeit": {
            "json_gueltig_passagen": sum(1 for z in ok if z["json_gueltig"]), "json_gueltig_quote": quote(sum(1 for z in ok if z["json_gueltig"]), n),
            "beispiele": len(bsp), "beispiele_schemagueltig": sum(b["schema_gueltig"] for b in bsp),
            "beispiele_schemagueltig_quote": quote(sum(b["schema_gueltig"] for b in bsp), len(bsp)),
        },
        "rechenfehler": {
            "rechnungen": sum(b["rechnungen"] for b in bsp), "falsch": sum(b["rechenfehler"] for b in bsp),
            "quote": quote(sum(b["rechenfehler"] for b in bsp), sum(b["rechnungen"] for b in bsp)),
        },
        "schritte_ohne_stuetze": {
            "schritte": sum(b["schritte"] for b in bsp), "ohne_stuetze": sum(b["schritte_ohne_stuetze"] for b in bsp),
            "quote": quote(sum(b["schritte_ohne_stuetze"] for b in bsp), sum(b["schritte"] for b in bsp)),
        },
        "fremdzahlen": {"beispiele": sum(b["fremdzahlen"] for b in bsp), "quote": quote(sum(b["fremdzahlen"] for b in bsp), len(bsp))},
        "ohne_beanstandung": {"beispiele": sum(b["ohne_beanstandung"] for b in bsp), "quote": quote(sum(b["ohne_beanstandung"] for b in bsp), len(bsp))},
        "verwerfgruende": dict(sorted(gruende.items(), key=lambda kv: -kv[1])),
        "beispiele_je_passage": round(len(bsp) / n, 2) if n else None,
        "dauer": {"gesamt_s": round(dauer, 1), "je_passage_s": round(dauer / n, 1) if n else None, "je_1000_passagen_s": je(dauer),
                  "je_1000_passagen_h": round(je(dauer) / 3600, 2) if n else None},
        "tokens": {"ein": tokens_ein, "aus": tokens_aus, "je_1000_passagen_ein": je(tokens_ein), "je_1000_passagen_aus": je(tokens_aus)},
        "kosten": {"waehrung": "CHF", "je_1000_passagen": kosten, "hinweis": kosten_hinweis},
        "hinweis": "Quellentreue und eingemischtes Fremdwissen im engeren Sinn prüft ein Mensch am Referenzblatt "
                   "(Lehrer-Stichprobe.md); Fremdzahlen sind nur eine Näherung.",
    }


def slug(modell: str) -> str:
    return re.sub(r"[^\w.\-]+", "_", modell)


def lauf(adapter, modell: str, passagen: list[dict], aus: Path | None = None, parallel: int = 1, grenze: int | None = None,
         anbieter: str = "lmstudio") -> dict:
    aus = aus or AUSGABE / slug(modell)
    aus.mkdir(parents=True, exist_ok=True)
    pfad = aus / "ausgaben.jsonl"
    vorhanden = [json.loads(z) for z in pfad.read_text("utf-8").splitlines() if z.strip()] if pfad.exists() else []
    erledigt = {z["id"] for z in vorhanden if "fehler" not in z}
    zeilen = [z for z in vorhanden if "fehler" not in z]
    offen = [p for p in passagen if p["id"] not in erledigt][: grenze or None]
    print(f"{modell}: {len(offen)} offene Passagen (schon erledigt: {len(erledigt)})", flush=True)
    sperre = threading.Lock()
    t0 = time.monotonic()
    with pfad.open("w", encoding="utf-8") as f:
        for z in zeilen:
            f.write(json.dumps(z, ensure_ascii=False) + "\n")
        with cf.ThreadPoolExecutor(parallel) as pool:
            zukunft = [pool.submit(verarbeite, p, adapter) for p in offen]
            for i, fu in enumerate(cf.as_completed(zukunft), 1):
                z = fu.result()
                with sperre:
                    zeilen.append(z)
                    f.write(json.dumps(z, ensure_ascii=False) + "\n")
                    f.flush()
                if i % 5 == 0 or i == len(offen):
                    print(f"{i}/{len(offen)} · {time.monotonic() - t0:.0f} s", flush=True)
    meta = {
        "modell": modell, "anbieter": anbieter, "datum": date.today().isoformat(), "temperatur": TEMPERATUR, "seed": SAAT,
        "max_tokens": MAX_TOKENS, "auftrag_pruefsumme": auftrag_pruefsumme(), "stichprobe_pruefsumme": stichprobe.stichprobe_pruefsumme(),
        "parallel": parallel,
    }
    b = bericht(zeilen, adapter, len(passagen), meta)
    (aus / "bericht.json").write_text(json.dumps(b, ensure_ascii=False, indent=2), "utf-8")
    return b


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m kochassistent.destillation.benchmark", description=__doc__.splitlines()[0])
    ap.add_argument("--modell", required=True, help="Modellname wie im LM-Studio-Server (GET /v1/models)")
    ap.add_argument("--anbieter", choices=["lmstudio", "cloud"], default="lmstudio")
    ap.add_argument("--grenze", type=int, help="nur die ersten N offenen Passagen (Probelauf)")
    ap.add_argument("--parallel", type=int, default=1)
    ap.add_argument("--url", default=LMSTUDIO_URL)
    a = ap.parse_args(argv)
    adapter = LmStudio(a.modell, a.url) if a.anbieter == "lmstudio" else Cloud(a.modell)
    passagen = stichprobe.lade_stichprobe()
    try:
        b = lauf(adapter, a.modell, passagen, parallel=a.parallel, grenze=a.grenze, anbieter=a.anbieter)
    except CloudGesperrt as exc:
        sys.exit(f"gesperrt: {exc}")
    print(json.dumps({k: b[k] for k in ("modell", "passagen_beantwortet", "passagen_fehler", "schemagueltigkeit", "rechenfehler",
                                        "schritte_ohne_stuetze", "dauer", "kosten")}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
