# Austauschformat `rezept/1`

AP-0315. Format für Import und Export von Rezepten — identisch mit dem internen Datenmodell
(Feinkonzept AP-0206 §3), abzüglich der Laufzeitfelder `_raw`, `nameKey` und `rohstoff`.
`format` erlaubt später eine Version 2, ohne alte Dateien unbrauchbar zu machen.

## Aufbau

```json
{
  "format": "rezept/1",
  "rezepte": [
    {
      "name": "Sauerteigbrot hell",
      "kategorie": "Backen",
      "unterkategorie": "Brot",
      "quelle": "Hausrezept",
      "basisName": "Weissmehl 00",
      "basisMengeG": 1000,
      "sollgewichtG": 1600,
      "portionen": 2,
      "einheit": "Stk",
      "phasen": [
        {
          "name": "Autolyse",
          "zutaten": [
            { "name": "Weissmehl 00", "prozent": 1.0, "einheit": "g" }
          ],
          "schritte": [
            { "nr": 1, "text": "Mehl und Wasser mischen, 30 Min. ruhen lassen." }
          ]
        }
      ],
      "backprotokoll": [
        { "datum": "2026-03-15", "sollG": 1600, "istG": 1470, "notizen": "Kruste zu hell." }
      ],
      "entwicklung": null
    }
  ]
}
```

## Felder

### Wurzel

| Feld | Typ | Pflicht | Bemerkung |
|---|---|---|---|
| `format` | string | ja | muss exakt `"rezept/1"` sein |
| `rezepte` | Array\<Rezept\> | ja | mindestens 1 Eintrag |

### Rezept

| Feld | Typ | Pflicht | Bemerkung |
|---|---|---|---|
| `name` | string | ja | nicht leer; Grundlage der Namenskonflikt-Prüfung (FR-1205) |
| `kategorie` | string | ja | nicht leer |
| `unterkategorie` | string \| null | nein | Default `null` |
| `quelle` | string \| null | nein | Default `null` |
| `basisName` | string | ja | Name des Basis-Rohstoffs |
| `basisMengeG` | number > 0 | ja | |
| `sollgewichtG` | number > 0 | ja | |
| `portionen` | number > 0 | ja | |
| `einheit` | string | ja | z. B. `"Stk"` |
| `phasen` | Array\<Phase\> | ja | mindestens 1 Eintrag |
| `backprotokoll` | Array\<Backeintrag\> | nein | Default `[]` |
| `entwicklung` | Entwicklung \| null | nein | Default `null` — Struktur siehe unten. Beim Import wird die Grundform geprüft (Objekt, `versionen` als Array, je Version ein eindeutiges `v` und `phasen` als Array); sonst unverändert durchgereicht (Export → Import ist verlustfrei) |
| `arbeitszeitH`, `arbeitszeitFaktor`, `stundenlohn` | number | nein | Soll-Arbeitszeit je Charge mit Bezugsfaktor, Lohn dieses Rezepts; siehe «Arbeitszeit und Stundenlohn» |
| `bilder` | Array\<Bild\> | nein | **angekündigt** (O-24, EB-2), noch nicht ausgewertet: Bilder zum Rezept. Metadaten führt das Blatt «Bilder» in `Rezepte.xlsx`. Eine Datei ohne das Feld bleibt gültig, ein vorhandenes Feld wird beim Import heute übergangen |

### Phase

| Feld | Typ | Pflicht | Bemerkung |
|---|---|---|---|
| `name` | string | ja | nicht leer |
| `zutaten` | Array\<Zutat\> | ja | darf leer sein (z. B. reine Back-Phase ohne eigene Zutaten) |
| `schritte` | Array\<Schritt\> | ja | darf leer sein |

### Zutat

| Feld | Typ | Pflicht | Bemerkung |
|---|---|---|---|
| `name` | string | ja | nicht leer; wird beim Import gegen `Rohstoffe.xlsx` aufgelöst (§6b.3) |
| `prozent` | number > 0 | ja | Faktor, nicht Prozentzahl (`0.65`, nicht `65`) |
| `einheit` | string | ja | eine von `g`, `kg`, `ml`, `l`, `stk` |

### Schritt

| Feld | Typ | Pflicht | Bemerkung |
|---|---|---|---|
| `nr` | number | ja | fortlaufend innerhalb der Phase |
| `text` | string | ja | nicht leer |
| `sid` | string | nein | stabile Schritt-ID (LIBAR-259), je Rezept eindeutig, Buchstaben/Ziffern/`-`, höchstens 40 Zeichen. Vergibt die App beim Import und beim nächsten regulären Speichern; sie bleibt beim Umsortieren, Einfügen, Löschen, Exportieren und Importieren erhalten. Eine Datei ohne `sid` bleibt gültig |

### Backeintrag

| Feld | Typ | Pflicht | Bemerkung |
|---|---|---|---|
| `datum` | string | ja | Format `JJJJ-MM-TT` |
| `sollG` | number > 0 | ja | |
| `istG` | number > 0 | ja | |
| `notizen` | string \| null | nein | Default `null` |

### Entwicklung (AP-0311)

Entspricht der Excel-Spalte «Entwicklung (JSON)» in `Rezepte.xlsx` und der Spezifikation
AP-0203 §1.1. Fehlt die Spalte oder ist die Zelle leer, bleibt `entwicklung` `null` und das
Rezept verhält sich wie ohne Entwicklungsmodus.

| Feld | Typ | Pflicht | Bemerkung |
|---|---|---|---|
| `status` | `"entwicklung"` \| `"produktiv"` | ja | `"produktiv"` nach dem Befördern; der Verlauf bleibt erhalten |
| `zielwerte` | object | ja | je Kennzahl ein Faktor oder `null`, z. B. `hydration_pct`, `salz_pct` (AP-0312) |
| `aktivV` | number | ja | Versionsnummer der aktuell bearbeiteten Version; ohne Treffer gilt die letzte |
| `versionen` | Array\<Version\> | ja | mindestens 1 Eintrag; wird nie gekürzt |
| `versuche` | Array\<Versuch\> | ja | darf leer sein |

#### Version

| Feld | Typ | Pflicht | Bemerkung |
|---|---|---|---|
| `v` | number | ja | fortlaufend ab 1, nur `+ Neue Version` erhöht sie |
| `datum` | string | ja | Format `JJJJ-MM-TT` |
| `notiz` | string | ja | Kurznotiz, was gegenüber der Vorversion geändert wurde |
| `phasen` | Array\<Phase\> | ja | identisches Format wie `phasen` oben |
| `basisMengeG` | number \| null | nein | Basismenge der Version; fehlt sie, gilt die des Rezepts |
| `herkunft` | string \| object | nein | `"produktiv"` (Default), `"import"` oder `{ "ausV": <v> }` |

#### Versuch

Feldnamen bewusst `soll_g`/`ist_g` (Spezifikation AP-0203 §1.1) — abweichend vom
Backeintrag oben, der `sollG`/`istG` verwendet.

| Feld | Typ | Pflicht | Bemerkung |
|---|---|---|---|
| `datum` | string | ja | Format `JJJJ-MM-TT` |
| `version` | number | ja | referenziert `versionen[].v` |
| `soll_g` | number > 0 | ja | |
| `ist_g` | number > 0 | ja | |
| `bewertung` | number 1–5 | ja | |
| `erkenntnis` | string \| null | nein | Default `null` |

**Befördern** kopiert `phasen` der gewählten Version nach `phasen` des Rezepts und setzt
`status` auf `"produktiv"`. Die Versionsliste bleibt vollständig erhalten — die bisherige
produktive Rezeptur ist weiterhin als Version abrufbar.

**Grössenwarnung:** Die App warnt ab 25'000 Zeichen pro Zelle (Excel-Limit 32'767).

### Mise (LIBAR-150)

Excel-Spalte «Mise (JSON)» in `Rezepte.xlsx`, je Rezept ein Objekt (FR-210, FR-314, Entscheid
O-15 vom 15.11.2026). Sie trägt die Zeilennotizen und Mengenkorrekturen aus der Küche und ist
**nicht** Teil des Austauschformats `rezept/1` (Export und Import lassen sie weg). Sollmengen
in «Phasen (JSON)» ändert nur «Ins Rezept übernehmen» — dieser Pfad schreibt sie nie.

```json
{ "v": 1,
  "notizen":     { "0/1": "Butter weich, nicht flüssig", "1/s2": "Ofen 10 Min. früher an" },
  "korrekturen": { "0/1": 130 } }
```

| Feld | Typ | Pflicht | Bemerkung |
|---|---|---|---|
| `v` | number | nein | Schemaversion, Default `1` |
| `notizen` | object | nein | Schlüssel `"<Phase>/<Zutat>"` (Zutatenzeile) oder `"<Phase>/s<Schritt>"` (Schrittzeile), alle Indizes 0-basiert wie in `phasen`; Wert: Text |
| `korrekturen` | object | nein | Schlüssel nur `"<Phase>/<Zutat>"`; Wert: Ist-Menge in g, Zahl ≥ 0 |
| `rezeptnotiz` | string | nein | Freie Notiz je Rezept aus der Küche (Arbeitsstand «Korrekturen», LIBAR-151); fehlt, wenn leer |
| *weitere* | beliebig | nein | Schema offen — z. B. Gefässe und Hinweise des Mise-Overlays (EM-1). Unbekannte Schlüssel werden gelesen und unverändert zurückgeschrieben |

**Lesen:** Fehlt die Spalte oder ist die Zelle leer, gilt `{ "v": 1, "notizen": {}, "korrekturen": {} }`.
Ungültiges JSON, ein Array oder `notizen`/`korrekturen` als Nicht-Objekt: das Rezept lädt trotzdem,
die Zelle gilt als unlesbar und wird **nie** überschrieben.

**Schreiben** (`miseZelleSchreiben`): eTag prüfen (fremd oder fehlend → Konflikt, nichts
geschrieben) → Backup der Datei → Zelle schreiben. Fehlt die Spalte, legt der erste Schreibvorgang
die Kopfzelle «Mise (JSON)» in der ersten Spalte hinter dem genutzten Bereich an; bestehende
Zellen bleiben unberührt. Scheitert die Datenzelle nach angelegter Kopfzelle, wird die Kopfzelle
wieder geleert (Rollback). «Geändert» bleibt stehen — Notizen ändern das Rezept nicht.
Grenze 32'767 Zeichen pro Zelle (Excel).

**Korrekturen geräteübergreifend** (LIBAR-151, FR-314): Ohne Anmeldung liegen Korrekturen wie bisher
nur im `localStorage` (`libarius.korrekturen`). Nach dem ersten Laden aus OneDrive werden sie einmalig
je Rezept und Feld übernommen: Korrektur als Menge bei Faktor 1 (`ist / faktorBeiEingabe`), steht dort
schon ein anderer Wert, bleibt er (der lokale lebt in der Sicherung weiter); Rezeptnotizen bleiben
beide. Danach wird der lokale Schlüssel umbenannt zu `libarius.korrekturen.backup-<Datum>` — nie
gelöscht. Ab dann schreibt jede Änderung (1.5 s nach der letzten Eingabe) die Zelle; bei fremdem eTag
wird frisch gelesen und feldweise gemischt (eigene Änderung gewinnt nur, wo sie geändert hat).

### Ausbeute (LIBAR-154)

Excel-Spalte «Ausbeute (JSON)» in `Rezepte.xlsx`, je Rezept die frei benennbare Ausbeute-Kette
(FR-312, Entscheid 17 und O-15 vom 15.11.2026 — eigene Spalte, weicht von LIBAR-39 «keine neuen
Spalten» ab). Nicht Teil des Austauschformats `rezept/1` (Export und Import lassen sie weg).

```json
{ "v": 1, "portionG": 12, "portionName": "Zimtstern",
  "ebenen": [ { "name": "Blech", "anzahl": 50 }, { "name": "Ofenlauf", "anzahl": 3 } ] }
```

| Feld | Typ | Pflicht | Bemerkung |
|---|---|---|---|
| `v` | number | nein | Schemaversion, Default `1` |
| `portionG` | number \| null | nein | Fertiggewicht einer Portion in g, > 0; `null` = noch keine Kette |
| `portionName` | string | nein | Name der Portion («Zimtstern», «Laib»); leer → «Portion» |
| `ebenen` | array | nein | höchstens 3 Ebenen über der Portion, je `{ name, anzahl }`: `anzahl` > 0 = Einheiten der Stufe darunter je Einheit dieser Stufe (50 Zimtsterne je Blech, 3 Bleche je Ofenlauf) |
| *weitere* | beliebig | nein | Schema offen — unbekannte Schlüssel (auch in einer Ebene) werden unverändert zurückgeschrieben |

Gerechnet wird mit `Calc.ausbeuteKette` / `Calc.mengeAufEbene` (LIBAR-153): 1 Ofenlauf = 3 Bleche =
150 Zimtsterne = 1800 g.

**Lesen:** Fehlt die Spalte oder ist die Zelle leer, gilt `{ "v": 1, "portionG": null, "portionName": "", "ebenen": [] }`.
Ungültiges JSON, ein Array, `portionG` ≤ 0, mehr als 3 Ebenen oder eine Anzahl ≤ 0: das Rezept lädt
trotzdem (`ausbeute` null, `ausbeuteFehler`), die Zelle gilt als unlesbar und wird **nie** überschrieben.

**Schreiben** (`ausbeuteZelleSchreiben`, gemeinsamer Weg `jsonSpalteSchreiben` mit «Mise (JSON)»):
eTag prüfen (fremd oder fehlend → Konflikt, nichts geschrieben) → Backup der Datei → Zelle schreiben.
Fehlt die Spalte, legt der erste Schreibvorgang die Kopfzelle «Ausbeute (JSON)» in der ersten Spalte
hinter dem genutzten Bereich an; bestehende Zellen bleiben unberührt. Scheitert die Datenzelle nach
angelegter Kopfzelle, wird die Kopfzelle wieder geleert (Rollback). «Phasen (JSON)» und «Geändert»
schreibt dieser Pfad nie. Grenze 32'767 Zeichen pro Zelle (Excel).

## Prüfung

`Import.pruefen(daten)` validiert gegen dieses Schema und liefert
`{ ok: boolean, fehler: [{ pfad, meldung }] }`. `pfad` benennt Feld **und** Position exakt,
z. B. `rezepte[0].phasen[1].zutaten[2].prozent`. Schlägt die Prüfung fehl, wird nichts
übernommen (§6b.2).

## Ablauf Import (für jeden Zulieferer derselbe, §6b.2)

```
Quelle → parsen → prüfen (Schema) → Rohstoffe auflösen → VORSCHAU → übernehmen
```

- **Rohstoff-Auflösung** (§6b.3): unbekannte Zutatennamen werden gesammelt und im Dialog je
  Name zur Entscheidung vorgelegt — bestehendem Rohstoff zuordnen (wird als Alias gemerkt) oder
  als unbekannt übernehmen. Zuordnungen landen im Blatt **«Aliase»** in `Rohstoffe.xlsx`
  (Spalten `Variante`, `Zielname`, `Gelernt am`) — nicht in `localStorage`, damit sie
  geräteübergreifend wirken.
- **Regel-Auflösung** (LIBAR-47): findet sich weder über den exakten Namen noch über einen
  Alias (Vorrang: exakter Name → eingebaute `CONFIG.aliase` → Blatt «Aliase») ein Rohstoff,
  greifen zwei Regeln über optionale Spalten in `Rohstoffe.xlsx` (siehe unten). Die
  Rezeptansicht zeigt eine so getroffene Zuordnung als Hinweis (z. B. «Mehltyp Weissmehl»,
  «nächster Kakaoanteil 70 %»).
- **Namenskonflikt** (FR-1205): trifft der Import auf ein Rezept mit demselben Namen wie ein
  bestehendes, fragt die App nach — neu anlegen (eigene ID) oder als Version an das bestehende
  Rezept anhängen. Nie wird stillschweigend überschrieben.
- **Vorschau**: zeigt das Rezept genau so, wie es danach in der Rezeptansicht erscheint,
  inklusive berechneter Mengen. Ohne Vorschau kein Übernehmen (FR-1203).

### Rohstoffe.xlsx: Spalten für die Regel-Auflösung (LIBAR-47)

Beide Spalten sind optional und werden über den Kopfnamen gelesen; fehlt eine Spalte oder ist
die Zelle leer, gilt der Wert als `null` (keine Regel, Laden ohne Fehler). Von Hand gepflegt —
die App schreibt sie nie (auch nicht beim Übernehmen recherchierter Preise/Nährwerte, das nur
Preis- und Nährwertzellen samt Quelle/Stand schreibt).

| Spalte | Typ | Bedeutung |
|---|---|---|
| `Mehltyp` | Text: `Weissmehl`, `Halbweissmehl`, `Ruchmehl`, `Roggenmehl`, `Dinkelmehl`, `Hartweizen` | Auf allen Zeilen der Kategorie Mehl. Eine Zutat, die Mehl ohne Typ nennt (`Mehl`, `Farina`, `Flour`, Gross-/Kleinschreibung egal), wird dem Rohstoff mit Mehltyp `Weissmehl` zugeordnet; bei mehreren die tiefste Rohstoff-ID. |
| `Kakaoanteil (%)` | Zahl (z. B. `70`; als Excel-Prozentformat `0.7` wird auf `70` normiert) | Auf Schokoladen-/Kakaozeilen. Eine Zutat mit Schokoladenwort (`Schokolade`, `Kuvertüre`, `Couverture`, `Cioccolato`, `Chocolate`) **und** Prozentangabe wird dem Schokoladen-Rohstoff (Name enthält ein Schokoladenwort) mit dem nächsten Kakaoanteil zugeordnet; bei Gleichstand dem höheren. Ohne Prozentangabe bleibt sie unaufgelöst. |

## Arbeitszeit und Stundenlohn (M17)

### `arbeitszeitH` in «Protokoll (JSON)» (LIBAR-250, FR-508)

Kernfeld jedes Protokolleintrags, unabhängig vom Verfahren: Ist-Arbeitszeit der Charge in
Dezimalstunden (≥ 0), z. B. `{ "datum": "2026-11-24", "sollG": 2400, "istG": 2400, "arbeitszeitH": 5 }`.
Ohne Angabe fehlt der Schlüssel und die Arbeitszeit gilt als unbekannt; die App schreibt nie `0` als
Platzhalter. «Backprotokoll (JSON)» kennt das Feld nicht und bleibt unverändert.

### Soll-Arbeitszeit und Stundenlohn (LIBAR-251, FR-407, FR-408)

Drei optionale Spalten in `Rezepte.xlsx`, je Rezeptzeile. Fehlt eine Spalte oder ist die Zelle leer
oder unbrauchbar, gilt der Wert als unbekannt; das Rezept lädt trotzdem.

| Spalte | Austauschfeld | Typ | Bedeutung |
|---|---|---|---|
| `Arbeitszeit (h)` | `arbeitszeitH` | Zahl ≥ 0 | Soll-Arbeitszeit einer Charge in Dezimalstunden. Wird nicht mit dem Faktor skaliert |
| `Arbeitszeit Faktor` | `arbeitszeitFaktor` | Zahl > 0 | Faktor (Vielfaches des Grundrezepts), für den die Soll-Arbeitszeit gilt |
| `Stundenlohn (CHF/h)` | `stundenlohn` | Zahl > 0 | Lohn nur für dieses Rezept; leer = globaler Wert |

Der globale Stundenlohn steht im Blatt **«Einstellungen»** von `Rezepte.xlsx` (Spalten `Einstellung`,
`Wert`) in der Zeile `Stundenlohn (CHF/h)`. Fehlt Blatt, Zeile oder Wert, gilt die Vorgabe 40.
Fehlende Spalten und das Blatt legt die App beim ersten Speichern an, nach der Sicherung der Datei.
Vorrang: Rezept, dann globaler Wert, dann Vorgabe.

Der Export schreibt die drei Felder nur, wenn sie erfasst sind. Der globale Lohn gehört zur
Datenbank, nicht zum Rezept, und wird nicht exportiert.

## Export

Export erzeugt exakt dieses Format — einzeln (aktuelles Rezept) oder gesamt (ganzer Bestand).
Laufzeitfelder (`_raw`, `nameKey`, `rohstoff` je Zutat) werden entfernt. Ein Export, gefolgt von
einem Import derselben Datei, ergibt denselben Bestand (Rundlauf, geprüft im Selbsttest der App).

## Freitext-Zerlegung (Ausbau, FR-1209)

`Import.freitextZerlegen(text)` ist eine **regelbasierte Vorstufe**, kein Parser mit Anspruch auf
Vollständigkeit: sie erkennt Mengen mit Einheit (`250 g`, `1.5 l`, `3 Stk`), Phasenüberschriften
(kurze Zeile ohne Menge, meist grossgeschrieben oder mit Doppelpunkt) und nummerierte Schritte
(`1.`, `2)` u. ä.). Eine Zeile ohne erkennbares Muster erscheint unverändert als Schritt (nächste Nummer der laufenden Phase); Felder, die sie nicht sicher bestimmt (z. B. Bäckerprozent), bleiben leer statt geraten. Das Ergebnis geht unverändert in
denselben Prüf- und Vorschau-Dialog wie jeder andere Import.
