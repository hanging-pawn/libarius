# Kochassistent-LLM

Unterprojekt von Libarius: ein kleines Sprachmodell, mit Wissen aus echten Kochbüchern und Fachartikeln
feinabgestimmt. Es bewertet ein Rezept (Machbarkeit, Effizienz, Verhältnisse, Technik,
Risiko) und schlägt begründete Änderungen vor. Wunsch: lokal auf dem Mobilgerät.

**Stand:** Gerüst, Anforderungsentwurf und Schema-Prüfung. Keine Daten, kein Modell.
**Anforderungen:** führend im Projekt-Vault, IDs `REQ-nnn`; hier nur der Verweis [REQUIREMENTS.md](REQUIREMENTS.md).
**Plan:** Jira LIBAR, Meilensteine M11 bis M14.

## Isoliert

Das Unterprojekt hängt nicht an der App: `index.html` und `config.json` bleiben unberührt,
die App lädt nichts aus diesem Ordner. Einzige gemeinsame Schnittstelle ist das
Austauschformat `rezept/1` ([FORMAT.md](../FORMAT.md)) als Eingabe des Modells.

## Was hier liegt

| Pfad | Inhalt | Im Repo |
|---|---|---|
| `REQUIREMENTS.md` | Verweis auf die Anforderungen im Vault, Kurzfassung | ja |
| `schema/` | Schema für Trainingsbeispiele und Ausgabeformat (Entwurf) | ja |
| `src/kochassistent/` | Pipeline: `extraktion` → `destillation` → `training` → `evaluation` (leer) | ja |
| `konfig/` | Einstellungen je Trainingslauf; `pfade.beispiel.toml` als Vorlage für die lokalen Pfade | ja |
| iCloud Drive | Kochbücher und Fachartikel (PDF, EPUB, Scans) — Pfad in `konfig/pfade.lokal.toml` | **nein** |
| `daten/` | `roh/` extrahierte Abschnitte, `destilliert/` Beispiele, `splits/` Trainings-/Testteile | **nein** |
| `eval/goldset/` | von Hand geprüfte Testfälle | **nein** |
| `modelle/` | Basismodelle, Adapter, Exporte | **nein** |

Das Repo ist öffentlich. Die Bücher liegen in iCloud Drive, alles daraus Abgeleitete bleibt
lokal — `.gitignore` in diesem Ordner sperrt es (REQ-105).

## Einrichten

- **Gerät:** iPhone 15 Pro als Referenz.
- **Training:** lokal auf dem Mac mit Unsloth Studio.
- **Pfade:** `konfig/pfade.beispiel.toml` nach `konfig/pfade.lokal.toml` kopieren und den Quellenordner in iCloud Drive eintragen.
- **Python-Pipeline:** Python ≥ 3.11, eigene Umgebung `.venv/` in diesem Ordner (per `.gitignore` nicht im Repo). Weitere Abhängigkeiten folgen mit dem Lehrer-Modell-Benchmark (REQ-050).

```bash
cd kochassistent-llm
python3.13 -m venv .venv
.venv/bin/pip install -e ".[dev]"
```

## Quelle extrahieren

```bash
.venv/bin/python -m kochassistent.extraktion G1
```

Zerlegt eine Quelle aus `konfig/quellen.json` in typisierte Abschnitte mit Fundstelle nach
`daten/roh/<quelleId>/abschnitte.jsonl` (lokal, gitignored), dazu `zahlen_abweichungen.tsv` und
`bericht.json`. TEI-Transkriptionen werden direkt gelesen, Scans (`format: scan`) laufen durch die
OCR von macOS (Vision, Fraktur-Nachkorrektur). Einheiten nach `konfig/einheiten.json` (Wert und
Herkunft je Einheit). `--stichprobe <datei.md>` schreibt das Prüfblatt mit 50 Zufallsabschnitten.

## Destillieren

```bash
.venv/bin/python -m kochassistent.destillation --quelle G1 --limit 20 [--modell <name>] [--anbieter lmstudio|cloud]
```

Das Lehrer-Modell (lokal über LM Studio) schreibt je Abschnitt höchstens ein Beispiel je Aufgabe (`bewerten`,
`aendern`, `fehlerbild`, `wissen`) im Schema. Vier Prüfungen verwerfen, was nicht in der Quelle steht: Quellen
(Beleg im Register, Stelle vorhanden, höchstens 50 gleiche Zeichen am Stück), echte Lösung (Zahlen mit Einheit,
Ursache und Abhilfe stehen im Abschnitt), Denkweg (jede Stütze vorhanden, jede Rechnung nachgerechnet), Schema.
Ausgabe nach `daten/destilliert/<lauf>/` (lokal): `beispiele.jsonl`, `verworfen.jsonl`, `protokoll.json` mit den
Zahlen je Prüfung und Aufgabe. Ein Cloud-Lehrer lehnt Quellen mit Rechtsstatus `geschuetzt` ab (Exit 3).

## Goldset und Halteliste

```bash
.venv/bin/python -m kochassistent.evaluation.halteliste --bauen      # einmalig: daten/splits/halteliste.json (nur IDs)
.venv/bin/python -m kochassistent.evaluation.goldset --tabelle       # eval/goldset/kern.jsonl prüfen, Abdeckung zeigen
.venv/bin/python -m kochassistent.evaluation.ueberschneidung         # Exit 0 nur ohne gemeinsame ID mit dem Training
```

Die Halteliste nennt Abschnitte und Rezepte des Pilotbuchs, die nie ins Training gehen; die Destillation überspringt
sie. Goldset und Halteliste bleiben lokal (gitignored), das Repo ist öffentlich.

## Trainingsbeispiele prüfen

```bash
.venv/bin/python -m kochassistent.schema_check tests/fixtures/gueltig.jsonl
```

Prüft jede Zeile einer JSONL-Datei gegen `schema/trainingsbeispiel.schema.json`, gibt je Verstoss eine Zeile mit der verletzten Regel aus und endet nur bei lauter gültigen Beispielen mit Exit 0.

## Tests

```bash
.venv/bin/pytest tests
```

Die Fixtures in `tests/fixtures/` sind erfunden, nicht aus einem Buch. `tests/erzeuge_fixtures.py` erzeugt sie neu.
