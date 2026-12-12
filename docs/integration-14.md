# Kaleido · Technische Abnahmematrix für #14

Stand 12.12.2026 · temporärer Prüfstand auf Beta 4. Maßgeblich sind [#1](https://github.com/Levtos/kaleido/issues/1), [E+2, K19 und K22](entscheidungsakte.md), das [Lastenheft](lastenheft.md) und die neueren Verträge auf #11 bis #14 und #16. Die Run-IDs zum letzten Commit stehen im Abschlusskommentar auf #14. Alle Ziele und Daten sind synthetisch. „Belegt“ bezieht sich auf den jeweils genannten Testumfang. Es gibt keine Freigabe für echte Steuerung.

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
| 5 | Gemeinsamer Loopback-Test mit Prisma #267 auf 2994742 und wiederhergestellten Testdatenbanken. 7 und 11 Werkzeuge, zustand, fehlende und vertauschte Schlüssel, Verwaltung abgewiesen. | Gemeinsame reale Abnahme vor erstem Pinsel-Live-Test. |
| 6 | Entscheidungen, Ausführungen, Metriken und Übersteuerungen lesbar | Keine Langzeit- oder Vorher/Nachher-Abnahme. |
| 7 | test_mcp und test_diagnostics · geschlossene Werkzeugliste, nur Lesen, Maskierung, keine App-Optionen. [Früherer Epochenabgleich](mcp.md) auf #13. | Erweiterbarkeit je Fachplugin und reale Korrelation einschließlich Epochen- und Installationsbezug. |

## Review

- Claude prüft besonders die Sperrfolge in core/runtime.py, den ersten Worker-Start nach der Vorprüfung, die Kompatibilität der Rückfallversion und die Grenze zwischen K11 und K16. [#21](https://github.com/Levtos/kaleido/pull/21) bleibt ein eigener [Designreview](prisma-ux-handoff.md) vor Go auf #16.
- Astra prüft unabhängig A–B–A, unbekannte Ausgänge, konkurrierende Einstellungen, Ausfall der Journaltransaktion, getrennte MCP-Schlüssel, F1/V1 und die Beleggrenzen der Matrix.
- Beide Reviews sind offen. Keine echte Abnahme, kein Tag, kein Release, kein Deployment.
