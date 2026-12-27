# Journal und Warum-Ansicht

Der Reiter **Journal** zeigt Entscheidungen, vorbereitete Versuche, Ausführungen, Rückmeldungen und Worker-Ereignisse. Standardmäßig erscheinen die neuesten 50 Einträge. Zeiten werden für Berlin formatiert.

## Eine Entscheidung nachvollziehen

1. Wähle einen Zeitraum und eine Ereignisart oder ein Ergebnis aus. Optional kannst du die genaue Plugin-ID und die Kennung einer Ressource angeben. Klicke auf **Filtern**.
2. Öffne eine Zeile. **Warum?** steht bei Einträgen mit Korrelationskennung zur Verfügung. Kaleido sucht dann auch außerhalb des aktuellen Filters und der aktuellen Seite nach der ursprünglichen Entscheidung desselben Plugins.
3. Vergleiche Regel-ID, Begründung, Bedarf, Eingänge, Status und Qualität mit den protokollierten Sollwerten. Ein beibehaltener Wert und veraltete Daten werden getrennt benannt. Die ursprünglichen Status- und Qualitätsangaben stehen unter **Technische Angaben**. Eine fehlende Entscheidung wird ausdrücklich benannt.
4. Prüfe Ausführungsversuche, Rückmeldungen und Herkunftsanmeldung getrennt. Der HA-Kontext verknüpft Vorgänge. Nur ein passender Prisma-Befund kann eine tatsächliche Gerätewirkung belegen. Eine manuelle Übersteuerung lässt sich aus einem einzelnen Herkunftswert nicht ableiten.

Der Zeitraum beginnt beim Anwenden des Filters um die gewählte Dauer in der Vergangenheit. Seine Untergrenze bleibt beim Blättern fest. Neue Einträge werden auf der ersten Seite ergänzt. **Filter zurücksetzen** bringt dich zum gesamten Verlauf zurück. Bei fehlender Verbindung markiert Kaleido den zuletzt bekannten Stand.

## Versuch und Ergebnis

Ab Migration 014 kennzeichnet `attempt_id` einen einzelnen Versuch. `correlation_id` verknüpft ihn mit der Entscheidung. `attempt` belegt die Vorbereitung samt Ressource und Bindung. Nur ein abgeschlossener Schreibvorgang am HA-Socket liefert `sent_at`. Erst eine gültige positive oder negative Antwort liefert `acknowledged_at`. Ein Timeout kann daher eine Sendezeit ohne Antwortzeit haben. Bei Unterdrückung vor der Übergabe gibt es keine Sendezeit. Nach einem Abbruch kann nur der Versuch stehen bleiben. Prüfe dann auch Sperre, Ist und Herkunft. Ältere Zeilen bleiben unverändert.

## Kein physisches Ziel

Das Journal nennt nie die Home-Assistant-Entität hinter einer Ressource. Entscheidungen führen unter `bindings` je Ressource eine Bindungsreferenz auf, `null` heißt „Ziel nicht aufgelöst“. Versuch, Ausführung und Rückmeldung tragen `resource`, `binding_ref` und `registry_revision`. Dieselbe Referenz bedeutet dasselbe Ziel. Sie lässt sich ohne die geheime Installations-ID nicht zurückrechnen. Welche Entität es war, siehst du in Prisma beim Vertrag der Ressource in der genannten Registry-Revision.

Zeilen aus Beta 6 und älter enthalten in der Datenbank noch `entity` und `resolved_targets`. Kaleido lässt beide Felder beim Lesen weg. Über die Ressource findest du auch diese Zeilen.

## Taster und Bewegung

Eine Entscheidung mit der Ursache „Taster oder Bewegung“ enthält die verarbeiteten Ereignisse unter `context`. Verpasste und verworfene Ereignisse stehen als Zeile der Art `worker` im Journal. `stream` nennt den Strom, `discarded` zählt je Grund: `expired` (abgelaufen), `invalid` (passt nicht zum Manifest), `overflow` (mehr als 64 offen).

## Lesende API

`GET api/v1/journal` bleibt ein relativer Ingress-Pfad. Er liefert ein Array absteigend nach Journal-ID. Ein Beispiel für eine gefilterte zweite Seite ist `api/v1/journal?plugin=synthetic&kind=feedback&before=51`.

| Parameter | Bedeutung |
| --- | --- |
| `before` | Nur kleinere IDs. Zum Blättern die letzte angezeigte ID übernehmen. |
| `plugin` | Genaue Plugin-ID, auch bei inzwischen entfernten Modulen. |
| `kind` | `decision`, `attempt`, `execution`, `feedback` oder `worker`. |
| `execution` | Einer der sechs Ausführungszustände aus dem SDK. |
| `resource` | Genaue Kennung der logischen Ressource. Findet Entscheidungen, die sie binden, und alle Zeilen zu ihr. |
| `correlation_id` | 32 kleingeschriebene Hexadezimalzeichen. Für die vollständige Spur gemeinsam mit `plugin` verwenden. |
| `since`, `until` | ISO-Zeit mit Offset oder Z. Beginn einschließlich, Ende ausschließlich. |

Alle angegebenen Kriterien gelten gemeinsam vor der Seitenbegrenzung. Doppelte und unbekannte Parameter sowie ungültige Filter führen zu HTTP 400. SQL-Werte werden als Parameter gebunden. Der Host maskiert konfigurierte Geheimnisse vor dem Speichern und erneut beim Lesen. Die API filtert zusätzlich sensible Schlüsselnamen, eingebettete Anmeldedaten und Ingress-Pfade. Plugin-Autoren dürfen keine Geheimnisse in Freitext, Begründungen oder Zustandsdaten eintragen.

## Datenbank und Prüfung

Die Migration `013_journal_filters.sql` legt drei Indizes für Korrelation, Plugin und Zeitpunkt an. Die Append-only-Trigger bleiben bestehen. Die Migration liest den Bestand und benötigt temporär Ressourcen und eine Schreibsperre. Ihr Zeitbedarf hängt von der Journalgröße ab. Die bestehende Sperre für inkompatible ältere Kernversionen gilt auch nach dieser Migration.

- `tests/test_diagnostics.py` prüft die HTTP-Grenzen, Filter und den PostgreSQL-Verlauf. Der PostgreSQL-Fall verwendet ausschließlich die separate CI-Testdatenbank.
- `frontend/tests/journal.spec.ts` prüft die mobile Ansicht, den Ingress-Unterpfad, Filter, den seitenübergreifenden Zusammenhang und Beschriftungen. Der bisherige Journaltest in `frontend/tests/ux.spec.ts` bleibt erhalten.
- Die Live-Prüfung mit realen Prisma-Befunden und der gemeinsame Diagnosetest mit Prisma bleiben offen.

## Speicherbedarf ab Migration 019 (#27, B5)

**Sichere vor der Installation die Kaleido-Datenbank. Eine ältere Version startet nach der Migration nicht mehr.**

Die erste Entscheidung mit einem Wert enthält ihn selbst. Spätere Zeilen
verweisen direkt auf diese Zeile. Das gilt pro Plugin für Konfiguration,
Eingänge je Vertrag, frühere Zustandswerte je Schlüssel sowie Ressourcen und
Sperren im Kontext. Die Prüfsumme schließt Plugin, Abschnitt und Schlüssel
ein. Die Maskierung erfolgt vor dem Vergleich. Das Journal und der neue
Index `journal_part` sind nur ergänzbar. Es gibt keine Verweisketten und keine
nachträgliche Umwandlung alter Zeilen.

Alle Filter greifen vor der Seitengrenze. Der Speicheradapter liest die
Originale der Seite mit einer Sammelabfrage und setzt den Eintrag wieder
zusammen. API, Ansicht, MCP und Offline-Replay arbeiten weiterhin mit den
bisherigen Feldern. Ein direkter SQL-Zugriff auf `payload` allein zeigt ab
jetzt nur den inline gespeicherten Teil.

**Messung mit synthetischen Daten** (PostgreSQL 16.15, 20 logische Lampen,
60 Farben, sechs Stunden im 15-Sekunden-Takt, 1.440 Entscheidungen, erster
JSON-Eintrag 38.045 Bytes). Bei identischen Entscheidungen belegten das
Journal und seine Indizes einschließlich TOAST vor der Änderung 33.325.056
Bytes, mit Verweisen und zusätzlicher Tabelle 3.653.632 Bytes (89,0 % weniger).
Die Ersparnis hängt vom Anteil wiederholter Daten ab. Für die letzte
Entscheidung wurden alle Felder verglichen und die Sollwerte per SDK-Replay
geprüft. Reproduzierbar mit `uv run python benchmarks/journal.py` und einer
eigenen lokalen Testdatenbank in `KALEIDO_TEST_DATABASE`. Die beiden
Testschema-Transaktionen werden zurückgerollt.
