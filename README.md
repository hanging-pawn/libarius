# libarius

Browser-App zur Rezeptverwaltung: Rezepte aus zwei Excel-Datenbanken in OneDrive anzeigen,
auf beliebige Mengen skalieren (Bäckerprozent), Kosten und Nährwerte rechnen,
Backprotokoll führen und drucken.

Der Name kommt aus dem Lateinischen: *libarius* ist der Kuchen- und Feingebäckbäcker.

**Live:** https://hanging-pawn.github.io/libarius/

## Was hier liegt

| Datei | Inhalt |
|---|---|
| `index.html` | die ganze App — HTML, CSS und JS in einer Datei, kein Build |
| `config.json` | Azure-App-ID, OneDrive-Pfade, Redirect-URI, Alias-Tabelle |

Im Repo liegen **nur App-Code und Konfiguration** — keine Rezepte, keine Nährwertdaten,
keine Tokens. Die Daten bleiben in OneDrive.

## Aufbau der App

Gemäss Feinkonzept AP-0206 §2, alles innerhalb von `index.html`:

```
CONFIG · Model · Calc · Data · Store · View · Dev · App
```

- **Calc** ist ein reiner Rechenkern ohne DOM- und ohne Netzzugriff — beim Start läuft ein
  Selbsttest gegen feste Referenzwerte, das Ergebnis steht in der Fusszeile.
- **Data** kapselt MSAL-Login und Microsoft Graph. Alles andere kennt weder Login noch Netz.

## Stand

| Bereich | AP | Stand |
|---|---|---|
| UI-Grundgerüst, Liste, Suche, Phasen | AP-0301 | steht |
| Skalierung, Einheiten | AP-0303 | steht |
| Kosten, Nährwerte | AP-0304 | steht |
| Arbeitszeit, Stundenlohn, Selbstkosten | LIBAR-250 bis LIBAR-252 | gebaut, Ablage siehe `FORMAT.md`; erstes Speichern gegen das echte OneDrive steht aus |
| Login + OneDrive laden | AP-0302 | implementiert — Abnahme (Mac + iPad) durch Gianluca aussteht |
| Backprotokoll erfassen + speichern | AP-0305 | abgenommen (Live-Test Gianluca 02.09.2026 gegen echtes OneDrive) |
| Druck / PDF | AP-0306 | implementiert — Layout/Seitenumbrüche im echten PDF-Druck nicht live geprüft, Abnahme durch Gianluca aussteht |
| Excel-Import Altdateien | AP-0316 | steht — Erkenner + Import-Dialog-Anschluss |
| Service-Schnittstelle (LLM-Import, Rohstoff-Recherche) | AP-0318 | App-Seite steht — Dienst selbst noch nicht deployt, siehe unten |
| Entwicklungsmodus — Versionen + Versuchsprotokoll | AP-0311 | abgenommen 03.09.2026 — Spalte „Entwicklung (JSON)“ liegt in Rezepte.xlsx; das erste echte Speichern gegen OneDrive steht als Restrisiko aus |
| Entwicklungsmodus — Zielwerte, Referenz-Vergleich, Substitution | AP-0312–0314 | offen |

Ohne Anmeldung läuft die App mit zwei eingebauten Beispielrezepten. Nach Anmeldung lädt sie
`Rezepte.xlsx` und `Rohstoffe.xlsx` direkt aus OneDrive (Pfade: siehe Abschnitt «`config.json` — Pfade» unten).

## Entwickeln

Kein Build, kein Paketmanager. `index.html` bearbeiten, im Browser neu laden.
Für den Login braucht es eine http-Origin — lokal etwa:

```bash
python3 -m http.server 8080     # dann http://localhost:8080
```

## Backup & Restore (AP-0305)

Vor jedem Schreibzugriff auf `Rezepte.xlsx` (Backprotokoll-Eintrag speichern, Import
übernehmen) legt die App automatisch eine Sicherungskopie in `config.json.backupOrdner`
an (der Pfad wird pro Nutzer in den Einstellungen gesetzt, Vorgabe `<Datenordner>/Backups`)
— **eine eigene Datei je Schreibzugriff** mit Zeitstempel (Europe/Zurich),
`Rezepte_backup_JJJJ-MM-TT_HH-MM-SS.xlsx` (FR-106, LIBAR-81). Eine bestehende Sicherung
wird nie ersetzt: die App lädt mit `conflictBehavior=fail` hoch; existiert der Name schon
(zweites Speichern in derselben Sekunde), versucht sie es einmal mit Suffix `_2`, sonst
bricht sie ab und schreibt nichts. Der Ordner wird bei Bedarf automatisch angelegt; er
wächst mit jedem Speichern (die App löscht nie, FR-107).

Das eigentliche Schreiben nutzt für das Backprotokoll gezielte Zell-Updates über die
Microsoft Graph Excel Workbook API statt eines Ganzdatei-Uploads (Entscheid O-9 —
Pilotbefund AP-0302: ein SheetJS-Ganzdatei-PUT verliert alle Dropdowns und die fixierte
Kopfzeile bei jedem Speichern). Vor jedem Schreiben prüft die App den `eTag` von
`Rezepte.xlsx` gegen den beim letzten Laden gemerkten Stand — hat sich die Datei
zwischenzeitlich extern geändert, bricht die App ab, meldet den Konflikt und lädt den
Bestand neu, statt blind zu überschreiben.

**Restore:** In OneDrive in den Backup-Ordner navigieren, die gewünschte Sicherung
(`Rezepte_backup_JJJJ-MM-TT_HH-MM-SS.xlsx`) öffnen, herunterladen und über die produktive
`Rezepte.xlsx` hochladen (ersetzen) — oder die Backup-Datei in OneDrive kopieren und auf
`Rezepte.xlsx` umbenennen. Backups älter als ~90 Tage bei
Gelegenheit von Hand in einen Archiv-Unterordner verschieben, nie automatisch löschen
(CLAUDE.md-Grundregel).

## Entwicklungsmodus (AP-0311)

Schema und Ablauf gemäss Spezifikation `02_konzept/AP-0203_spez_rezeptentwicklung.md` §1.1+§3.
Eine eigene Spalte **„Entwicklung (JSON)“** in `Rezepte.xlsx` trägt je Rezept `status`
(`entwicklung`/`produktiv`), `zielwerte` (Baustein 2, AP-0312, hier nicht ausgewertet),
`aktivV` (Nummer der gerade aktiven Version), `versionen[]` (v, Datum, Notiz, Phasen im
selben Format wie „Phasen (JSON)“) und `versuche[]` (Datum, Version, `soll_g`/`ist_g`,
Bewertung 1–5, Erkenntnis — bewusst snake_case wie in der Spezifikation, kein Alias des
camelCase `sollG`/`istG` aus dem produktiven Backprotokoll, dessen Schwund-Logik diese Werte
ausdrücklich nicht speisen).

**Fehlt die Spalte in `Rezepte.xlsx`** (produktiv aktuell der Fall), bleibt `entwicklung` für
jedes Rezept `null` und die App verhält sich exakt wie ohne dieses AP — die Spalte muss vor
dem ersten produktiven Einsatz von Hand ergänzt werden (rein additiv, kein Migrationsschritt
nötig). Schreibpfad identisch zu Backup & Restore oben: eTag-Konflikterkennung, Backup vor
jedem Schreiben, gezielte Zell-Updates statt Ganzdatei-PUT — „Befördern“ schreibt zusätzlich
„Phasen (JSON)“ neu, die Versionsliste selbst bleibt in jedem Fall vollständig erhalten
(nichts wird gelöscht, CLAUDE.md-Grundregel).

Workflow: **Entwicklungsmodus starten** kopiert die aktuelle Rezeptur als v1. **+ Neue
Version**/**Bearbeiten** editieren die Phasen einer Version als JSON (Prüfung wie beim
Import, `Import.phasenFehler`). **Vergleichen** zeigt die Differenz zweier Versionen
(Zutat/%/Δ, geänderte Schritte je Phase). **+ Neuer Versuch** protokolliert Soll/Ist-Gewicht
und Bewertung, unabhängig vom produktiven Backprotokoll. **Version befördern** setzt eine
gewählte Version — nach Bestätigungsdialog — als produktive Rezeptur; alle Versionen bleiben
danach als Verlauf sichtbar.

## `config.json` — Pfade

Die `config.json` im Repo trägt nur **neutrale Beispielpfade** (`rezeptePfad`, `rohstoffePfad`,
`backupOrdner` unter `/Libarius/Beispiel/…`), keine echten Ordner- oder Kontonamen. Die eigenen
Pfade trägt jede Person einmalig über das Kontomenü-Element «Andere Datenbank öffnen» ein; sie
werden **nur im Browser** (localStorage, Einstellungen) gespeichert und nie ins Repo geschrieben.
Ein im Browser gespeicherter Wert hat Vorrang vor `config.json`. Ohne eigene Pfade zeigt die App
nur den normalen Zustand «zuerst anmelden».

## Service — LLM-Import + Rohstoff-Recherche (AP-0318)

Die App kennt genau eine Aussengrenze, den Namespace `Service` (Feinkonzept §6b.5):

```js
Service.verfuegbar()                // false ohne konfigurierten Dienst
Service.rezeptAusText(text)         // -> { format:"rezept/1", rezepte:[…] }
Service.rezeptAusBild(dataUrl)      // -> dito
Service.rohstoffRecherche(namen[])  // -> [{ name, kostenProKg, quelle, stand, naehrwerte, gefunden }, …]
```

Ohne `config.json.serviceUrl` ist `Service.verfuegbar()` `false` und **jeder** zugehörige
Knopf (KI-Import im Import-Dialog, «Preise aktualisieren» im Kosten-Block) bleibt komplett
ausgeblendet — die App funktioniert vollständig ohne diesen Dienst, wie von FR-1211 verlangt.
Eine Modellantwort wird nie ungeprüft übernommen: `rezeptAusText`/`rezeptAusBild` landen wie
jeder andere Import im bestehenden Prüf-/Vorschau-Dialog aus AP-0315 (Import.pruefen() gegen
`rezept/1`); `rohstoffRecherche` landet in einem Freigabe-Dialog, geschrieben wird nur, was
dort einzeln angehakt wurde (gleiches Prinzip wie die Cowork-Recherche in AP-0317).

**Entscheid O-7 (01.09.2026):** fertiger Anbieter, dahinter eine selbst gehostete
**Azure Function** — passt zur bestehenden Azure-Anmeldung (MSAL/Graph-Login läuft bereits
über Azure) und hält den API-Schlüssel als Function-App-Einstellung, nie im Repo.

### `config.json`

```json
{
  "serviceUrl": "https://<function-app-name>.azurewebsites.net/api"
}
```

Feld weglassen oder leer lassen = kein Dienst konfiguriert.

### Vertragsformat

Die App ruft `POST {serviceUrl}/rezept-aus-text`, `/rezept-aus-bild`, `/rohstoff-recherche`
mit JSON-Body auf und erwartet JSON zurück:

| Route | Body rein | Antwort |
|---|---|---|
| `/rezept-aus-text` | `{ "text": "…" }` | `{ "format":"rezept/1", "rezepte":[…] }` — Schema in `FORMAT.md` |
| `/rezept-aus-bild` | `{ "bild": "data:image/…;base64,…" }` | dito |
| `/rohstoff-recherche` | `{ "namen": ["Weissmehl 00", …] }` | `[{ "name", "kostenProKg", "quelle", "stand", "naehrwerte":{"kcal","eiweiss","fett","kh"}, "gefunden" }, …]` |

### Referenzimplementierung (Azure Function, Node.js v4-Programmiermodell)

Dieser Code liegt **ausserhalb** dieses Repos (eigenes Azure-Function-App-Projekt) — hier nur
als Startpunkt dokumentiert. Einrichtung, Deployment und der API-Schlüssel sind Gianlucas
eigener Schritt, nicht Teil dieses Repos.

```bash
npm install @anthropic-ai/sdk zod @azure/functions
```

```js
// src/functions/rezeptAusText.js
const { app } = require("@azure/functions");
const Anthropic = require("@anthropic-ai/sdk");
const { z } = require("zod");
const { zodOutputFormat } = require("@anthropic-ai/sdk/helpers/zod");

// Schema deckungsgleich mit rezept/1 (FORMAT.md) — Pflichtfelder aus Import.pruefen().
const Rezept1Schema = z.object({
  format: z.literal("rezept/1"),
  rezepte: z.array(z.object({
    name: z.string(), kategorie: z.string(),
    unterkategorie: z.string().nullable(), quelle: z.string().nullable(),
    basisName: z.string(), basisMengeG: z.number().positive(),
    sollgewichtG: z.number().positive(), portionen: z.number().positive(),
    einheit: z.string(),
    phasen: z.array(z.object({
      name: z.string(),
      zutaten: z.array(z.object({
        name: z.string(), prozent: z.number().positive(),
        einheit: z.enum(["g","kg","ml","l","stk"])
      })),
      schritte: z.array(z.object({ nr: z.number(), text: z.string() }))
    })),
    backprotokoll: z.array(z.any()), entwicklung: z.any().nullable()
  }))
});

const client = new Anthropic(); // liest ANTHROPIC_API_KEY aus den Function-App-Einstellungen

app.http("rezeptAusText", {
  methods: ["POST"], authLevel: "anonymous", route: "rezept-aus-text",
  handler: async (request) => {
    const { text } = await request.json();
    const response = await client.messages.parse({
      model: "claude-opus-5", max_tokens: 16000,
      system: "Überführe das Rezept aus dem Nutzertext ins Format rezept/1. " +
        "Bäckerprozente nur, wenn im Text eindeutig — sonst prozent weglassen/0, nichts schätzen.",
      messages: [{ role: "user", content: text }],
      output_config: { format: zodOutputFormat(Rezept1Schema) }
    });
    if(!response.parsed_output) return { status: 502, jsonBody: { fehler: "Antwort nicht auswertbar" } };
    return { jsonBody: response.parsed_output };
  }
});
```

`rezeptAusBild` entspricht `rezeptAusText`, nur mit einem `image`-Content-Block
(`{ type:"image", source:{ type:"base64", media_type:"image/…", data:"…" } }` — die App liefert
den Data-URL direkt, `media_type`/`data` daraus abtrennen) statt reinem Text.
`rohstoffRecherche` nutzt denselben `messages.parse()`-Aufruf mit dem Websuche-Tool
(`web_search`) und einem Zod-Array-Schema für die Antwortliste — Details in der
`claude-api`-Skill-Dokumentation.

CORS auf der Function App auf die Pages-Origin (`https://hanging-pawn.github.io`) beschränken.

**Schlüssel (AP-0304).** Die `serviceUrl` steht im öffentlichen `config.json`, CORS schützt nur gegen
fremde Webseiten. Die App schickt darum bei jedem Aufruf den Header `x-service-key`. Den Wert gibt man
beim ersten Aufruf ein, er liegt nur im `localStorage` des Geräts und nie in diesem Repo. Ohne Schlüssel
bleibt der Dienst in der App gesperrt. Serverseitig nötig:

- Function-App-Einstellung `SERVICE_KEY` anlegen und in **jeder** Route zuerst prüfen:
  `if(request.headers.get("x-service-key") !== process.env.SERVICE_KEY) return { status: 401 };`
- `x-service-key` und `content-type` in CORS als erlaubte Header zulassen.
- Zahlungslimit beim Anbieter als zusätzliches Auffangnetz setzen.

Die Antwort von `/rohstoff-recherche` wird streng typisiert: Zahlen nur als JSON-Zahl ≥ 0, sonst gilt
das Feld als nicht übernommen.

## Fremdquellen (AP-0304)

Alle Skripte sind auf eine Version festgelegt und tragen `integrity` + `crossorigin`. Bei einem
Versionswechsel Adresse, Hash und (bei SheetJS) den Pfad in der Richtlinie gemeinsam ändern:
`curl -s <Adresse> | openssl dgst -sha384 -binary | base64`.

| Skript | Herkunft | Version | sha384 |
|---|---|---|---|
| `msal-browser.min.js` | npm `@azure/msal-browser` (Microsoft) über jsDelivr | 5.20.0 | `BKJ+kjoakw9D0sBwXPGRgwzJ2kKnBmmfwmmqJzegTw5TPuxu+6VTbE/y3pf/833/` |
| `msal-redirect-bridge.min.js` | dito | 5.20.0 | `Nf0V/8kJxJMYxiTWNEaGKk/HSrl+HY+4I3Z7MBd7Kw/F+wo1n9rH9s//FjfmYnIj` |
| `xlsx.full.min.js` | `cdn.sheetjs.com` (SheetJS, offizielle Quelle; npm steht auf 0.18.5) | 0.20.3 | `EnyY0/GSHQGSxSgMwaIPzSESbqoOLSexfnSMN2AP+39Ckmn92stwABZynq1JyzdT` |

Hashes vom 26.12.2026: MSAL aus dem npm-Paket, SheetJS von der CDN-Adresse (identisch mit der Datei
im dortigen Paket `xlsx-0.20.3.tgz`).

**Content-Security-Policy** als Meta-Tag (GitHub Pages erlaubt keine eigenen Header):

| Eintrag | Grund |
|---|---|
| `script-src … 'unsafe-inline'` | die App ist eine einzelne Datei; die Richtlinie begrenzt Fremdskripte und Datenabfluss, nicht Inline-Code |
| `connect-src graph.microsoft.com`, `login.microsoftonline.com` | OneDrive und Anmeldung |
| `connect-src *.1drv.com`, `*.sharepoint.com`, `*.microsoftpersonalcontent.com` | Graph leitet das Laden einer Datei (`/content`) auf diese Speicherhosts um; ohne sie lädt kein Bestand |
| `connect-src *.azurewebsites.net` | der optionale Dienst (`serviceUrl`); bei einem anderen Host hier ergänzen |
| `frame-src` | stille Erneuerung der Anmeldung |

`Report-Only` wirkt in einem Meta-Tag nicht, darum ist die Richtlinie sofort scharf. Nach einer Änderung
am Gerät prüfen: Anmelden, Bestand laden, ein Protokolleintrag speichern.

## Deployment

```bash
git add -A && git commit -m "…" && git push
```

GitHub Pages veröffentlicht `main` / root. Ein weiterer Schritt ist nicht nötig.

## Einrichtung (einmalig)

1. Repo auf GitHub anlegen (public), diesen Ordner pushen.
2. Settings → Pages → Source `main` / `/ (root)`. URL notieren.
3. Azure-Portal → App-Registrierung → Authentifizierung → Plattform **SPA** →
   Redirect-URI = die Pages-URL. Berechtigungen `Files.ReadWrite` und `User.Read`.
4. Die Pages-URL in `config.json` unter `redirectUri` eintragen.

Details: `Projekte/rezeptverwaltung/02_konzept/AP-0201_adr_hosting.md`

## Dokumentation

Lastenheft, Anforderungskatalog, User Stories und Feinkonzept liegen im OneDrive-Datenordner
des jeweiligen Nutzers — nicht in diesem Repo, weil das Repo öffentlich ist.
