# Kaleido · Technische Abnahmematrix für #14

Stand 12.12.2026 · [Konsolidierter Reviewstand](review-14.md) auf Basis von Beta 4, Kandidat 0.1.0-beta.5. Maßgeblich sind [#1](https://github.com/Levtos/kaleido/issues/1), [E+2, K19 und K22](entscheidungsakte.md), das [Lastenheft](lastenheft.md) und die neueren Verträge auf #11 bis #14 und #16. Die Run-IDs zum jeweiligen Commit stehen im Abschlusskommentar auf #14. Die unten aufgeführten Last- und Restore-Belege stammen aus dem Vorgängerstand 17b247e. Der RC ergänzt die Kopplung mit Prisma #267. Alle Ziele und Daten sind synthetisch. „Belegt“ bezieht sich auf den jeweils genannten Testumfang. Es gibt keine Freigabe für echte Steuerung.

## RC-Korrekturrunde am 12. Dezember

Die [Einzelmatrix mit Korrekturcommits und Gegenproben](rc-korrekturen.md) ergänzt K19 und K22. Sie ersetzt die Aussagen des ursprünglichen Durchlaufs zur Verfügbarkeit der Prisma-Aktivierung. M8 erlaubt ihn ab Prisma 1.1.0 ausschließlich bei bestätigtem v1-Vertrag. Die Rückkehrprobe I2 verwendet Beta-4-Code und getrennte Datenbankkopien. Von einer echten Installation, einem gemeinsamen Betriebs-Restore oder einer Live-Abnahme liegen damit keine Nachweise vor.

## K19 und ergänzende Kriterien aus E+2

Testnamen beziehen sich auf [tests](../tests/) und [frontend/tests](../frontend/tests/). Die ursprünglichen Kriterien bleiben einschließlich K19 (a) bis (g) bestehen.

| Nr. | Nachweis | Grenze oder nächster Nachweis |
|---|---|---|
| 1 | test_reference_plugins, test_joint, test_settings_postgres · Cache, Versionswechsel per Konfiguration und Neustart, Importfehler, später Erststartfehler, kompatibler Rückfall, persistente Sperre, Abweisung neuerer Datenbank und Einstellungen | Automatische Erkennung und manuelle UI erst E3. Kein unbeaufsichtigtes Update. |
| 2 | plugin-host, test_reference_plugins · keine Worker vor Aktivierung, Setup ohne Hoheit und Sendung | Reale Einrichtung offen. |
| 3 | test_e0, plugin, plugin-host · Pause, Modulschalter, ES-Modul, Import- und Renderfehler | Bedienung durch Benni separat. |
| 4 | test_e0, test_dispatch_guards · doppelter Zielanspruch abgelehnt | Bei späterer Erweiterung auf mehrere reale Ziele erneut prüfen. |
| 5 | test_workers, test_watchdog, test_joint · Fehler, Hänger, IPC, Speicher, beendeter Prozess, gesunder Parallelworker | Hostgrenzen und Erkennung im echten Supervisor offen. |
| 6 | test_e0, test_dispatch_guards · fehlende Hoheit und Freigabewechsel | Vollständiger Lichtwechsel mit Rückweg offen. |
| 7 | test_authority_and_only_on, test_unverified_transport_effects_never_reach_websocket · synthetischer Einschaltvorbehalt, Gruppen, Szenen, Skripte und Parameter | F1 für alle späteren Pfade erneut ausschließlich synthetisch prüfen. |
| 8 | test_dispatch_guards · Neubindung A–B–A, alte Rückmeldung nur im Journal, Restaktionen verworfen | Produktive Zielverträge fehlen. |
| 9 | test_e0, test_sdk_replay, test_dispatch_guards · K5, Registrierungsfehler, ungeklärte Herkunft, Einmal-ID nach vier Abbruchphasen | Reales Traber-Register und Bündelung jenseits des engen Testprofils offen. |
| 10 | test_ha_loss_and_catalogue_changes · Katalog und Verbindungswechsel | Reale Ereignisse sowie komplette Änderungs- und Releaseanzeige offen. |
| 11 | test_e0, test_dispatch_guards · Snapshot, Sequenzlücke, Wiederkehr, HA-Ausfall, Neustart ohne doppelte Sendung | Reales Wiederanlaufverhalten separat. |
| 12 | test_watchdog, Image · Liveness und Bereitschaft getrennt | Kill und Hänger auf HA, Sensor, Neustartgrund und Journallücke offen. |
| 13 | test_sdk_replay, examples/replay_timer.py · Offline-Replay ohne HA und ohne installierten Kern | Live-Simulation mit Zustandskopie, Banner, Abbruch, Neustart und 60-Minuten-Limit offen. V1 gilt. |
| 14 | test_e0, test_settings_postgres, test_joint, journal · geänderte Zeilen, Rücknahme bei PostgreSQL- und Journalfehler, Filter, Cursor und Korrelation | Vollständigkeit sämtlicher K21-Felder und Fehlermarker je Pfad im Review prüfen. |
| 15 | plugin-host · Konfigurationsrundlauf. Lokal zwei pg_dump-Archive, Wiederherstellung in zwei frische Datenbanken, persistente Plugin-Dateien wieder geladen | Vollständiger Betriebsdateisatz beider Installationen, Speicheranzeige und Warnschwelle offen. |
| 16 | test_sdk_contract, test_sdk_replay, test_plugin_ui, plugin-host · SDK, Schema, Standardwerte, Wertebereich, Konflikt und Import | Keine universelle Umwandlung inkompatibler Altschemata. |
| 17 | benchmarks/workers.py · 0/1/13/30, 100 Runden je Profil, Ereignisspitze und Prozessverlust | E3 offen. Nur Kaleidos Anteil bei 13 im Normalbetrieb hat die Grenze p99 ≤ 1 s. Host, Prisma-Historie, PostgreSQL und Weg bis Gerät fehlen. Stabilität und Korrektheit auch bei 30 zwingend. |
| 18 | plugin-host startet leer, Image ohne Konfiguration, fünf Importregeln | Bedienbarkeit am realen Host offen. |
| 19 | test_reference_plugins, test_joint · zwei getrennte Worker, Timer entfernbar, Schalter läuft weiter | Synthetischer Teil belegt. |
| 20 | fünf Importregeln, SDK-only Replay und gemeinsames UI Kit | Vertrauenswürdige Module erforderlich. Der React-Fehlerrahmen ist keine Sandbox. |

**KR-5** · (a) Vorbereitetes Modul im gebauten Host geladen. (b) Inkompatible Rücknahme per Migration und Schemaversion abgelehnt. (c) Kompatibler älterer Export akzeptiert und ungültige Werte abgewiesen. (d) Authentifizierte Lesewerkzeuge, Negativtests und Maskierung siehe K22.

## K22

| Nr. | Technischer Stand | Offen |
|---|---|---|
| 1 | Journal 013, gefilterte Seiten, Warum-Ansicht und Korrelation in test_diagnostics, journal und test_joint | Kein Beleg einer Gerätewirkung aus einer Quittung. |
| 2 | Eingänge, Herkunft, Versionen, Zeiten und Fehler im Diagnosepfad | Historie, Lücken und K21-Vollständigkeit mit realen Verträgen. |
| 3 | Eigener optionaler Listener je App, getrennte Leseschlüssel, standardmäßig aus | Keine Aktivierung im Auftrag. |
| 4 | test_mcp prüft ausgeschalteten und belegten Listener, Ingress bleibt getrennt. Beide Diagnoseendpunkte einzeln erreichbar. | Gesamtausfall am realen Host. |
| 5 | Gemeinsamer Loopback-Test mit Prisma #267 auf 2994742 und wiederhergestellten Testdatenbanken. 7 und 11 Werkzeuge, zustand, fehlende und vertauschte Schlüssel, Verwaltung abgewiesen. Im RC erneut mit aktivem Prisma-Adminzugang und getrennten Rollen geprüft. | Gemeinsame reale Abnahme vor erstem Pinsel-Live-Test. |
| 6 | Entscheidungen, Ausführungen, Metriken und Übersteuerungen lesbar | Keine Langzeit- oder Vorher/Nachher-Abnahme. |
| 7 | test_mcp und test_diagnostics · geschlossene Werkzeugliste, nur Lesen, Maskierung, keine App-Optionen. [Früherer Epochenabgleich](mcp.md) auf #13. | Erweiterbarkeit je Fachplugin und reale Korrelation einschließlich Epochen- und Installationsbezug. |

## Native Prisma-Verwaltung · #16 und #21

| Bereich | Technischer Nachweis | Grenze |
|---|---|---|
| B1 · Aktivierung | [`45889ba`](https://github.com/levtos/kaleido/commit/45889baff76e5a5b234c7fbc797a6831f768976a) · Migrationen 015/016, aktuelle Fähigkeit, 202, verlorene Antwort, neue Verwaltung, terminale Konflikte und zwei Tabs. | Nach Neustart nur Abgleich. Unpassende oder fehlende Belege bleiben offen. |
| M8 · Folgen | [`588fe7e`](https://github.com/levtos/kaleido/commit/588fe7e3fdd6c2876db10cad851beab4ee88a2d2) · [Direkt- und Linux-Test](../tests/prisma_m8_linux.py) mit Prisma dea771b. Leer → neuer Platz, Zieltausch, Wegfall, unveränderte Wirkung bei flüchtiger Wertänderung, Beleg und UUID. [Hosttests](../tests/test_prisma_ui.py) und [Browser](../frontend/tests/prisma.spec.ts) prüfen fehlende Fähigkeit, Referenzen, vollständige Anzeige und Fehlertexte. | Bei fehlendem v1, ungültiger Liste oder Fähigkeitsverlust kein Versand. Echte Ingress-Berechtigung, Geräte und Live bleiben offen. |
| B2 · Entwurf | Semantischer Abgleich, Konflikte, separate Bestätigung. Neue Objektversion nach verlorener Metadatenantwort im Browser geprüft. | Der frühere Loopback-Test mit Prisma #267 belegt keine Bindung der Kontextfolgen bis zum Commit. Siehe M8. |
| B3 · Suche | Kennungssuche ohne Admin, Anzeigenamen über festen Admin-Leseweg. 103 synthetische Verträge mit parallelen Consumer-Abrufen über zwei Zeitfenster, 360 px, Tastatur, Abbruch, Fokus und Axe in prisma.spec.ts. | Reale schmale Geräte und HA-Frame offen. |
| Rechte | Präfix unter Ingress, Pflichtmarker, kein Zugriff mit Consumer oder Leseschlüssel auf Prisma-Verwaltung, keine doppelte Schlüsselnutzung. | panel_admin regelt die Sichtbarkeit. Ingress-Berechtigung im Betrieb prüfen. |
| Unabhängigkeit | Bei Ausfall der Prisma-API bleiben dynamisches Modul, Formular und Verwaltung erreichbar. Prisma-MCP bleibt nach Schließen des Kaleido-Hosts erreichbar. | Gesamtausfall und Wiederkehr beider Installationen real offen. |

## Einzelabgleich AP01 bis AP20

Die [Übergabe](https://github.com/Levtos/kaleido/issues/14#issuecomment-7641346303) und die Verträge [#11](https://github.com/Levtos/kaleido/issues/11), [#12](https://github.com/Levtos/kaleido/issues/12), [#13](https://github.com/Levtos/kaleido/issues/13) und [#14](https://github.com/Levtos/kaleido/issues/14) nennen mehrere APs gruppiert. Die folgenden Kurzbezeichnungen sind die Zuordnung für das Review. Maßgeblich bleiben K19, K22, E+2 und die Issue-Verträge. Die getrennten Prisma-Pakete AP-11a/b aus E+6 sind keine Umbenennung von Kaleido AP11.

| AP | Prüfgegenstand und Bezug | Befund |
|---|---|---|
| 01 | Plattforminventar und Abnahme · #14 | Sieben Head-SHAs, Abhängigkeiten und Evidenz abgeglichen. Entscheidungsakte entspricht inhaltlich #1. |
| 02 | SDK und Vertrag · #11, K4 | Manifest, Version, Eingänge, K5, Fristen und unveränderliche Daten getestet. |
| 03 | Plugin-Grenzen · #11, G6 | SDK ohne Core und getrennte Referenzpakete belegt. Fünf Importregeln bestanden. |
| 04 | Installation und Update · #14, K11 | Exakte Version, Cache, manueller Konfigurationswechsel, Importfehler, später Startfehler und Rollback getestet. Update-UI erst E3. |
| 05 | Worker und Laufzeit · #12/#14, K16 | Parallelbetrieb, Absturz, Rückfall, Speicherlimit, verspätete Antwort und erneute Auswertung geprüft. Hostgrenzen offen. |
| 06 | Setup, Pause und Hoheit · #14, K19.2–7 | Aktivierung und konkurrierende Ansprüche getestet. Hoheitsliste für den vollständigen Lichtumstieg offen. |
| 07 | Auflösung und Wiederanlauf · #14, K7/K9 | Snapshot, Resync, A–B–A, keine Wiederholung ungeklärter Sendungen. Echte Zielverträge fehlen. |
| 08 | Sendeweg und Rückmeldung · #14, K5 | Einmalaktionen, sechs Ausführungszustände und Origin getrennt. Testschalter und Traber real offen. |
| 09 | Wächter · #12, K19.5/12 | Loop-Stillstand, Worker-Fehler und Health synthetisch geprüft. Echter Supervisor ausstehend. |
| 10 | Persistenz und Restore · #14, K12 | Leere und frühere DB, Journal, Migrationen und zwei isolierte Restores belegt. Vollständige Betriebsdateien, Aufbewahrung und Speicherwarnung offen. |
| 11 | Journal · #13, K21 | Werte, Versionen, Zeit und Seitenfilter belegt. Produktionshistorie und vollständige K21-Pflichtfelder je Situation offen. |
| 12 | Replay und Simulation · #11/#14, K10 | Replay mit beiden Beispielen belegt. Keine Live-Simulation, keine echte Historienanbindung. |
| 13 | Plugin-Oberfläche · #14, K13 | Ingress, mobile Ansicht, Import Map, Kit-Inkompatibilität, Fehlerrahmen und Backend-Verfügbarkeit geprüft. |
| 14 | Verwaltung und Warum · #13/#14 | Modulschalter, Journalfilter, Begründung über Seitengrenzen. Kein Nachweis der physischen Wirkung. Native Prisma-Seiten siehe oben. |
| 15 | Konfiguration · #14, K19.16 | Revision, konkurrierende Editoren, 409, Konfliktauflösung, Reimport und Neustart bestanden. Kompatible ältere Werte unterstützt. |
| 16 | MCP · #13, K22 | Zwei getrennte Lesezugänge, Schlüsseltrennung und verweigerte Verwaltung geprüft. Gemeinsame reale Abnahme offen. |
| 17 | Referenzplugins · #11, G6 | Schalter und Timer mit eigenen Workern. Entfernung des Timers lässt Schalter und Kern aktiv. |
| 18 | Messung · #12, K19.17 | 100 Runden je Profil mit 0/1/13/30. HA-Host, Linux-Benchmark, DB-Last und Gerätelatenz offen. |
| 19 | Schutzgrenzen · alle Pakete, V1/F1 | Kein Shadow-Pfad, keine automatische PC-Abschaltung. Einschaltvorbehalt synthetisch geprüft. Kein realer PC-Test. Nur ein direkt registrierter Schalter im E0-Profil. |
| 20 | Integrationsnachweis · alle Pakete, E+2 | Vollständige technische CI und Changelog vorliegend. Reviews und reale Phasengates bleiben offen. |

[Prüfschwerpunkte für Claude und Astra](review-14.md#reviewauftrag)
