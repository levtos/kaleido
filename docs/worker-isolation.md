# Worker, Fehlerisolation und Messung

Stand des [Auftrags #12](https://github.com/Levtos/kaleido/issues/12). Die nachstehenden Werte stammen aus lokalen Tests mit synthetischen Modulen. Die Abnahmen K19 Nr. 5, 12 und 17 auf dem HA-Host bleiben offen.

## Schutz und Diagnose

- Für jedes aktive Plugin gibt es einen eigenen Prozess und höchstens eine laufende Anfrage. Eine weitere Anfrage am Worker wird abgewiesen. Die Laufzeit bündelt austauschbare Eingangssnapshots bereits vor dieser Grenze. Ein eigener IPC-Thread verhindert, dass blockierte Pipes den gemeinsamen Threadpool der Anwendung belegen.
- Das Format zwischen Anwendung und Worker ist auf 128 KiB pro Richtung einschließlich des Messumschlags begrenzt. Antworten werden im Elternprozess erneut geprüft. Bei Timeout, Abbruch oder defekter Verbindung wird der Prozess verworfen. Eine späte Antwort kann die nächste Auswertung nicht erfüllen.
- Die optionale [App-Einstellung](https://contributors.home-assistant.io/apps/guides/options/) `plugins[].memory_limit_mib` liegt zwischen 64 und 4096 MiB pro Worker, Standard 256. Unter Linux wird vor dem Plugin-Import [RLIMIT_AS](https://docs.python.org/3/library/resource.html#resource.RLIMIT_AS) gesetzt, unter Windows ein [Job Object mit einer Prozessspeichergrenze](https://learn.microsoft.com/en-us/windows/win32/api/winnt/ns-winnt-jobobject_extended_limit_information). Engere Limits des Hosts bleiben bestehen. Die Werte sind keine Speicherreservierung. Der Speicher des Kerns und aller Worker muss insgesamt zum Host passen. Die Isolation begrenzt Betriebsfehler für vertrauenswürdige Plugins und garantiert keine Sandbox für fremden Code.
- Der Elternprozess prüft den residenten Speicher bei Rückgaben und während des Wartens. `memory_error` steht für eine gemeldete Speicher-Ausnahme und `resident_limit_exceeded` für eine gemessene Überschreitung. `process_exited` oder `ipc_interrupted` erlauben keine Aussage über die Ursache. Das Journal enthält Plugin-ID, Fehlerklasse und Fehlerzähler ohne Ausnahmetext oder Eingaben des Plugins.
- Intern sendet die Event-Loop alle 250 ms ein Lebenszeichen. Nach fünf Sekunden ohne Lebenszeichen erfasst ein unabhängiger Thread über `faulthandler` die beteiligten Schichten. In die Diagnose kommen nur die bekannten Schichtnamen und IDs der zuletzt beschäftigten Plugins. Eine Beschäftigung belegt keine Verursachung. Der Supervisor überwacht weiterhin `/health/live`. Ein blockierter Webserver antwortet erst nach Wiederanlauf, eine ausgefallene Überwachung führt zu HTTP 503. Verbindungsfehler gehören ausschließlich in die Bereitschaftsprüfung `/health/ready`.
- Über Ingress liefert `GET api/v1/status` den Bereich `watchdog`. `GET api/v1/worker-metrics` liefert je Plugin Status, Fehlerzähler, Belegung der Warteschlange (0/1), Speichergrenze und letzte Messung. `evaluation_ms` erfasst die reine Fachberechnung. `round_trip_ms` enthält auch Scheduling, Serialisierung, Prüfung und Übertragung. `ipc_ms` ist die Differenz. `cpu_seconds` ist die bisherige CPU-Zeit dieses Worker-Prozesses. `rss_bytes` ist eine Stichprobe oder bei fehlenden Betriebssystemdaten `null`.

## Lastprofil reproduzieren

Vom Repository-Stamm mit Python 3.14 und gesperrtem Abhängigkeitsstand starten.

```console
uv sync --locked
uv run --locked pytest tests/test_workers.py tests/test_watchdog.py
uv run --locked python -m benchmarks.workers --samples 100
```

Für den kleinen Durchlauf `--counts 0 1` ergänzen. Das Programm nutzt temporäre Verzeichnisse, echte Prozesse, den regulären Scheduler, einen Speicheradapter im Arbeitsspeicher und synthetische Eingänge von etwa 3 KiB. Es definiert keine Zielressourcen. Nach dem Start in Vierergruppen sind sämtliche Prozesse gleichzeitig aktiv. Jede normale Runde misst die Zeit von der Übergabe an die Laufzeit bis zum gespeicherten Zustand aller betroffenen Module. Die Ausgabe enthält Perzentile nach der Nächstrangmethode, CPU-Zeiten, RSS und pro Worker Auswertung und IPC.

Weitere Szenarien prüfen 32 direkt aufeinanderfolgende Ereignisse, Resync, verzögerte Eingänge und Persistenz, ein langsames Modul, gleichzeitige Fristen, den gezielten Ausfall eines Workers und den Wiederanlauf mit erhaltenem Zustand. Beim absichtlichen Prozessabbruch ist eine Warnung pro Durchlauf mit aktiven Modulen zu erwarten. Unerwartete Ausfälle oder ein unbeabsichtigter weiterer Neustart führen zu einem Fehler.

## Lokale Ergebnisse vom 12. Dezember 2026

Windows, CPython 3.14.5, 100 Runden je Profil. Alle Zeiten in Millisekunden. Die letzte Spalte summiert RSS-Stichproben der Worker, die gemeinsam genutzte Seiten mehrfach enthalten können.

| Aktive Plugins | p50 | p95 | p99 | IPC p99 | Spitze mit 32 Ereignissen | Resync | RSS in MiB |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 0 | 0,010 | 0,018 | 0,064 | – | 0,19 | 0,01 | 0 |
| 1 | 0,56 | 0,76 | 0,91 | 0,57 | 0,85 | 0,44 | 44,4 |
| 13 | 5,92 | 8,18 | 13,01 | 11,24 | 11,74 | 9,09 | 575,5 |
| 30 | 13,57 | 22,69 | 27,25 | 24,58 | 20,48 | 16,87 | 1327,9 |

Genau der absichtlich beendete Prozess startete je aktivem Profil neu. Die übrigen Worker blieben erhalten. Ein Neustart eines einzelnen Workers bis zum aktuellen Zustand dauerte bei 13 Modulen 636 ms und bei 30 Modulen 643 ms. Das vollständige Laden mit 30 Prozessen in Vierergruppen dauerte rund 6,5 s.

Die Werte für Schreibvolumen erfassen serialisierte Nutzdaten im Testadapter. PostgreSQL-Last, Server-Schreibvolumen, Prisma-Auswirkungen, HA-Supervisor-Neustart nach einem Kill oder Hänger, Meldekette und reale Gerätelatenzen erfordern gesonderte Prüfungen. Die Abnahmegrenze p99 ≤ 1 s für Kaleidos eigenen Anteil bei 13 Modulen im Normalbetrieb ist erst auf dem Zielsystem nachweisbar.
