# Lastenheft Kaleido v0

Stand 10.12.2026 · Checkpoint mit Strategie E+ freigegeben durch Benni am 10.12.2026 · Autor: Claude (Sonnet)

## 0. Geltung

- Dieses Lastenheft ist der verbindliche Plan für Kaleido bis einschließlich E3. Die **Beschlüsse im Wortlaut** stehen in [`entscheidungsakte.md`](entscheidungsakte.md) (Quelle: Issue #1). Verweise wie K16, G1, V1 meinen die dortigen Zeilen. Bei einem Widerspruch gilt die Entscheidungsakte; der Widerspruch wird auf dem Issue gemeldet, nicht still aufgelöst.
- Aufbau: Kapitel 1 bis 6 sind das Zielbild und gelten für alle Phasen. Kapitel 7 teilt es in die Phasen **E0 Rohdiamant, E1 Grobschliff, E2 Feinschliff, E3 Plattformvervollständigung**. Kapitel 8 ordnet die Abnahme zu. **Umgesetzt wird jeweils nur die Phase, die der Auftrag nennt.** Das Zielbild kennt jeder Auftrag vollständig, damit nichts gebaut wird, was später umgebaut werden müsste.
- Die Phasenbezeichnungen E0 bis E3 sind etwas anderes als die früheren Audit-Punkte E1, E2, E3, E8, E9.
- Motto: Wir bauen von Anfang an das richtige Kaleido, aber zunächst noch nicht das vollständige Kaleido.

## 1. Ziel

Kaleido ist eine **Plugin-Plattform**, kein selbst entwickeltes Betriebssystem. Sie nimmt unabhängige Fachplugins auf, versorgt sie mit Prisma-Wahrheiten, führt ihre Sollzustände über Home Assistant aus und macht jede Entscheidung nachvollziehbar (S1, A+J).

- **Prisma** bleibt die zentrale Wahrheitsinstanz. Kaleido liest nur über die Prisma-Consumer-API und speichert keine parallele Wahrheitshistorie (K9, K12).
- **Orbis** (bisher Traber) bleibt die einzige selbst entwickelte HA-Integration. Kaleido baut keine eigene Integration und keine eigenen HA-Entitäten (K15).
- **Plugins** haben eigenen Code, eigenes Repository, eigene Versionierung und eigenen Release-Zyklus. Kaleido ist ohne Plugin lauffähig, enthält keine Fachlogik und braucht für ein neues Plugin keine Kernänderung (G6, K19 Nr. 18 bis 20).
- **Zeitziel:** früh ein installierbares Grundgerüst, Pinsel und Funkel möglichst Januar oder Februar 2027 produktiv, alle vorgesehenen Fachmodule bis Sommer 2027 (G6, E+4). Die Schätzung ist Planungsgrundlage, keine Zusage.

## 2. Grundsätze (alle bindend)

| Grundsatz | Kern |
|---|---|
| **G1** | Der Fachcode nutzt logische Referenzen (Eingänge: Prisma-Vertrags-IDs, Ausgänge: logische Ressourcen-ID). Welche HA-Entität dahintersteckt, steht zentral in Prisma. Kaleido baut keine eigene Gerätezuordnung. Die Steuerungshoheit hängt an der aufgelösten Entität. |
| **G2** | Vor dem Fachregelwerk eines Moduls: Bedarfsermittlung, fehlende Prisma-Verträge zuerst bereitstellen. Keine fest verdrahteten Entitäts-IDs. |
| **G3** | Alle fachlich relevanten Parameter sind konfigurierbar (Einheit, Bereich, Standardwert, Validierung, Rücksetzung). |
| **G4** | Jeder Fehler ist nachvollziehbar (Fehlermarke, Zähler, Details, Journal). |
| **G5** | Dimensioniert für 10 bis 13 Module, getestet für 30. Anfangsform HA-App, Betriebsschicht strikt getrennt von der Anwendung. |
| **G6** | Time-to-Value; Plattform und Plugins strikt getrennt (acht Trennregeln). |
| **G7** | Bestandserhalt vor Neuentwicklung: bestehende Regeln, Algorithmen, Tests und Konfigurationen werden übernommen. |
| **V1** | Kein Shadow-Modus, nirgends (SDK, Runtime, UI, Journalstatus, Abnahme). Umstieg: Legacy deaktivieren, Plugin aktivieren und testen, bei Fehlschlag zurück. |
| **F1** | Der PC wird weder automatisch heruntergefahren noch wird seine Steckdose automatisch ausgeschaltet. Erzwungen im Berechtigungsschritt des Kerns, nicht nur im Fachkern. |
| **E+7** | Prisma wird nicht vorsorglich umgebaut, sondern bei konkret festgestelltem Bedarf. Fehlende Voraussetzungen für den Durchstich werden gezielt ergänzt. |
| **Stabilität** | Home Assistant darf durch Kaleido nie instabil werden. Latenz- und Durchsatzwerte sind Ziele, Gates prüfen Korrektheit und Stabilität. Überlast wird nie mit Reconnect- oder Retry-Schleifen beantwortet. |

## 3. Systemkontext

```
Prisma (Consumer-API, Port 8787)  ──snapshot/delta──►  Kaleido  ──WebSocket call_service──►  Home Assistant
        ▲                                                  │  ▲                                  │
        │                                                  │  └─ register_context (Orbis)  ◄─────┘
        └── Herkunftsbefund (manuell geändert) ◄───────────┘
                                   PostgreSQL (eigene DB und Rolle) ◄── Kaleido
```

| Schnittstelle | Nutzung | Quelle |
|---|---|---|
| **Prisma-Consumer-API** | Eigener Consumer-Token, keine Adminrechte. Der bestehende Python-Client `core_contracts_client` (Version 0.1.0, Verzeichnis `client/` in `Levtos/prisma`) wird als gepinnte Git-Abhängigkeit wiederverwendet, einschließlich Installations-ID-Prüfung, Snapshot, Delta, Resync. Kaleido baut diese Mechanismen nicht nach. `publication_seq` ist nur je Epoche eindeutig; Installation, Epoche und Sequenz werden gemeinsam gespeichert. | K9, K21, `docs/api.md` in Prisma |
| **Home Assistant** | WebSocket-API über den Supervisor-Zugang der App (`homeassistant_api: true`). Aktionskatalog über `get_services` und `service_registered` und `service_removed`, Ausführung über `call_service`, Konfiguration über `get_config`. Die HA-Kontext-ID jedes Aufrufs wird übernommen. | K14 |
| **Orbis** `register_context` | Meldet die Herkunft jeder ausgeführten Aktion an (`context_id`, `producer_id`, `lifetime_s`), mit Rückmeldung per `return_response`. Nur HA-Adminrechte dürfen das. Eine Ablehnung ist ein Journalereignis, keine Aufforderung zum Wiederholen. | K14, K5, `docs/ha-interface.md` in Prisma |
| **PostgreSQL** | Eigene Datenbank und Rolle auf dem vorhandenen Server, keine gegenseitigen Datenbankrechte mit Prisma. | K12 |
| **Ingress** | Oberfläche über HA-Ingress, Authentifizierung gehört der Betriebsschicht. | G5, K13 |

## 4. Architektur

### 4.0 Oberfläche (E+8, kaleido#38)

Beschluss vom 01.01.2027 ([Kaleido #75](https://github.com/Levtos/kaleido/issues/75)).
React, TypeScript und Vite bleiben die Grundlage. Mantine bildet das gemeinsame
UI-System, React Grid Layout die Grundlage der Dashboards. Die vorhandenen
TweakCN-Farben speisen das gemeinsame Designsystem. Schriften, Icons und
Styles werden lokal bereitgestellt. Ausgelieferte Plugin-Ansichten behalten
ihren Laufzeitvertrag während der Migration.

Die linke Leiste gehört allein Kaleido: Module oben, System darunter, am Handy genau ein Menüknopf. Die Fläche füllt das geöffnete Modul. Prisma steht darin als echte Oberfläche in einem Rahmen derselben Herkunft (`ui_path` aus `GET /api/v1/info`, nur ein schlichter Ingress-Pfad, nie protokolliert). Kaleido spiegelt die Prisma-Seite als `#prisma/…` in seine Adresse. Nach dem Wechsel in ein anderes Modul entlädt es den Rahmen nach zwei Sekunden, sofern Prisma keine ungespeicherten Eingaben meldet. Bei der Rückkehr stellt Kaleido die zuletzt geöffnete Prisma-Seite wieder her. Darstellung: gemeinsam über `prisma.appearance.v1` und `prisma.colours.v1` im Browser. Kaleido speichert und kopiert keine Prisma-Daten.

Ein Aussehen (B2): Die freigegebene Prisma-2.0-Oberfläche ist die Vorlage. Farben, Schrift, Abstände, Rahmen und Reiter stehen im gemeinsamen `design-system` und gelten für Kaleido-Seiten, Plugin-Ansichten und automatische Einstellungsformulare. Plugins erklären keinen eigenen Anzeigenamen; die Oberfläche bildet ihn aus der Kennung. Gerätenamen in der Hoheitsliste stammen aus Home Assistant, dienen nur der Anzeige und werden nicht gespeichert.

### 4.1 Schichten und Pakete

Ein Repository (`Levtos/kaleido`), ein Python-Projekt (Python 3.14, `uv`, wie Prisma), klar getrennte Pakete mit **import-linter-Regeln in der CI**:

| Paket | Aufgabe | Darf importieren |
|---|---|---|
| `kaleido_sdk` | Plugin-Vertrag: Datentypen, Manifest-Schema, Replay-Rahmen, Testhelfer. Eigenes, versioniertes Distributionspaket. | Standardbibliothek, Schema-Bibliothek |
| `kaleido.core` | Anwendungslogik: Plugin-Verwaltung, Worker, Hoheit, Ressourcen, Sendeweg, Journal, Persistenz, Simulation. Kennt weder Supervisor noch eine Fachdomäne. | `kaleido_sdk`, Ports (`kaleido.ports`) |
| `kaleido.ports` | Schnittstellen (Protokolle) zu Prisma, HA, Zeit, Speicher, Konfiguration. | – |
| `kaleido.adapters` | Implementierungen der Ports: Prisma (über den Client), HA-WebSocket, PostgreSQL. | `kaleido.ports`, Bibliotheken |
| `kaleido.api` | HTTP-/WebSocket-API für die Oberfläche, später MCP als eigene Zugriffsschicht. | `kaleido.core` |
| `kaleido.host` | **Betriebsschicht** (nur für die HA-App): Konfiguration aus den App-Optionen, Geheimnisse, Authentifizierung der Oberfläche, Start, Watchdog, Backup-Hinweise, Verbindungsdaten zu HA. Zusammenbau der Anwendung. | alles |
| `frontend/` | Oberfläche (React 19, Vite, Tailwind 4, Base UI, TanStack wie im Prisma-Frontend), Designsystem als eigenes versioniertes Paket (`packages/design-system`). | – |

Regeln: Kern und SDK importieren kein Plugin-Paket. Ein Plugin importiert nur das SDK (und das Designsystem-Paket für Oberflächen), nichts aus dem Kern. Der Kern kennt den Supervisor nicht; der spätere Umzug in ein LXC oder eine VM bleibt möglich, **ohne dass dafür ein zweites Installationssystem gebaut wird** (G5).

### 4.2 Prozessmodell (K16)

- **Eine Kaleido-App** mit zentralem Kern und **einem dauerhaft laufenden Worker-Prozess je aktivem Plugin** (kein Prozessstart je Auswertung). Das gemeinsame Licht-Plugin läuft in genau einem Worker.
- Fachkerne haben **keine eigenen Datenbank- oder HA-Verbindungen**. Der Worker bekommt Eingänge, Konfiguration, Zustand und Zeit und liefert Sollzustand, Diagnose, nächsten Fälligkeitszeitpunkt und neuen Zustand.
- Ereignisbasiert: Nur betroffene Plugins werden neu ausgewertet. Unabhängige Plugins warten nicht aufeinander. Je Plugin eine Warteschlange „neuester gewinnt“, nicht auf der Event-Loop rechnen, Latenz je Modul messen (Bauregeln aus ADR 0003 Punkt 6).
- Ein ausgefallenes oder hängendes Plugin wird einzeln neu gestartet, ohne andere Plugins zu berühren. Stall-Wächter im eigenen Thread, Speichergrenze je Worker, Supervisor-Wächter über `/health/live` (E1).
- IPC mit der Standardbibliothek (`multiprocessing`), Nachrichten sind serialisierbare Datentypen des SDK.

### 4.3 Plugin-Vertrag (K4, SDK v0)

Der Fachkern ist eine **reine Funktion**: `auswerten(eingänge, konfiguration, zustand, jetzt, rückmeldungen)`. Sie liefert (1) den vollständigen Sollzustand je logischer Ressource, (2) die Diagnose (Bedarf, Begründung mit Vertrags-ID, Wert und Zustand, Korrelationskennung, Regel-IDs), (3) den nächsten fälligen Zeitpunkt, (4) den neuen Zustand. Im Fachkern gibt es **kein I/O, keine Uhr, keinen HA-Zugriff, keine fest verdrahteten Entitäts-IDs**.

1. **Ressource** = logische Referenz auf genau eine aufgelöste HA-Entität (K1, G1). Der Sollzustand beschreibt die technische Aktion mit Parametern (K14), zum Beispiel `light.turn_on` mit Helligkeit. Fehlende Ressourcen in einer erfolgreichen, vollständigen Antwort gelten als **widerrufen**; eine fehlgeschlagene Antwort ist kein Widerruf (P0.2a).
2. **Konfiguration:** versioniertes JSON-Schema, das dem Fachkern-Paket gehört, mit Export und Import (G3). Formulare entstehen möglichst aus dem Schema.
3. **Zustand:** serialisierbar, Fristen als absolute UTC-Zeitpunkte, Abläufe als Funktion der Zeit, kein Timer im Speicher als einzige Wahrheit.
4. **Eingänge** nur als Prisma-Feldumschlag (Wert, Status, Qualität, seit). Pflichten bei `held`, `stale`, `unknown`, `not_applicable` nach Prisma `docs/ha-interface.md`. Keine Eingänge aus Entscheidungen anderer Plugins.
5. **Rückmeldungen** (K5): genau die Ausführungsfakten `gesendet`, `abgelehnt` (mit Grund), `Ausgang unbekannt`, `keine Hoheit`, `nicht gesendet: pausiert`, `unterdrückt`, dazu `Herkunft angemeldet` (ja, abgelehnt, unbekannt). Jede Rückmeldung trägt die Korrelationskennung und ist Eingang der nächsten Auswertung. Keine Wirkungsbewertung im Kern: Ist, Verfügbarkeit, Qualität, Herkunft kommen aus Prisma.
6. **Erweiterungspunkte aus K4 bleiben:** reservierte, unbenutzte Felder für Vorrangklasse, Ziele und Einschränkungen, Facette, einen Ausgang „Messwert an Prisma“ mit Manifest-Schlüssel `liefert`, Eingangsreferenzen mit Quellenart (heute nur `prisma`). Ein Platzhalter ohne Verhalten, keine Logik.
7. **Plugin-Zustände:** `einrichtung`, `aktiv`, `pausiert`, `gestört`. **Kein `shadow`** (V1).
8. **Manifest:** Plugin-Name, Version, SDK-Version, eine feste `producer_id`, je Ressource die erlaubten Aktionen (Berechtigungen, K14), benötigte Prisma-Verträge, Beschreibung der ersetzten Legacy-Integration (für den Hinweis im Einrichtungsassistenten), optional Oberflächen-Ansicht.
9. Simulierte Eingänge und optional simulierte Uhrzeit sind Teil des SDK (K10). Szenario-Knöpfe deklariert das Plugin, der Kern kennt sie nicht.

### 4.4 Ressourcen, Hoheit, Sendeweg

- **Hoheitsliste (K3):** je HA-Entität genau ein Eintrag `legacy`, `kaleido:<plugin>` oder `keiner`. Kaleido sendet nie an Entitäten außerhalb seiner Hoheit. Gruppen werden nur für die Besitzprüfung in Mitglieder aufgelöst. Ein doppelter Anspruch wird bei der Aktivierung abgelehnt. Es steuern nie Legacy und Plugin gleichzeitig.
- **Berechtigungen (K14):** Der Fachkern nennt nur logische Ressourcen. Der Kern löst auf und prüft Hoheit und erlaubte Aktionen aus dem Manifest. Aktionen ohne eindeutiges Entitätsziel brauchen eine ausdrückliche Dienstfreigabe in der Hoheitsliste (Standard: keiner). Indirekte Aktionen über Szenen, Skripte und Gruppen unterliegen derselben Prüfung. Nicht eindeutig freigegebene Aktionen werden nicht ausgeführt. F1 wird hier erzwungen (zum Beispiel darf die PC-Steckdose nur eingeschaltet werden).
- **Aktionskatalog (K14):** beim Verbinden ermittelt, bei Änderung und Wiederverbindung aktualisiert; entfernte oder veränderte Aktionen werden erkannt und angezeigt, nie ungeprüft ersetzt. Keine feste Domänenliste im Kern.
- **Einmalaktionen:** eindeutige Aktionskennung mit Gültigkeitsfrist, nie doppelt ausgeführt, Bündelung nur bei identischer Aktion und identischen Daten.
- **Herkunftsanmeldung:** Jede Sendung nimmt die HA-Kontext-ID des `call_service`-Ergebnisses und meldet sie über `orbis.register_context` (bei Traber über `traber.register_context`) mit der `producer_id` des Plugins an. Herkunft `unknown` sperrt neue Automatiken auf dieser Ressource (K5).
- **Auflösung der logischen Ressource (G1, E+7):** Kaleido definiert einen **Resolver-Port**. Die Prisma-Funktion für Steuerziel, Ist- und Herkunftsvertrag je logischer Ressource (K8) gibt es in Prisma noch nicht. **E0-Konvention bis dahin:** Die logische Ressourcen-ID ist die ID eines Prisma-Vertrags; dessen Textfeld `entity_id` nennt die Ziel-Entität. Der Wert steht zentral in Prisma und ist dort änderbar; Kaleido hat keine eigene Zuordnungstabelle. Sobald Prisma die generische Ressourcenfunktion bekommt (bei belegtem Bedarf, E+7), wird nur der Adapter hinter dem Port ersetzt, nicht SDK oder Fachkern.

### 4.5 Neustart und Ausfall (K7)

Kaleido startet mit leerer Sollliste. Jedes aktive Plugin wertet mit gespeichertem Fachkern-Zustand, aktuellen Prisma-Eingängen und aktueller Zeit neu aus. Verpasste Aktionen werden nicht nachgeholt. Bei Prisma-Ausfall oder Resync werden keine neuen Aktionen ausgeführt, bis ein vollständiger Snapshot vorliegt. Bei HA-Ausfall wird die Warteschlange verworfen, fehlende Quittungen ergeben `Ausgang unbekannt`, nichts wird blind wiederholt. Antwortet ein Plugin nicht rechtzeitig, ist es `gestört` und eingefroren. Bei Neuzuordnung in Prisma wird neu aufgelöst, die Hoheit der neuen Entität geprüft, keine automatische Vergabe (`keine Hoheit` und Hinweis), die alte Entität wird nicht zurückgesetzt.

### 4.6 Persistenz und Journal (K12, K21)

- Eigene Datenbank und Rolle. Kerntabellen für übergreifende Aufgaben, **eigene Tabellen je fachlichem Untermodul**, keine Sammeltabelle für Fachdaten. Migrationen als SQL-Dateien wie in Prisma.
- **Zeilenweise:** nur tatsächlich geänderte Zeilen, eine Transaktion je Auswertung, kein Neuschreiben von Beständen (K16).
- Aufbewahrung standardmäßig unbegrenzt, konfigurierbar (G3), Speicherverbrauch sichtbar, Warnschwelle. Keine Kopie der Prisma-Wahrheitshistorie.
- **Journal (K21):** ein Eintrag je Auswertung mit relevanter Änderung oder bewusstem Nicht-Handeln. Erzeuger (Plugin, Fachkern, Konfiguration, Versionen von Kern und SDK), Anlass, **tatsächlich verwendete Eingangswerte** (Wert, Status, Qualität, seit, Prisma-Installation, Epoche, `publication_seq`), Ergebnis (Sollzustand, Regel-IDs, Begründung im Klartext, Bedarfe), Zeitstempel je Abschnitt (Ereignis in Prisma, Eingang in Kaleido, Ende der Auswertung, Sendung, Quittung), zugehörige Sendungen mit aufgelöster Zielentität, HA-Kontext-ID, Korrelationskennung. **Entscheidung, Ausführung und Wirkung bleiben semantisch getrennt;** Wirkung wird nur als Prisma-Beobachtung gezeigt. Neue Versuche und Rückmeldungen werden dem ursprünglichen Eintrag angehängt (append-only). Eine Kontext-ID-Übereinstimmung allein ist kein Wirkungsbeleg. Replay-Reproduzierbarkeit: Fachkern-Zustand, Konfigurationsstand, Auswertungszeitpunkt und Rückmeldungen sind gespeichert. Keine Flut: Wiederholungen ohne Änderung erzeugen keine Einträge.
- Manuelle Übersteuerungen werden **nicht ausschließlich über `known_user`** belegt: Herkunftsbefund, Soll-Ist-Abweichung nach der Quittung und der Rückmeldezustand werden getrennt gespeichert.

### 4.7 Simulation und Replay (K10, K4)

Replay und Offline-Simulation lösen **niemals** reale Aktionen aus. Die Live-Simulation im Einrichtungsmodus darf bewusst reale Testlampen steuern, über den regulären Sendeweg, auf einer **Kopie** des produktiven Zustands, ohne Produktivzustand und Fristen zu berühren, mit Banner, Ende nach 60 Minuten (konfigurierbar), per Knopf oder bei Neustart, im Journal als „simuliert“. Danach wird anhand der realen Eingänge neu ausgewertet, ein alter Lampenzustand wird nicht blind wiederhergestellt. Replay-Testformat: Prisma-Historie als Eingang, erwartete Sollzustände als Soll, ohne physische Entitäts-IDs; Altbestandstests dienen als Szenariokatalog. Live-Simulation: E2.

### 4.8 Oberfläche (K13)

Funktionsumfang begrenzt, Qualität nicht. Einheitliches Designsystem von Anfang an (versioniertes Paket), Navigation für bis zu 30 Module, gemeinsame Komponenten, Andockpunkt für Plugin-Ansichten (vorgebautes ES-Modul per `import()` mit Import Map, React und Designsystem kommen einmal aus dem Kern; eine unpassende Designsystem-Version sperrt nur diese Ansicht), Einstellungsformulare aus dem Schema mit Export und Import, Versionsanzeige und Update-Verwaltung (Oberfläche für Update E3), Journal, Warum-Ansicht, Fehlerdetails, Hoheitsliste, Modulschalter, Einrichtungsstatus. Sprache: Deutsch, Du-Form, Vokabular wie Prisma. Die visuelle Gestaltung entsteht in der UX-Konzeption (W2); E0 liefert nur das Gerüst auf der Prisma-UI-Basis.

### 4.9 Plugin-Verwaltung (K11)

Repo (oder lokaler Pfad) und exakte Version je Plugin stehen in der Kaleido-Konfiguration. Beim Start installiert Kaleido die Version in einen eigenen Versionsordner, nur wenn sie dort noch fehlt. Scheitert der Start, läuft wieder die vorige Version (Rollback je Plugin, protokolliert). Das Plugin deklariert seine SDK-Version, bei Unverträglichkeit startet es nicht. Rollback wird verweigert, wenn die Datenbank nicht mehr passt. Abhängigkeiten: Plugins importieren nur SDK, Standardbibliothek und vom Kern bereitgestellte Bibliotheken (Runtime-Profil, Empfehlung). Update-Erkennung, Anzeige und manuelle Auslösung: E3. Kein Katalog, keine unbeaufsichtigte Installation.

### 4.10 Diagnose und MCP (K22)

MCP ist eine eigenständige, authentifizierte Zugriffsschicht. Der Diagnosezugang bleibt erhalten und liefert keine Geheimnisse, Installationskennungen oder Medientitel. Seit dem Beschluss vom 01.01.2027 darf MCP auf Bennis ausdrücklichen Auftrag Dashboards bearbeiten, Einstellungen ändern und Geräte über die regulären Sendepfade bedienen. Kaleido und alle Module bleiben ohne MCP vollständig funktionsfähig.

Die Erlaubnis ist standardmäßig aus und kann nur über die Oberfläche geändert werden. Dashboard und Einstellungen verwenden die Prüfungen, Revisionen und Rücknahmewege der Oberfläche. Geräteaktionen setzen Hoheit und Sendefreigabe voraus. Luma erhält sie gekennzeichnet als Handbedienung. Das Journal nennt MCP als Ursprung. Ein unklarer Ausgang wird vor einer Wiederholung geprüft. F1 bleibt bindend. Vor dem ersten Pinsel-Live-Test sind Kaleidos und Prismas MCP-Zugänge verfügbar und gemeinsam getestet.

## 5. Nicht-funktionale Anforderungen

- **Stabilität vor Geschwindigkeit.** Ziel: Reaktionszeit vom Ereignis bis zur Aktion im Normalbetrieb höchstens 1 s. Gate (E3): Kaleidos eigener Anteil bei 13 Modulen p99 ≤ 1 s. Alles andere ist Zielwert mit Bericht. Korrektheit, Stabilität und Fehlerisolation gelten auch bei 30 Modulen verbindlich (K19 Überschreitungsregel (c)).
- **Geheimnisse:** Tokens, Passwörter und Installations-IDs stehen nie in Code, Logs, Journal, Doku, Tests oder Berichten. Konfigurationsausgaben maskieren sie.
- **Fehlerzustände sichtbar:** `unknown`, `unavailable`, `stale`, `gestört` bleiben als Zustände sichtbar und werden nicht als gültige Werte behandelt.
- **Logging:** strukturiert (JSON), Pegel konfigurierbar, ohne Geheimnisse.
- **Sicherheit:** Oberfläche nur über Ingress, API-Zugriffe authentifiziert, Schreibzugriffe über MCP nur gemäß §4.10, keine eigene Authentifizierung im Kern.
- **Betrieb:** HA-App für `amd64`, Image über GitHub Actions in `ghcr.io/levtos`, Watchdog über `/health/live`, Datenbank außerhalb der App (HA-Backups enthalten sie nicht, deshalb eigene Sicherung per `pg_dump` plus Konfigurationsexport).

## 6. Wiederverwendung (G7)

Aus Prisma (kopieren und anpassen, kein gemeinsames Paket): App-Gerüst (`wuschel/` mit `config.yaml`, `Dockerfile`, `rootfs`), Workflows `ci.yml` und `publish-images.yml`, `repository.yaml`, SQL-Migrationsmechanik, Frontend-Basis, Prisma-Client als Abhängigkeit. Laut Opus außerdem `security.py`, `work_process.py`, allgemeiner Teil von `adapters/ha.py`, import-linter. Fertige Bibliotheken: RJSF, MCP-Python-SDK, `multiprocessing` und `resource`, HA Ingress, uv. Bestandsintegrationen (Light Policy, Scene Presets, Plug Policy, Media Policy und Apply, Climate Policy, Blind Control) werden in ihren Phasen übernommen (Kapitel 7, E2 und danach), nicht in E0.

## 7. Phasen und Arbeitspakete

Ein Auftrag umfasst eine Phase, intern in Paketen, die nacheinander gebaut werden. Tests werden während der Pakete als Tests geschrieben und **einmal am Ende** zusammen mit der vollständigen CI ausgeführt.

### E0 – Rohdiamant (erster Auftrag)

Ziel: ein zusammenhängendes, praktisch überprüfbares System, installierbar als Beta. **Nicht für produktive Steuerung freigegeben.** Es steuert genau eine ausdrücklich freigegebene Testentität.

| Paket | Inhalt |
|---|---|
| **E0-1 Gerüst** | Repo-Struktur nach 4.1, `uv`-Projekt, import-linter-Regeln, CI (Lint, Format, Typen, Tests, Import-Regeln, Image-Build), HA-App-Metadaten (`config.yaml`, `Dockerfile`, `repository.yaml`), Betriebsschicht getrennt, `/health/live` und `/health/ready`, Konfiguration aus App-Optionen, strukturiertes Logging mit Geheimnismaskierung |
| **E0-2 SDK** | `kaleido_sdk` mit Fachkern-Vertrag (4.3 mit Erweiterungspunkten), Manifest-Schema, Plugin-Zustände, Rückmeldetypen, Replay-Rahmen (Minimalform: Eingangsfolge einspielen, erwartete Sollzustände vergleichen), Testhelfer; **eigenständiges synthetisches Testplugin** als eigenes Paket mit eigener `pyproject.toml` (`examples/plugin-synthetic/`), das nur das SDK importiert |
| **E0-3 Kern-Runtime** | Plugin-Verwaltung (Installation in Versionsordner aus Konfiguration, SDK-Prüfung, Rollback-Grundlage), Worker-Prozess je aktivem Plugin mit IPC und einzelnem Neustart, ereignisbasierte Auswertung mit „neuester gewinnt“, Einrichtungsmodus mit globaler Sendesperre (Standard: aus) |
| **E0-4 Persistenz und Journal** | Eigene Datenbank per Konfiguration, Migrationen, Kerntabellen und Tabellen des Testplugins, Journal nach 4.6 (Grundfelder, tatsächliche Eingangswerte, Abschnitts-Zeitstempel, Versionen, Entscheidung/Ausführung/Rückmeldung getrennt), zeilenweises Schreiben |
| **E0-5 Prisma-Anbindung und Ressourcen** | Prisma-Adapter über den bestehenden Client (Snapshot, Delta, Resync, Installations-ID-Prüfung), Neustartverhalten nach K7 (keine Aktionen bis Snapshot), Resolver-Port mit Prisma-Adapter nach der E0-Konvention (4.4) und einem In-Memory-Resolver für Tests, Hoheitsliste (Datenmodell, Prüfung, Standard `keiner`) |
| **E0-6 HA und Sendeweg** | HA-WebSocket-Adapter (Verbinden, Wiederverbinden, `get_services`, `service_registered` und `service_removed`, `call_service`, Kontext-ID), Aktionskatalog, Berechtigungsprüfung (Hoheit, Manifest-Aktionen, Dienstfreigaben, indirekte Aktionen abgelehnt, F1-Mechanismus mit generischer Regel „nur einschalten“), Rückmeldekanal mit den sechs Zuständen, Herkunftsanmeldung über `orbis.register_context`, einmalige Aktionen mit Aktionskennung |
| **E0-7 Oberfläche** | Ingress-Oberfläche auf der Prisma-UI-Basis: Designsystem-Paket (Grundgerüst), Navigation, Seiten Status, Plugins, Hoheitsliste, Journal; nur lesend und ein Schalter für Plugin pausieren/aktivieren und die globale Sendefreigabe |
| **E0-8 Abschluss** | Dokumentation (`docs/e0-live-setup.md`: Datenbank und Rolle anlegen, Prisma-Token, Producer, Test-Vertrag, Testentität, App-Installation; ohne Geheimnisse), CHANGELOG, Beta-Release `0.1.0-beta.1` (GitHub-Prerelease), vollständige CI grün |

**E0-Abnahme:** (1) Build und vollständige CI grün, Beta als Image und App installierbar. (2) Das Testplugin läuft im eigenen Worker; Absturz des Workers startet nur diesen Worker neu. (3) Mit globaler Sendefreigabe aus wird nichts gesendet. (4) Mit Freigabe wird **genau eine** in der Hoheitsliste eingetragene Testentität über den Sendeweg gesteuert und im Journal mit Eingangswerten, Zielentität, Kontext-ID und Rückmeldezustand festgehalten. (5) Die Herkunft wird über `orbis.register_context` angemeldet, das Ergebnis (`accepted`, abgelehnt, unbekannt) steht im Journal. (6) Entitäten ohne Hoheitseintrag und nicht erlaubte Aktionen werden nicht ausgeführt, auch nicht über Gruppe, Szene oder Skript. (7) Nichts anderes wird gesendet. (8) Neustart: leere Sollliste, kein Senden, wenn Ist gleich Soll; Prisma-Ausfall: keine neuen Aktionen bis zum Snapshot. (9) Die CI-Importregeln halten (Kern ohne Plugin, SDK ohne Kern, Plugin nur SDK).

### E1 – Grobschliff

Sicherheits-, Stabilitäts- und Plattformfunktionen bis zum ersten kontrollierten Live-Betrieb: vollständiger Einrichtungsmodus, alle sechs Rückmeldezustände und K7-Verhalten, Stall-Wächter, Speichergrenze, Supervisor-Wächter, Fehlerisolation, F1 auf allen Wegen, Modulschalter, Journal vollständig (K21), Offline-Replay, Einstellungsformulare mit Export und Import, Plugin-Ansichten ohne Neubau, Kataloganzeige-Grundlage, MCP-Schicht Kaleido und Prisma-MCP gemeinsam getestet, reale Plattformtests auf Bennis HA. **Gate:** erster Pinsel-Live-Test mit ausdrücklich freigegebenen Entitäten.

### E2 – Feinschliff

Bedarfsermittlung für Pinsel und Funkel (G2), nur dann nötige Prisma-Erweiterungen (E+7: Lichtgruppen, Geräteprofile, Palettenreferenz, Erzeuger, lesender Historienzugriff, später „Raum dunkel“, 12 Tagesphasen), Übernahme und Migration von Light Policy und Scene Presets zum **gemeinsamen Licht-Plugin** nach G7 (Übernahme von Fachlogik und Tests, Datenimport, Smart Shuffle deterministisch, Lizenzhinweise, Ring-Prüfung), Live-Simulation, Wiederherstellungstest, Lichtumstieg nach V1.

### E3 – Plattformvervollständigung

Lasttest mit 13 und 30 Modulen mit Überschreitungsregel (c), zweites anderes Testplugin, Update-Oberfläche (Erkennen, Anzeigen, manuell auslösen), Anzeige geänderter Kataloge und Releases, Speicheranzeige und Warnschwelle, Navigation für viele Module; parallel zu weiteren Modulen, spätestens vor dem dritten produktiven Plugin.

## 8. Abnahme je Phase

Kein Kriterium entfällt. Maßgeblich sind die Kriterien K19 Nr. 1 bis 20 mit Überschreitungsregel (c) und den bewahrten Punkten (a) bis (g) in der Entscheidungsakte, dazu K22 Nr. 5 und die vier neuen Kriterien (a) Plugin-Ansicht lädt ohne Neubau der Oberfläche, (b) Rollback wird bei unpassender Datenbank verweigert, (c) Export aus älterer Schemaversion ist importierbar, (d) MCP ist authentifiziert und gibt keine Geheimnisse aus. Für Schreibwerkzeuge gilt der Beschluss vom 01.01.2027 in K22. Die Zuordnung zu den Phasen steht in der Entscheidungsakte unter **E+2**. Kurzfassung: E1 vor dem ersten Live-Betrieb (Nr. 2 bis 9, 11, 12, 14, 16, 18, 20, Katalogerkennung, Offline-Replay, Konfigurations-Rundlauf, Plattformtests auf dem HA-Host, MCP-Test, die vier neuen Kriterien); E2 vor dem Lichtumstieg (Live-Simulation, pg_dump-Wiederherstellung, Rückweg, F1-Test, Ring-Prüfung); E3 spätestens vor dem dritten produktiven Plugin (Nr. 17, 19, Update-Oberfläche, Anzeigen).

Sicherheit, exklusive Hoheit, F1, Fehlerisolation, Datenintegrität, Rückfall sowie Sicherung und Wiederherstellung müssen vor dem jeweiligen produktiven Einsatz stehen.

### Abnahme für Kaleido und Luma 0.2.0-beta.1

- Dashboard in Chromium, Firefox und WebKit mit 360, 390, 1280 und 1920 px, hellem und dunklem Erscheinungsbild sowie Touch und Tastatur prüfen. Die praktische Abnahme auf einem iPhone bleibt erforderlich.
- Elemente hinzufügen, verschieben und vergrößern. Desktop und Handy getrennt ändern, Änderungen verwerfen, speichern und zurücknehmen. Nach Neuladen und Neustart dieselbe gespeicherte Anordnung prüfen.
- Dasselbe Dashboard manuell und über MCP bearbeiten. Revisionskonflikte und Rücknahme bei Dashboards und Moduleinstellungen auf beiden Wegen prüfen.
- MCP mit ausgeschalteter Erlaubnis für jede Änderung prüfen. Bei eingeschalteter Erlaubnis mit Testgeräten nachweisen, dass eine Lampenaktion denselben Sendeweg und dieselbe Haltedauer wie eine Handbedienung verwendet. Hoheit, Sperren, unklaren Ausgang und den Eintrag „über MCP“ im Journal prüfen.
- Die Diagnose muss Regel, nachvollziehbare Begründung und Sollwert für eine Lampe liefern. Zugangsdaten, Installationskennungen und Medientitel bleiben im MCP-Ergebnis verborgen.
- Fehlende und gestörte Module, Luma beta.13 am neuen Kaleido, anschließend die neue Luma-Beta und das bestehende Prisma prüfen. Abhängigkeiten und lokale Ressourcen im lauffähigen System prüfen.
- F1 mit synthetischen Testgeräten prüfen. Bennis PC und Home Assistant gehören weiterhin zur getrennten Live-Abnahme.

## 9. Nicht im Umfang

Arbiter und Vorrangklassen (K6), Eigene Orbis-Erweiterung für Kaleido und Kaleido-Entitäten in HA (K15), Plugin-Katalog und Installationsoberfläche, Delegation, Facette im Ressourcenschlüssel, Lernfunktionen, Wirkungsbeleg in Prisma (#263), Rückkanal M1′, Entwicklungsinstanz, Shadow (entfällt, V1), Anlass-Übersicht, Betriebsform LXC oder VM. Auslöser stehen im Checkpoint.

## 10. Offene Fakten (im Lauf zu klären, nicht blockierend für E0)

- Adminrechte des App-Tokens für `register_context` über den Supervisor-Zugang; Supervisor-Token-Änderung ab HA 2027.6.
- Live-Verhalten von `service_registered` und `service_removed`; Skripte sind nur teilweise prüfbar.
- Persistenz der Aktionskennungen einmaliger Aktionen.
- Lesepfad des Prisma-Herkunftsbefunds (`matched_context_id`, Arten `known_user`, `known_automatic`, `unknown`); historischer Lesezugriff (heute Admin-Endpunkt `history/{contract_id}`).
- Zeigt Prisma den Kaleido-Consumer als verbunden an?
- Speichergrenze (`RLIMIT_AS`) auf dem HA-Host; Zeitbudgets je Komponente aus Messungen.
- Migrations- und Rollback-Regel für Plugin-Datenbanken; Runtime-Profil der Abhängigkeiten.
- Private Plugin-Repos und Token für die Update-Erkennung.
- Prisma-Stand von #266, #259, F3.1, Raum dunkel, Palettenreferenz; #176 ist laut Benni umgesetzt.
- Traber 1.0 (im geprüften Stand `1.0.0rc1` in `Levtos/traber`).
- Supervisor-Wächter und App-Neustart-Verhalten auf Bennis HA.

## 11. Arbeitsweise

Es gelten die zentralen Arbeitsregeln aus `Levtos/control` (`docs/workflow/working-rules.md`, `collaboration-rules.md`). Ein Auftrag ist ein Issue mit Ziel, Ausgangslage, Umfang, „Fertig, wenn …“ und Größe. E0 ist ein großer Auftrag mit sequentiellen Paketen und **einer** Beta am Ende. Berichte als Kommentar auf dem Issue, höchstens eine Bildschirmseite, mit Abschnitt „selbst behoben“. Technisch fertig ist nicht Live: Das Live-Gate gehört Benni.
