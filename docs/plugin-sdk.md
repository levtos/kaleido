# Ein Plugin mit dem Kaleido-SDK entwickeln

## Gemeinsames Designsystem

Neue Ansichten können die Mantine-Bausteine über den Export `Mantine` aus
`@kaleido/design-system` verwenden. Der Host stellt Provider, Styles und das
gemeinsame Erscheinungsbild bereit. Importiere weder eine zweite React- oder
Mantine-Instanz noch externe Styles in die Modulansicht.

Der Laufzeitvertrag 0.2.0 bleibt additiv. Die bisherigen Komponenten,
Farbvariablen und CSS-Klassen bleiben für bereits ausgelieferte Ansichten
verfügbar. Die Browser-CI lädt dafür die unveränderte Luma-Ansicht von beta.13.

## Dashboard-Konfigurationen

Benannte Prisma-Verträge mit einem veröffentlichten Wert können als Quelle
gewählt werden. Die Kurzansicht verwendet die bestätigte Consumer-Publikation.
Der Verlauf fragt bei vorhandenem Prisma-Admin-Lesepfad die jüngsten
Veröffentlichungen des bereits verfügbaren Vertrags ab. Kaleido zeigt
lediglich die gelieferten Zeiten und Werte. Ohne Zugriff bleibt der Verlauf
im Dashboard als nicht verfügbar erkennbar.

Ein Plugin kann im Manifest unter `dashboard` bis zu 16 Elemente anbieten.
Jedes Element hat eine Kennung, einen verständlichen Titel (`label`) und
eine Darstellung (`status`, `progress` oder `timeline`). In
`Evaluation.dashboard` liefert das Plugin zur gleichen Kennung einen
aktuellen `headline` und optional `detail`. Fortschritt verwendet
`progress` von 0 bis 100. Ein Verlauf enthält tatsächliche `events` mit
stabiler `id`, `at` und `label`. Ohne beobachtete Historie bleibt die Liste leer.
Die Werte bleiben flüchtig. Kaleido zeigt sie im Modul und auf der Startseite
und fragt nur eingeblendete Elemente ab.

Kaleido hält die Startseite unter `home` und Modulansichten unter
`module:<Modulkennung>` auseinander. `GET /api/v1/dashboards/{scope}`
liefert Revision und Anordnung. Eine leere Konfiguration bedeutet
Standardansicht. Die Anordnung speichert Darstellungs- und Quellenkennungen
sowie die getrennten Rasterpositionen. Die Werte der Quellen bleiben bei
ihren Anbietern.

Speichern mit `PUT` verlangt die zuletzt gelesene Revision. Ein Konflikt
liefert HTTP 409. `GET .../{scope}/history` nennt frühere Revisionen
absteigend und nimmt `before` als optionalen Seitenzeiger an.
`POST .../{scope}/restore` verlangt die zuletzt gelesene Revision und
`restore_revision`. Die Wiederherstellung erzeugt eine weitere Revision.
Wähle für die Standardansicht die Revision 0.

Die Tabellen liegen im eigenen PostgreSQL-Schema `kaleido_dashboards`. Das
zentrale Migrationsregister bleibt für Kaleido beta.22 lesbar.

Der Einstieg ist ein reiner Python-Fachkern mit reproduzierbaren Eingängen. Grundlage sind [Lastenheft §4.3 und §4.7](lastenheft.md) und [K4, K5, K10, K14, K16, K19 und V1](entscheidungsakte.md). Die drei Referenzpakete sind synthetisch und bleiben standardmäßig unregistriert.

## Erste Auswertung ohne Kaleido-Server

Im Repository mit Python 3.14 und uv unter PowerShell ausführen.

```powershell
$before = $env:PYTHONPATH
try {
    $env:PYTHONPATH = 'examples/plugin-timer-probe/src'
    uv run --locked --package kaleido-sdk --no-dev --isolated python examples/replay_timer.py
} finally {
    $env:PYTHONPATH = $before
}
```

Unter Linux funktioniert der Aufruf in einer Zeile.

```sh
PYTHONPATH=examples/plugin-timer-probe/src uv run --locked --package kaleido-sdk --no-dev --isolated python examples/replay_timer.py
```

uv kann beim ersten Aufruf Build-Abhängigkeiten herunterladen. Die Auswertung selbst braucht weder Netzwerk noch Datenbank, Prisma, Home Assistant oder eine laufende Uhr. Bei gefülltem Cache funktioniert auch `uv run --offline` mit denselben Optionen.

[Das Beispiel](../examples/replay_timer.py) liest [drei Schritte](../examples/plugin-timer-probe/replay.json). Das Startsignal aktiviert die Wartezeit. Fünf simulierte Sekunden später ist die Frist erreicht. Das veraltete Signal beendet die Prüfung. Erwartete Regel-IDs sind `waiting`, `elapsed` und `idle`.

## Paket und Manifest

- [Zeitprüfung](../examples/plugin-timer-probe/) enthält ein eigenständiges Python-Paket, ein Manifest, eine SQL-Migration, ein Replay und eine vorgebaute Ansicht. Das Paket liest nur `fixture.kaleido.requested` und darf keine Aktionen ausführen.
- [Schalter](../examples/plugin-synthetic/) zeigt einen Sollwert mit optionaler Aktion und einen bewussten Verzicht auf eine Aktion. Es verwendet ausschließlich die im eigenen Manifest angegebenen logischen Ressourcen.
- Für ein neues Fachplugin zuerst die benötigten Prisma-Verträge gemäß G2 bestätigen. Das Plugin bekommt ein eigenes Repository und eine feste `producer_id`. Eine Änderung am Kaleido-Kern ist für die Registrierung nicht vorgesehen. Das SDK ist eine eigene Distribution `kaleido-sdk`. Verwende den zum Host passenden Quellstand und die exakte Version. Keine Veröffentlichung auf einem Paketindex wird vorausgesetzt.

Die SDK-Klassen [Manifest und PluginView](../sdk/src/kaleido_sdk/__init__.py) liefern über `Manifest.model_json_schema()` das JSON-Schema für `manifest.json`. Prüfe eine Datei mit `Manifest.model_validate_json(path.read_bytes())`.

| Feld | Bedeutung |
| --- | --- |
| `id`, `version`, `sdk_version` | Kleinbuchstabe gefolgt von höchstens 40 Kleinbuchstaben, Ziffern oder Unterstrichen. Plugin und SDK haben getrennte, exakte Versionen. |
| `producer_id`, `entrypoint` | Stabile Erzeugerkennung und importierbare Funktion im Format `package.module:evaluate`. |
| `inputs` | Benötigte logische Verträge und Felder mit Quellenart `prisma`. Keine Eingänge aus Entscheidungen anderer Plugins. |
| `resources` | Map von logischen Ressourcen auf ausdrücklich erlaubte Aktionen. Das Manifest vergibt keine Hoheit. |
| `config_schema`, `config_revision` | JSON Schema für das Konfigurationsobjekt und positive Versionsnummer. Pro Parameter Titel, Standard, zulässige Werte und ggf. `x-unit`, `x-group` und `x-advanced` angeben. Im Fachkern denselben Standard verwenden, falls ein optionaler Wert fehlt. |
| `storage_revision` | Positive Versionsnummer für den persistenten Zustand. Migrationen liegen in `migrations/`. Vor einer Rücknahme muss die Speicherversion passen. |
| `legacy`, `view` | Hinweis auf abzulösende Steuerung und optionale lokale Oberfläche. |
| `liefert` | Reserviert und ohne Funktion. Weglassen oder `null`. |

### Minimaler Fachkern

```python
from kaleido_sdk import Evaluation, Reason


def evaluate(inputs, configuration, state, now, feedback):
    return Evaluation(
        desired={},
        reasons=(Reason(rule_id="idle", message="Kein Auftrag."),),
        due_at=None,
        state=state,
    )
```

Produziere ein vollständiges Ergebnis für jeden erfolgreichen Aufruf. Fehlende Ressourcen widerrufen frühere Wünsche. Falls die Berechnung fehlschlägt, darfst du keinen leeren Erfolg erfinden. Die Laufzeit behandelt Fehler separat. Keine eigenen Timer, Systemuhr, Dateien, Netzwerkverbindungen oder Core-Imports im Fachkern.

- `inputs[contract][field]` enthält einen `FieldValue` mit Wert, Status, Qualität, Zeit und optionaler Frische. `since_at` wird als `since` eingelesen. Fehlende Felder bleiben abwesend. `held` muss die jeweilige fachliche Sicherheitsregel erlauben. `stale`, `unknown`, `unresolved` und `not_applicable` sind unterschiedliche Befunde. Werte nie durch erfundene Ersatzwerte bestätigen.
- `state` ist eine JSON-Map. Timer aus gespeichertem Startzeitpunkt und konfigurierter Dauer ableiten. `now` kommt vom Aufrufer. `due_at` und `Once.valid_until` erfordern Zeitzonen und werden nach UTC normalisiert.
- `Desired(value=..., action=...)` trennt Sollwert und technischen Auftrag. Wenn der Istwert bereits passt, kann `action` fehlen. `Once` benötigt eine stabile eindeutige ID, Ressource, Aktion und Gültigkeitsfrist. Der Sendeweg des Hosts prüft jede Freigabe und dedupliziert. Doppelte IDs innerhalb eines Ergebnisses sind ungültig.
- `Reason` benennt Regel-ID, verständliche Begründung und optional verwendete Eingangsreferenz und Bedarf. Die Laufzeit ordnet Korrelation und verwendete Werte zu. Keine Geheimnisse oder physischen Ziele in Gründe oder Testdaten aufnehmen.
- `feedback` trägt `correlation_id`, Ressource, Ergebnis und ggf. Grund sowie den getrennten Herkunftsbefund. Die sechs Zustände sind `sent`, `rejected`, `unknown_outcome`, `no_authority`, `paused` und `suppressed`. Die Herkunftsanmeldung unterscheidet `accepted`, `rejected` und `unknown_result`. Die Gerätewirkung wird anhand der Prisma-Daten geprüft.
- Vorrangklasse, Ziele, Einschränkungen, Facette, Messwertausgang und `Feedback.restricted` sind reserviert. Die vier Betriebszustände heißen `setup`, `active`, `paused` und `faulted`.

## Replay und Offline-Simulation

[Das Replay-Modul](../sdk/src/kaleido_sdk/replay.py) bekommt eine vertrauenswürdige reine Funktion und isoliert Eingänge, Startzustand und Ergebnis jeder Auswertung. Es hat weder einen Sendeweg noch einen Zugang zu Produktivdaten. Der Python-Aufruf ist keine Sandbox für fremden Code.

1. `Sample` erfasst Felder, Zeitpunkt, Konfiguration, Schemarevision, Rückmeldungen und optional die Herkunft einer Publikation. `simulate(evaluate, sample, starting_state, manifest=manifest)` liefert ein inertes Ergebnis für einen einzelnen Schritt.
2. `Frame` ergänzt Sollwerte mit Aktionen und erwartete Einmalaktionen. Der optionale `Checkpoint` vergleicht Folgezustand, nächste Frist einschließlich `null` und bei Bedarf die Folge der Regel-IDs. Timer sind eigene Schritte mit expliziter Uhrzeit.
3. `Scenario` speichert Ausgangszustand und Schritte. `replay(evaluate, case.frames, case.starting_state, manifest=manifest)` übernimmt den jeweiligen Folgezustand. Der erste abweichende Schritt meldet Nummer, Revision und betroffenes Feld. Mit Manifest werden zusätzlich SDK-Version, Schemarevision, deklarierte Eingänge und ausgehende Ressourcen und Aktionen geprüft. Die Konfigurationswerte selbst validiert der Host gegen das JSON-Schema.
4. `history_inputs(manifest, publication, rows)` übernimmt bereits vorliegende, bereinigte Prisma-Vertragszeilen aus einer Quelle und einer lückenlosen Epoche. Je Vertrag gilt die letzte vollständige Zeile bis einschließlich `publication_seq`. Neuere Zeilen werden ignoriert. Alte Felder werden nicht aufgefüllt. Nur deklarierte Eingänge erreichen den Fachkern. Bei Lücken neu mit bestätigtem Stand beginnen. Verwende nur eine pseudonymisierte `installation_ref`. Der Abruf der Historie bleibt eine eigene Prisma-Voraussetzung und benötigt einen freigegebenen Lesezugang.

## Einbindung im Testbetrieb

Die App enthält beide Beispiele als lokale Quellen. Die folgenden Optionen zeigen nur das zweite Testplugin für eine isolierte Installation. Es benötigt einen bestätigten Snapshot und eine ausdrückliche Aktivierung. Eine Testhoheit oder Sendefreigabe ist dafür entbehrlich.

```yaml
plugins:
  - id: timer_probe
    source: /app/examples/plugin-timer-probe
    version: "0.1.0"
    configuration: '{"delay_seconds": 5}'
```

`delay_seconds` erlaubt ganze Sekunden von 1 bis 300. Standard sind 5 Sekunden. Die Konfiguration `{}` verwendet diesen Standard. Das bestehende Schalterbeispiel hat separat `invert` mit Standard `false`. Bei einem Update bleiben die Versionsverzeichnisse getrennt. Das Host-Setup entscheidet über Installation und Rückkehr zur kompatiblen Version.

Die optionale [Ansicht](../examples/plugin-timer-probe/ui/view.mjs) exportiert eine React-Komponente als Default-Export und erhält `pluginId`, `state` und `configuration`. `state` bezeichnet hier den Betriebszustand. Verwende `react` und `@kaleido/design-system` als externe Module des Hosts. Unter `ui/` liegt ein vorgebautes ES-Modul mit einfachem Dateinamen wie `view.mjs`, ohne URL oder Unterpfade. Für das Laden ist der separat geprüfte [Kaleido-Host](https://github.com/Levtos/kaleido/issues/14) mit passender Designsystem-Version erforderlich. Siehe auch [UI Kit](ux/README.md).

## Kanäle, Ansicht und Ereignisse

Das [Kanalbeispiel](../examples/plugin-channel-probe/) enthält Paket, Manifest,
Migration und ES-Modul. Die App registriert es nicht automatisch.

| SDK | Umfang |
| --- | --- |
| 0.1.0 | Verträge ohne Kanäle und Ereignisse |
| 0.2.0 | zusätzlich `resource_templates`, Ansicht und Ereignisse aus der Ansicht |
| 0.3.0 | zusätzlich Ereignisse aus Prisma (`prisma` im Manifest) |
| 0.4.0 | zusätzlich flüchtige Farbquellen und Fachtabellen |
| 0.5.0 | zusätzlich ein eigenes Symbol (`icon`), ab Kaleido `0.1.0-beta.12` |

Alle fünf Versionen lassen sich installieren. Die Abhängigkeit in `pyproject.toml`
muss zur `sdk_version` im Manifest passen. Andere SDK-Versionen scheitern bei der
Installation. Fachkerne behalten die fünf
Argumente. Mit `resource_templates`, `events`, `data_tables` oder `color_sources` wird `inputs` eine
`Snapshot`-Sicht. Das bisherige Lesen von Vertragsfeldern bleibt möglich.

### Eigenes Symbol ab SDK 0.5.0

```json
{"sdk_version": "0.5.0", "icon": "assets/logo.png"}
```

Kaleido zeigt das Bild in der Leiste neben dem Namen des Plugins.

- `icon` ist ein Pfad im Paket, direkt unter `assets/` oder `ui/`, mit einfachem
  Dateinamen aus Buchstaben, Ziffern, `_` und `-`.
- Nur PNG, höchstens 256 KiB und höchstens 1024 × 1024 Pixel. Am besten
  quadratisch mit durchsichtigem Hintergrund, lesbar bei 24 px in hell und dunkel.
- Fehlt die Datei oder passt sie nicht, läuft das Plugin trotzdem und Kaleido
  zeigt das neutrale Symbol.
- Ab `0.5.0` steht auch `kaleido-sdk==0.5.0` in `pyproject.toml`. Ein älteres
  Kaleido lädt das Paket nicht.

### Belegung und Auftrag

Deklariere je Vorlage `services` und `fields` einschließlich `actual` und
`origin`. Das Konfigurationsschema beschreibt die Liste `resources`, zum Beispiel
`[{"template":"adjustable","resource":"fixture.r00"}]`. Die leere Liste ist gültig.
Die aufgelöste Belegung steht unter `inputs.resources`. Die Felder gehören zur
selben Beobachtung mit `binding_ref`, `observation_ref` und `observed_at`.
Ohne Beleg gibt es keinen erweiterten Versand.

`resource` ist die Kennung eines Lampenvertrags (`resource.light`) in Prisma ab
1.3.0. Diese Felder stehen zur Wahl:

| Feld | Inhalt |
| --- | --- |
| `actual` | `snapshot` der Lampe: `power` und je nach Lampe `brightness`, Farbe und Zeitpunkte |
| `origin` | `manual` oder `automatic` |
| `reachable`, `observed_at`, `observation_id`, `producer_id` | wie in Prisma veröffentlicht |

Beachte drei Fälle:

- **Herkunft `unknown` ist normal.** Prisma kennt sie nach jedem Neustart und nach
  jeder vollen Aktivierung nicht, und kurz nach einer Schaltung noch nicht. Merke
  dir eine erkannte Handbedienung deshalb selbst im `state` und lösche sie nie
  wegen `unknown`. Die Funktion `settled` im Kanalbeispiel zeigt das.
- **Kein Eintrag in `inputs.resources`** heißt nicht erreichbar oder Ziel nicht
  aufgelöst. Es heißt nicht „aus“.
- **Das physische Ziel** bekommt ein Plugin nie. `binding_ref` bleibt gleich,
  solange die Ressource auf dasselbe Ziel zeigt.

```python
# Vorgang und Versuchsnummer kommen aus dem fachlichen Zustand.
action = Action(service="light.turn_on", data={"brightness": 120, "transition": 1})
first = Desired(value=120, request_id="scene:7:1", action=action)
keep = Desired(value=120, request_id="scene:7:1")
cancel = Desired(value=120)
```

Gib in aufeinanderfolgenden Auswertungen jeweils nur den passenden Eintrag
im vollständigen Soll zurück. Die Kennung darf nie für einen anderen Versuch
verwendet werden. Auch bei unverändertem Soll beendet `cancel` den wartenden
Auftrag. Einmalaktionen behalten ihre eigene ID und UTC-Frist. Pro belegtem
Kanal und Schritt höchstens eine Aktion. Für das direkte Lichtprofil gelten
die [erlaubten Schlüssel](design-k-e.md) aus §3. Der Host setzt das Ziel.

Bei fehlender Antwort werte `feedback`, `inputs.guards` und die frischen
Prisma-Felder gemeinsam aus. Nur der Fachkern bewertet Qualität, Frische,
Herkunft und Wirkung. Bei bestätigter neuer Beobachtung kann er
`ReleaseGuard(resource=key, attempt_id=guard.attempt_id, binding_ref=channel.binding_ref, observation_ref=channel.observation_ref)`
mit Begründung in `Evaluation.releases` liefern. Im selben Schritt keine
Aktion und keine fortgeführte Kennung für diesen Kanal. Setze weiterhin eine
Prüffrist. Die Freigabe erzeugt keine Wiederholung.

### Lampen und Rollos aus einer Liste wählen

Ab Kaleido `0.1.0-beta.11` muss niemand mehr eine Kennung abtippen. Die Liste
enthält die aktiven Verträge eines Typs aus Prisma: `resource.light` oder
`resource.cover`. Sie zeigt den Namen und klein darunter die Kennung. Dein
Plugin speichert weiterhin nur die Kennung, deshalb überlebt die Auswahl einen
Gerätetausch in Prisma.

**In der eigenen Ansicht** reicht Kaleido die Komponente `DevicePicker` als
Eigenschaft durch. Sie fehlt in älteren Versionen, halte deshalb ein
Eingabefeld bereit:

```js
export default function Settings({configuration, readOnly, DevicePicker}) {
  // …
  return DevicePicker
    ? h(DevicePicker, {label: "Gerät der Lampe 1", type: "resource.light",
        value: resource, exclude: otherResources, disabled: readOnly, onChange})
    : h(Input, {"aria-label": "Gerät der Lampe 1", value: resource,
        onChange: event => onChange(event.target.value)});
}
```

| Eigenschaft | Bedeutung |
| --- | --- |
| `value`, `onChange` | die Kennung als Text, leer ohne Auswahl |
| `label` | Name des Feldes für Bildschirmleser |
| `type` | `resource.light` (Vorgabe) oder `resource.cover` |
| `exclude` | Kennungen, die schon an anderer Stelle gewählt sind |
| `disabled` | sperrt das Feld |

**Im allgemeinen Einstellungsformular** bekommt ein Textfeld die Liste über das
Schema: `{"type": "string", "title": "Leselampe", "x-contract": "resource.light"}`.

Unter der Auswahl steht, ob dein Plugin das Gerät nach der Hoheitsliste schalten
darf. Das physische Ziel verlässt den Host nicht. Namen liefert Prisma ab
`2.0.0b3`, vorher steht dort der Gerätename aus Home Assistant oder die Kennung.
Kaleido fragt die Namen erst ab, wenn die Liste geöffnet wird, und nur mit der
Hälfte des Abfragekontingents. Bei sehr vielen Geräten erscheinen sie deshalb
nach und nach.

### Ansicht und Ereignisse

Die [Beispielansicht](../examples/plugin-channel-probe/ui/view.mjs) nutzt die
Host-Props. `submitEvent(kind, payload, id)` verlangt pro Bedienung eine
stabile Kennung. Der Typ muss im Manifest mit geschlossenem Objektschema
und `ttl_seconds` stehen. Der Host vergibt Reihenfolge, Zeit und Epoche.
`eventStatus(id, epoch)` liest den Beleg. Bei unklarer Antwort dieselbe
Kennung prüfen. 202 bedeutet Annahme. Der Fachkern verarbeitet alle
`inputs.events` der Reihe nach. Der Host speichert ihren Verbrauch zusammen
mit dem Ergebnis. Nach einem Sitzungswechsel werden alte Eingaben verworfen.
Pro Modul sind höchstens 64 offene Ereignisse zulässig, pro Auswertung bis zu
acht im Rahmen der 128 KiB. 429 bedeutet ausgelastet. Keine automatische Schleife.

`lastDecision` liefert logisches Soll und Gründe. `execution` liefert getrennte
Rückmeldungen. Beim ersten Bearbeiten `revision` mit dem Entwurf festhalten.
`saveSettings(draft, baseRevision)` speichert das ganze Objekt über denselben
Dienst wie das Schemaformular. Bei Konflikt den Entwurf behalten und den
neuen Stand prüfen. Beachte `readOnly`. Die Host-Grenze bleibt Ingress.

### Taster und Bewegung aus Prisma

Ab SDK 0.3.0 nennt eine Ereignisart mit `prisma` ihre Quelle:

```json
"events": {
  "room_button": {
    "ttl_seconds": 30,
    "payload_schema": {
      "type": "object",
      "additionalProperties": false,
      "required": ["button", "gesture"],
      "properties": {
        "source": {"type": "string"},
        "button": {"type": "string"},
        "gesture": {"type": "string"}
      }
    },
    "prisma": {"stream": "button"}
  },
  "hall_motion": {
    "ttl_seconds": 10,
    "payload_schema": {"type": "object", "properties": {"active": {"type": "boolean"}}},
    "prisma": {"stream": "motion", "contract": "fixture.hallway"}
  }
}
```

- `button` liefert alle Taster. `motion` braucht einen aktiven Vertrag vom Typ
  `presence.hallway`. Je Strom ist eine Ereignisart erlaubt.
- Nur Felder, die unter `properties` stehen, erreichen das Plugin.
- Die Ereignisse stehen wie die aus der Ansicht in `inputs.events`, mit
  `source: "prisma"`. `order` gilt über beide Quellen hinweg.
- Ein Ereignis gilt höchstens 30 s, mit kleinerem `ttl_seconds` kürzer.
- Beim Aktivieren kommt nichts Altes nach. Verpasst Kaleido Ereignisse, wertet es
  das Plugin mit dem aktuellen Stand aus und vermerkt die Lücke im Journal.
- Nach einer Unterbrechung zu Prisma, einem Neustart von Prisma, einer Pause oder
  neuen Einstellungen verfallen offene Ereignisse.
- Eine Ansicht kann solche Arten nicht einreichen (HTTP 400).

Mit einem aktiven Vertrag vom Typ `sleep.flow` liest Kaleido sofort nach jedem
Tastendruck. Ohne ihn fragt es die Taster alle zwei Sekunden ab.

### Replay

In `Sample.context` bzw. `Frame.context` gehören die protokollierten
`events`, `resources` und `guards`. Verwende die tatsächlich eingesetzte
Konfiguration und die ursprüngliche Auswertungszeit. Neben Soll, Kennungen
und Einmalaktionen vergleicht Replay die `releases` und auf Wunsch `reasons`.
Mit Manifest prüft Replay bei jedem Ereignis Art, Quelle und Strom, bei
Ereignissen aus Prisma auch die Feldnamen. Der Strom heißt `button` oder
`motion.<Vertrag>`. Es gibt keinen Zugriff auf Prisma oder Home Assistant
während des Replays.

## Prüfungen

```sh
uv sync --locked
uv run --locked pytest tests/test_sdk_contract.py tests/test_sdk_replay.py tests/test_plugin_view.py tests/test_reference_plugins.py
uv build --wheel --no-sources --out-dir dist ./sdk
uv build --wheel --no-sources --out-dir dist ./examples/plugin-timer-probe
```

Der Browser-Durchlauf verwendet den gebauten Host und eine frische, isolierte PostgreSQL-Datenbank `kaleido_browser` auf `127.0.0.1`. Setze `KALEIDO_BROWSER_DB_PORT` auf den Port des Testservers. Starte aus `frontend/` nach `uv sync --locked`, `npm ci`, `npm run build` und `npx playwright install --only-shell chromium` den Lauf mit `npm run test:host`. CI startet dafür einen eigenen PostgreSQL-Dienst.

Die Tests prüfen unter anderem zwei reale Worker-Prozesse mit synthetischen Eingängen, Fristablauf, getrennte Entfernung, Versionswechsel, ungültige Pakete, Rückgriff auf die vorige lokale Version und unveränderte Offline-Eingaben. Ein produktiver Rollback setzt zusätzlich kompatible Datenbank- und Zustandsrevisionen sowie die gesonderte Abnahme voraus.

### Senderate im Add-on

Mit diesen beiden ganzzahligen Optionen begrenzt du die Last für Home Assistant.

| Option | Standard | Bereich | Wirkung |
| --- | ---: | ---: | --- |
| `dispatch_min_interval_ms` | 300 | 100–10000 | Mindestabstand in Millisekunden je Zielkanal |
| `dispatch_max_per_second` | 20 | 1–50 | Sendungen pro Sekunde über alle Plugins zusammen |

Ein Dienstaufruf und seine Herkunftsanmeldung zählen zusammen als eine Sendung.
Auch Einmalaktionen (`Once`) verbrauchen jeweils eine Sendung. Der gemeinsame
Token-Bucket hält höchstens eine Sendung bereit. Bei 20 pro Sekunde wird er
nach 50 ms wieder voll. Leerlauf baut keinen Vorrat auf.

Während ein Kanal wartet, können andere Kanäle senden. Ein neuer Sollauftrag
ersetzt den wartenden desselben Kanals. Der letzte gültige Auftrag bleibt bis
zur nächsten Sendemöglichkeit erhalten. Eine Einmalaktion behält ihre eigene
Kennung und Ablaufzeit. Hoheit, globale Sendesperre und unklare Ausgänge
gelten auch nach dem Warten. Die Grenzen sind Höchstwerte. Die tatsächliche
Rate hängt unter anderem von den Antwortzeiten ab.

## Farbquellen ab SDK 0.4.0 (#32)

Das Manifest nennt nur logische Namen, etwa `"color_sources": ["screen"]`.
In der App ordnest du unter `color_sources` je Zeile die Plugin-ID (`plugin`),
den Namen (`source`) und den Sensor Farbraster (`entity`) zu. Trage den Sensor
nicht als Sendeziel ein. Nur ein angemeldetes und zugeordnetes Plugin erhält
Messwerte. Die Zuordnung bleibt in der Installation.

Neben `evaluate` exportiert dasselbe Modul die reine Funktion
`measure_colors(source, grid, inputs, configuration, state)`. Sie erhält je
Quelle ein `ColorGrid` mit `sample` und `pixels` (32 × 18 Zellen von links
oben, je drei sRGB-Bytes). Die übrigen Argumente entsprechen den Eingängen
der Auswertung vor der Messung. So kann das Plugin über die aktuelle
Titelreferenz und die Einstellungen seine Messfelder wählen. Es liefert
eine Abbildung aus logischen Namen auf RGB-Tripel von 0 bis 255. Kein I/O.

Bei `ready` und `black` misst das Plugin. Bei `inactive` und `error` bleibt die
Farbmenge leer. Fehlende oder ungültige Daten erscheinen als `error` ohne
Sequenz und Aufnahmezeit. `evaluate` sieht in `inputs.colors[source]` das
`ColorSample` mit `state`, `sequence`, `captured_at` und `colors`. Nur dieses
Ergebnis steht im Journal und im Replay-Kontext. Pro Quelle gilt der letzte
empfangene Stand. Während einer Auswertung eintreffende Raster wecken das
Plugin einmal für die nächste Auswertung. Der Versand läuft weiter.

## Live-Bild anfordern ab SDK 0.8.0

Gib in jeder vollständigen Auswertung die jetzt benötigten Live-Quellen an,
zum Beispiel `Evaluation(..., color_demand=("screen",))`. Die Namen müssen
in `color_sources` stehen. Melde den Bedarf auch dann, wenn noch kein Bild da
ist. Eine leere Liste beendet den Bedarf. Bildfolgen brauchen keine Freigabe.

Kaleido bündelt den Bedarf aller Plugins. Es findet den Schalter „Aktiv“ an
demselben Bildfarben-Gerät wie das verbundene Farbraster. Ist Schalten erlaubt,
schaltet der Host die Quelle bei Bedarf ein. Sobald kein Plugin sie mehr
braucht, wartet Kaleido rund 30 Sekunden. Es schaltet die Quelle nur aus,
wenn Home Assistant noch dieselbe Einschaltung durch Kaleido bestätigt.
Kaleido protokolliert die Schaltversuche im Journal. Nach einem Neustart zählt
der neue Bedarf. Die Schaltfreigabe und der Nachweis früherer Einschaltungen
liegen im persistenten Speicher der App.

## Live-Bild auf einer Plugin-Seite ab beta.21

Die Ansicht kann `readLiveColor(source, signal)` aufrufen. Verwende nur einen
logischen Namen aus den eigenen `color_sources`. Solange die Ansicht sichtbar
ist, frage etwa jede Sekunde ab. Brich die Abfrage beim Verlassen ab. Der Host
lässt den Seitenbedarf nach vier Sekunden ohne Abfrage auslaufen und nutzt
danach denselben Nachlauf wie für den Bedarf des Fachkerns.

Die Antwort enthält `state`, `captured_at` und `pixels`. Bei einem Bild enthält
`pixels` die 1.728 sRGB-Bytes in Base64, links oben beginnend. Fehlt die
Verknüpfung, ist der Zustand `unlinked`. Die Antwort bleibt flüchtig und wird
mit `Cache-Control: no-store` geliefert. Verwende das Raster nur zur Vorschau.
Es gehört in keine Einstellungen, Ereignisse, Diagnose, Journale oder Replays.

## Eigene Fachtabellen ab SDK 0.4.0 (#27, B4)

Das [Referenzplugin](../examples/plugin-data-probe/) deklariert
`"data_tables": ["samples"]` und legt per eigener SQL-Migration eine
Tabelle je Fachmodul im Plugin-Schema an. Tabellen haben die Spalten
`key text PRIMARY KEY, value jsonb NOT NULL`. Der Wert ist ein JSON-Objekt.
Verwende kleine logische Schlüssel, etwa einen undurchsichtigen Schlüssel
je Vorgang oder eine Kombination aus Revision und Position. Keine Bilder,
Raster, physischen Adressen, Klartexttitel oder Kopien der Prisma-Historie.

1. Im Modul von `evaluate` erhält die reine Funktion
   `select_data(inputs, configuration, state, now, feedback)` den aktuellen
   Auswertungsstand ohne Fachdaten und Farben. Sie liefert beispielsweise
   `DataRequest(tables={"samples": ("item_7",)})`. Kein SQL und kein I/O.
2. Der Host lädt nur die benannten Schlüssel in einer konsistenten
   Leseansicht. Fehlende Zeilen fehlen im Ergebnis. Die Tabelle bleibt als
   leere Abbildung sichtbar. Das gesamte Worker-Paket bleibt auf 128 KiB
   begrenzt. Teile größere Folgen in kleine Abschnitte auf.
3. Sowohl `measure_colors` als auch `evaluate` können jetzt
   `inputs.data["samples"].get("item_7")` verwenden. Damit lassen sich auch
   Messfelder je Titel auswählen. Das Journal enthält die verwendeten Zeilen
   unter `context.data`. Ein Offline-Replay braucht keine Datenbank.
4. Über `Evaluation(writes={"samples": {"item_7": {"visits": 1}}}, ...)`
   legt das Plugin eine Zeile an oder ersetzt ihren Wert. Weglassen lässt
   die Zeile unverändert. Zustand, Fachdaten, Ereignisse und Journal werden
   gemeinsam bestätigt oder vollständig verworfen. Ein Replay prüft
   `Frame.writes` ohne etwas zu speichern.

Zum Wechsel des Speicherstands und zum [Rückweg](speicherstand.md).

## Verknüpfungen ab SDK 0.6.0

Entscheidung [Kaleido #52](https://github.com/Levtos/kaleido/issues/52). Der Host gruppiert
`InputRef` nach logischem `contract`. Gib pro Feld `display_name`, `contract_type` und
`required` an. Bei optionalen Zusatzfeldern genügt für den Vorschlag das Vorhandensein
aller Pflichtfelder. Ohne bekannte Art gibt es keine Vorschläge. Ein Bewegungsereignis mit
demselben logischen Namen folgt der Wahl. Der Fachkern erhält die logischen Schlüssel.
Im Journal dokumentiert `input_contracts` die Übersetzung. Die Reihenfolge ist eigene Wahl,
sonst passender identischer Name, sonst genau ein passender Vertrag bekannter Art.
Ab beta.19 speichert der Host diese Wahl. Mehrere Treffer bleiben offen.
Ab beta.21 erlaubt `auto_select: false` bei einem Input nur die eigene Wahl
oder den gleichnamigen Vertrag. So wird etwa „Dunkelheit draußen“ nicht
versehentlich mit „Raum dunkel“ verbunden.
Gruppenplätze werden nie automatisch vergeben. Für lightgroup.slot_01 bis slot_12
liefert die Ansicht über `lightGroups` alle Gruppen mit `id`, `name`, `members` und dem
internen Schlüssel `slot` bei Auswahl. Zeige nur Namen an. `await selectGroup(id, true)`
belegt einen freien Platz, `false` löst die Verknüpfung. Der Host setzt die Plugin-ID
und prüft Revision und Vertrag wie auf der Seite Verknüpfungen. Fehlt die eigene Wahl später in Prisma, gibt es keinen
Rückgriff auf einen anderen Vertrag.

`color_sources` bleibt eine Liste. Optional enthält `color_info` für jeden Namen ein
`LinkInfo` mit denselben Hinweisen. Der Host erkennt die Farbraster von image-colors am
Sensorformat v1 (32 × 18). Ohne eigene Wahl gilt die bisherige Zuordnung.
Ansichten mit Link-Metadaten erhalten `links` mit logischem Schlüssel, Bezeichnung,
Zustand, Pflichtangabe und Art sowie `lampNames` für die Lampenauswahl. Bei fehlender
Verbindung sind diese Angaben unbekannt.

Die Tabelle `plugin_links` hat eine eigene Schreibrevision. Der Host serialisiert
Änderungen mit Auswertung, Ereignisannahme und Versand. Er verwirft veraltete Aufträge
und wechselt die Ereignissitzung. Speichern startet keine Schaltung. Die nächste reguläre
Auswertung verwendet den neuen Stand.

## Bildfolgen mit SDK 0.7.0

Deklariere sequence_sources als Liste eigener Messplätze und füge [die beiden Tabellen](sequence-tables.sql) mit einer neuen Plugin-Migration hinzu. retained_sequences benennt unverlierbare Schlüssel. Verwende die Tabellen ausschließlich über die folgende Schnittstelle.

GET /api/v1/plugins/{name}/sequences liefert Metadaten ohne Raster. PUT verwendet denselben Ingress und Anforderungsmarker wie Einstellungen. Sende JSON mit plugin, key und revision (beim Anlegen 0, sonst letzte bestätigte Revision). Beim Anlegen sind name und frames nötig. frames ist die geordnete Liste der Raster als Base64 aus jeweils 1728 sRGB-Bytes. Optional interval_ms (15000, mindestens 1000) und fade_ms (höchstens Intervall, Vorgabe bis 5000). Für Änderungen sende nur betroffene Felder. Ersetze eine Folge durch erneute Angabe von frames. Zum Löschen sende delete=true. Veraltete Revision ergibt 409. Ein Upload bleibt unter 16 MiB, die Anzahl gespeicherter Folgen ist frei.

select_data liefert DataRequest(tables={}, sequences={"preview": SequencePick(key="example",elapsed_ms=12000,loop=True)}). Der Host liest je Platz höchstens eine Position. Bis zu sechs Plätze je Auswertung. Mit SequencePick.duration_ms lässt sich die Dauer bis zum letzten Bild unabhängig von der gespeicherten Folge setzen. Mindestens 1000 ms je Schritt, Überblendung höchstens ein Schritt. Bei Plugins mit Bildfolgen wechselt inputs.activation bei erneuter Aktivierung, auch beim Neustart. Nur measure_colors erhält das Raster. In inputs.colors steht pro Platz die Messung mit frame (revision, index ab null, count, interval_ms, fade_ms, remaining_ms bis zum nächsten Wechsel oder 0 für ein stehendes Bild). Ohne Auswahl oder bei fehlender Folge ist der Status error. Der Schlüssel und der Name der Folge werden nicht über den Messweg protokolliert.

## Eigenständige Modulansichten ab beta.15

Ein Plugin kann mehrere Quellen im eigenen Build zu einer lokalen ES-Datei unter 1 MiB zusammenführen. Prüfe das reproduzierbare Ergebnis in CI und Release. Die Import-Map liefert React und das Design-System. Mit `view.standalone: true` belegt die Ansicht die Inhaltsbreite und setzt ihre Reiter als Kinder der Prop `Navigation` in die Kopfzeile. Die Modulverwaltung unter Plugins enthält die Verknüpfungen, das Schemaformular entfällt nur für diese Module. Ohne die Option gilt der bisherige Aufbau.

Die Ansicht bekommt `schema`, `devices` (logische Referenz, Name, Art und Berechtigung), `host` (Verbindung, Datenstand, Versand und Sperren) und `setActive(enabled)`. Speichern und Ereignisse verwenden weiterhin die bestätigte Revision und die Hostprüfung.

- `listSequences()` und `saveSequence(change)` geben die bestätigte Metadatenliste zurück. Der Host setzt die Modulkennung.
- `previewFrame(key, revision, position)` liefert ein einzelnes gespeichertes Raster als Base64 ausschließlich zur Anzeige. Die Position zählt ab null. Eine andere Revision ergibt einen Konflikt.
- `dataPage(table, after="", prefix="", limit=12)` liefert `rows` und `next` (letzter Schlüssel oder null) aus eigenen deklarierten Fachtabellen in Schlüsselreihenfolge. Maximal 50 Zeilen und 128 KiB Nutzdaten pro Abruf. Kein Zugriff auf den internen Zustand, keine SQL-Eingabe, kein Journalzugriff.

Die Lesewege laufen über denselben Ingress wie die Einstellungen und liefern keine Bilder aus flüchtigen Quellen.

Ab beta.16 enthält das optionale Feld `host.targetState` den Statuscode der Lampenziele. `target_token_missing` bedeutet, dass der Schlüssel fehlt. Der Schlüssel selbst wird nie übertragen.

Ab beta.17 gibt `links` pro Verknüpfung zusätzlich `displayName` aus Prisma zurück. Bei fehlendem Namen bleibt der Wert leer. Für Lichtgruppen stehen in `members` die logischen Lampen. Das Plugin darf den Anzeigenamen nicht als Schlüssel verwenden.

Optional kann ein Modul mit eigener Migration `ALTER TABLE sequence_index ADD COLUMN thumbnail text;` die erste Aufnahme einer Bildfolge als kleines JPEG mit den Rastern senden. Das Feld `thumbnail` enthält Base64 ohne Präfix, höchstens 64 KiB nach dem Dekodieren. Nur die Bildordneransicht liest diese Vorschau. Ein Austausch der Raster ersetzt oder entfernt sie, eine Änderung des Namens behält sie.

## Plugin-Datei ab Kaleido 0.1.0-beta.18

Das Release enthält eine Datei mit dem Namen des Plugins und der Endung `.kaleido`. Sie ist ein ZIP-Archiv ohne Kompression (ZIP_STORED) mit höchstens 32 MiB und 2048 Dateien. Alle Dateien liegen relativ zum Projektstamm. Keine absoluten Pfade, doppelten Einträge oder Verzeichniswechsel. Enthalten sind `manifest.json`, Python-Code unter `src/`, die passenden Migrationen, die deklarierte Ansicht und das Symbol, das Laufzeitprofil und `kaleido.json`. Letztere enthält die Texte `name`, `description`, `changes` und das Levtos-Repository in `repository`. Das Archiv enthält alles, was nicht Teil des Laufzeitprofils von Kaleido ist. Es wird kein Paketmanager ausgeführt.

Der Host liest im Freigabeordner nur Metadaten und prüft das Archiv. Beim Klick wird der Dateiinhalt erneut gegen die gezeigte Auswahl geprüft. Der Host kopiert das Paket in einen privaten Bereich und prüft das Profil sowie den Start im begrenzten Worker vor einer Migration. Die Datei ist keine Sandbox. Nur vertrauenswürdige Herausgeber verwenden. Zugriffsrechte der Netzwerkfreigabe entsprechend begrenzen.

Kaleido prüft beim Start, alle zehn Minuten und auf Klick die letzten 30 GitHub-Veröffentlichungen der eingebundenen Levtos-Repositories. Beim Öffnen der Plugins-Seite sucht es, wenn die letzte Suche länger als eine Minute her ist. Die Suche behält bei einem Ausfall oder GitHub-Limit ihr letztes Ergebnis und zeigt die Wartezeit an.

Veröffentliche Plugins mit einem Tag `vX.Y.Z-beta.N`, `vX.Y.Z-rc.N` oder `vX.Y.Z`, mit passender Datei und SHA-256-Digest. Markiere Beta und Release-Kandidaten auf GitHub als Vorabversion. Für dieselbe Basisversion kommen Betas vor Release-Kandidaten und diese vor der stabilen Version. Der Download beginnt erst beim Klick. Der Host übernimmt weiterhin die gespeicherten Plugin-Einstellungen aus PostgreSQL. Bedienentscheidungen in der Oberfläche liegen unter dem privaten Plugin-Verzeichnis, getrennt von der Freigabe und den ursprünglichen App-Einstellungen.

Die optionale Komponente `PermissionPrompt` erhält die logische `resource` und holt Namen und Rechte beim Host. Der Host prüft die tatsächliche Zuordnung beim Speichern erneut und fragt die Identität des Einzelkanals in Home Assistant ab. Er ändert weder die allgemeine Sendefreigabe noch bestehende Einschaltbeschränkungen.


### Begründungen für die MCP-Diagnose

Ein Manifest kann unter `mcp_reason_messages` zu jeder Regel vollständige,
statische Meldungen zulassen. Der Host übernimmt nur Meldungen, deren Text
und Regel exakt übereinstimmen. Deklariere hier ausschließlich Texte aus dem
Modulquellcode. Begründungen, die Namen, Titel, Adressen oder andere Daten der
Installation enthalten, gehören nicht in diesen Katalog. Die Diagnose liefert
den Sollzustand und, soweit vorhanden, die zugeordneten logischen Lampenziele.

### Mindestversion des Hosts

Wenn ein Modul eine neue Host- oder Mantine-Funktion braucht, benennt es
`minimum_kaleido_version` im Manifest. Der Host prüft die Mindestversion vor
dem Laden mit der Versionsreihenfolge für stabile Versionen und Vorabversionen.

Für getrennte Begründungen je Sollwert kann ein Modul in einem bestehenden Reason unter `need.resource_reasons` eine Zuordnung von Ressource zu `{rule, message}` liefern. Der Host akzeptiert nur aktuelle Sollwerte und exakte Texttreffer aus `mcp_reason_messages`. Gleiche Begründungen werden zusammengefasst. Dadurch ändern sich die Regelkennungen für Replay und Verlauf nicht.
