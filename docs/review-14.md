# Kaleido · Gemeinsames Architektur- und Implementierungsreview

**Release Candidate vom 12. Dezember 2026 für Claude und Astra** · [Issue #14](https://github.com/Levtos/kaleido/issues/14) · [Abnahmematrix](integration-14.md) · [Changelog](../CHANGELOG.md)

Der Prüfzweig `codex/14-joint-proof-20261212` vereint alle sieben Drafts mit den Integrationskorrekturen. Die App-Version bleibt 0.1.0-beta.4. Der Abschlusskommentar auf #14 verknüpft den genauen Commit und Git-Baum mit dem [gemeinsamen CI-Lauf](https://github.com/Levtos/kaleido/actions/workflows/ci.yml?query=branch%3Acodex%2F14-joint-proof-20261212). Für die Beurteilung zählt dieser gesamte Baum. Ein Go zur Implementierung liegt für #16 vor. Das gebündelte Review, eine Merge-Freigabe, die reale Abnahme und eine Produktivfreigabe sind eigenständige offene Schritte.

## Nachprüfung des korrigierten Baums

Das [RC-Review zu d047237](https://github.com/Levtos/kaleido/issues/14#issuecomment-7651728349) verlangt Änderungen. Die [Korrekturen mit Testnachweisen und Grenzen](rc-korrekturen.md) gehören vollständig zum nächsten Prüfstand. Besonders zu prüfen sind ein Prozessende innerhalb der Entsperrtransaktion, die Wiederanlaufsperre über den Versionswechsel, die Bindung während der Auswertung und die Trennung von Versuch und Quittung. Für #16 bleibt die Aktivierung in Kaleido gesperrt. Die ursprüngliche positive Loopback-Probe unten ist historisch. Eine abschließende Bewertung betrifft den gesamten korrigierten Baum.

## Eingänge und Reihenfolge

Basis [main](https://github.com/Levtos/kaleido/tree/29541a7345deeec9c6145e35afbe0ab804c2cdcd) auf `29541a7345deeec9c6145e35afbe0ab804c2cdcd`. Alle Einzelprüfungen in der Tabelle waren bei der Verifikation erfolgreich.

| PR | Umfang | Head | CI |
|---|---|---|---|
| [#18](https://github.com/Levtos/kaleido/pull/18) | SDK und Replay | [`a7aae70500d8db93f970794869cdd6f83474ef07`](https://github.com/Levtos/kaleido/commit/a7aae70500d8db93f970794869cdd6f83474ef07) | [48912587133](https://github.com/Levtos/kaleido/actions/runs/48912587133) |
| [#22](https://github.com/Levtos/kaleido/pull/22) | Ansicht und Einstellungen | [`bf8a95daef8104cfaa2db9bcbf5ca432990ba007`](https://github.com/Levtos/kaleido/commit/bf8a95daef8104cfaa2db9bcbf5ca432990ba007) | [48957171968](https://github.com/Levtos/kaleido/actions/runs/48957171968) |
| [#15](https://github.com/Levtos/kaleido/pull/15) | Versand und Recovery | [`4ca03720eb18b519eae150d608d2eb7da0e07817`](https://github.com/Levtos/kaleido/commit/4ca03720eb18b519eae150d608d2eb7da0e07817) | [48958664047](https://github.com/Levtos/kaleido/actions/runs/48958664047) |
| [#19](https://github.com/Levtos/kaleido/pull/19) | Worker und Wächter | [`d5bbecfee4a79f2e61ca0b0d0667d7cb8d9a289a`](https://github.com/Levtos/kaleido/commit/d5bbecfee4a79f2e61ca0b0d0667d7cb8d9a289a) | [48958889150](https://github.com/Levtos/kaleido/actions/runs/48958889150) |
| [#17](https://github.com/Levtos/kaleido/pull/17) | Journal und Warum | [`ef3b6b7d39c95bfcac3e5a6b82074ec563b534a8`](https://github.com/Levtos/kaleido/commit/ef3b6b7d39c95bfcac3e5a6b82074ec563b534a8) | [48960430202](https://github.com/Levtos/kaleido/actions/runs/48960430202) |
| [#20](https://github.com/Levtos/kaleido/pull/20) | MCP lesen | [`45043fc53d429d668c5ff7b2e30ec5fccd8d97df`](https://github.com/Levtos/kaleido/commit/45043fc53d429d668c5ff7b2e30ec5fccd8d97df) | [48961445252](https://github.com/Levtos/kaleido/actions/runs/48961445252) |
| [#21](https://github.com/Levtos/kaleido/pull/21) | Native Prisma-Verwaltung | [`f6888869b0441b066216b5508066ebff87d27b88`](https://github.com/Levtos/kaleido/commit/f6888869b0441b066216b5508066ebff87d27b88) | [48971132938](https://github.com/Levtos/kaleido/actions/runs/48971132938) |

Spätere Reihenfolge nach Freigabe wie in der Tabelle. #22 folgt #18. #20 zielt auf #17, gemeinsamer Vorfahr ist `40a2c53b3c488696a02f91b7ea2a0706da2c69e2`. Beide aktuellen Heads sind erforderlich. Ziele der Folge-PRs erst nach Abschluss der jeweiligen Basis ändern. Die folgenden Korrekturen müssen bei Einzelmerges mitgeführt werden. Danach Baumvergleich und vollständiger Lauf auf dem resultierenden Stand. Prisma #267 bleibt separat.

## Was zusätzlich in den Prüfstand gehört

| Commit | Prüfgegenstand |
|---|---|
| [`75cbbb7ca698f57699fc933ddb1ae8a1a4f68c0e`](https://github.com/Levtos/kaleido/commit/75cbbb7ca698f57699fc933ddb1ae8a1a4f68c0e) und [`b3866adfb360579b450c1c1efdb41ef67ebddeef`](https://github.com/Levtos/kaleido/commit/b3866adfb360579b450c1c1efdb41ef67ebddeef) | Auswertungs- und Verwaltungssperren, Bindungsepochen, persistente Ungewissheit, Fehlerklasse und Speicherlimit bei Installation, Worker und Fallback. |
| [`128fbfb6321a6c4784487f0a1c97b9081f9fb29b`](https://github.com/Levtos/kaleido/commit/128fbfb6321a6c4784487f0a1c97b9081f9fb29b) und [`55aab1efdf5d5369c38a7ff455bb0700fcdb1cde`](https://github.com/Levtos/kaleido/commit/55aab1efdf5d5369c38a7ff455bb0700fcdb1cde) | Plugin- und Diagnosepfade im HTTP-Host, Journalfilter, Maskierung, getrennter optionaler Listener. |
| [`a7a24642de82f2366788f551cb5a16e693418fe9`](https://github.com/Levtos/kaleido/commit/a7a24642de82f2366788f551cb5a16e693418fe9) und [`17b247e4bb031045dd8bf1baaff65fdf79300e07`](https://github.com/Levtos/kaleido/commit/17b247e4bb031045dd8bf1baaff65fdf79300e07) | Gemeinsame [Systemtests](../tests/test_joint.py) und K11-Rückfall erst nach Kompatibilitätsprüfung. [Voriger Lauf](https://github.com/Levtos/kaleido/actions/runs/48965021599) mit 170 Backend- und 18 Browserfällen. |
| [`2c7c46f377c970c6a2cbc4161ccc61578b4ec1fb`](https://github.com/Levtos/kaleido/commit/2c7c46f377c970c6a2cbc4161ccc61578b4ec1fb) | #21 einschließlich [B1–B3](https://github.com/Levtos/kaleido/commit/5dca9b5529a3d22b4c3b4b9ae40dfd9475077c00), [Server](https://github.com/Levtos/kaleido/commit/398a72f16305dfa7717d877fc04912d2be86fbc3) und [Oberfläche](https://github.com/Levtos/kaleido/commit/f6888869b0441b066216b5508066ebff87d27b88). Prisma und dynamische Module teilen die Navigation. Admin und MCP bleiben optional und werden bei der Maskierung erfasst. |
| [`d55e622d01e5fe53fe2952efc1ba4588eaffaab2`](https://github.com/Levtos/kaleido/commit/d55e622d01e5fe53fe2952efc1ba4588eaffaab2) | Ein gemounteter Ingress-Pfad führte beim Lesen zu 415. Der Host unterscheidet jetzt feste POST-Operationen und die Übersicht unabhängig vom Präfix. Bei identischen Admin- und MCP-Schlüsseln werden beide privilegierten Zugänge gesperrt. Der Consumer bleibt lesbar. Tests für die Fehler und für Modulwechsel bei Prisma-Ausfall. |

## Prisma und Berechtigungen

- [Designreview](https://github.com/Levtos/kaleido/pull/21#issuecomment-7650423565), [Nachreview](https://github.com/Levtos/kaleido/pull/21#issuecomment-7650824228), [Go zur Implementierung](https://github.com/Levtos/kaleido/issues/16#issuecomment-7650850009) und [Implementierungsnachweis](https://github.com/Levtos/kaleido/issues/16#issuecomment-7651132894) lösen den früheren Designstand `5e00834` ab. #16 ersetzt die reine Verlinkung aus ADR 0003 Punkt 5. [Vertrag und Bedienfolge](prisma-ux-handoff.md).
- Laufzeitclient auf [d1c80df](https://github.com/Levtos/prisma/tree/d1c80dfc4b62696633785b4cfefaf2c38a7c5db3) unverändert. Geprüfte Gegenstelle [Prisma #267](https://github.com/Levtos/prisma/pull/267) auf `2994742e44c7badeebb1431a3110f937891d9de3`. [Prisma-CI](https://github.com/Levtos/prisma/actions/runs/48961369033) und [Firefox](https://github.com/Levtos/prisma/actions/runs/48961368963), insgesamt zehn erfolgreiche Checks, work-acceptance und area-map übersprungen. [Eigener Vertrag](https://github.com/Levtos/prisma/issues/106#issuecomment-7641124203).
- Vor der RC-Korrekturrunde erhobener Loopback-Nachweis mit getrennter PostgreSQL-17-Datenhaltung, echtem Prisma-API-Code im Objektmodus, WebSocket, Kaleido-Host unter Ingress-Präfix und Timer-Plugin. Kennung, Anzeigename und Metadaten gelesen. Änderung erst nach Bestätigung gespeichert, doppelte Bestätigung abgewiesen. Vorlagenentwurf gespeichert, erneut gelesen, validiert und separat aktiviert. Zielversion nachgelesen. Beide MCP-Endpunkte lieferten 7 bzw. 11 Lesewerkzeuge. Vertauschte Schlüssel sowie Verwaltungsversuche wurden abgewiesen.
- Dieser Test verwendete künstliche Verträge, lokale Schlüssel und direkte API-Verarbeitung ohne separaten Linux-Auftragsprozess. HTTP 202, offene Jobs, Belegabgleich und die einmalige manuelle Wiederholung mit gleicher UUID sind mit synthetischen Antworten geprüft. Live fehlen der reale asynchrone Pfad und der HA-Frame. Bei einem Neustart mit offenem Aktivierungsausgang zuerst den Stand in Prisma klären.
- **Ingress ist die Berechtigungsgrenze.** `panel_admin` bestimmt die Sichtbarkeit. Wer Ingress nutzen kann, kann bei eingerichteter Admin-Berechtigung die freigegebenen Aktionen auslösen. Keine allgemeine Weiterleitung. Schlüsselrotation, Quellen, Bindungen und sonstige Verwaltung bleiben in Prisma. Ohne bestätigte Verbindung keine Verwaltungsfreigabe.

## Reviewauftrag

**Claude** prüft die Architektur und ihre Implementierung zusammen. Schwerpunkt sind K11/K16, Sperrfolge mit Konfigurationswechsel und Dispatch, Migrationen und Journalgrenzen sowie [Prisma-Gateway](../src/kaleido/host/prisma_ui.py), [Navigation](../frontend/src/shell.tsx) und [Formulare](../frontend/src/prisma.tsx). Bitte die Bindung an Generation, Revision, Vorschau, Bestätigung und Auftragskennung bei Antwortverlust beurteilen.

**Astra** prüft unabhängig die Negativfälle und die Tragfähigkeit der Nachweise. Schwerpunkt sind A–B–A, Neustart nach ungeklärter Sendung, Revisionsrennen, Fehlstarts, fehlende Journaltransaktion, Wiederverwendung von Schlüsseln, keine Datenpreisgabe, direkte E0-Schaltergrenze, F1 und V1. [Dispatch](../tests/test_dispatch_guards.py), [MCP](../tests/test_mcp.py), [Prisma](../tests/test_prisma_ui.py) und [Browser am Host](../frontend/tests/plugin-host.spec.ts) liefern die Einstiege.

Befunde bitte an Commit, Datei und reproduzierbaren Ablauf binden. Blockierende Abweichungen von den Verträgen, offene Live-Nachweise und Empfehlungen getrennt ausweisen. Keine reale Anlage für die Fehlerfälle verwenden.

## Verträge und verbleibende Abnahmen

[AGENTS.md](../AGENTS.md) · [Arbeitsregeln](https://github.com/Levtos/control/blob/d3a3273e5f7d341ac2edb36e9b679008e0349c59/docs/workflow/working-rules.md) · [Zusammenarbeit](https://github.com/Levtos/control/blob/d3a3273e5f7d341ac2edb36e9b679008e0349c59/docs/workflow/collaboration-rules.md) · [Codex](https://github.com/Levtos/control/blob/d3a3273e5f7d341ac2edb36e9b679008e0349c59/docs/workflow/codex-bootstrap.md) · [ADR 0001](https://github.com/Levtos/control/blob/d3a3273e5f7d341ac2edb36e9b679008e0349c59/docs/adr/0001-ux-frontend-standard.md) · [ADR 0002](https://github.com/Levtos/control/blob/d3a3273e5f7d341ac2edb36e9b679008e0349c59/docs/adr/0002-github-only-governance.md) · [ADR 0003](https://github.com/Levtos/control/blob/d3a3273e5f7d341ac2edb36e9b679008e0349c59/docs/adr/0003-kaleido-app.md) · [control #17](https://github.com/Levtos/control/issues/17)

[Lastenheft](lastenheft.md) · [Entscheidungsakte](entscheidungsakte.md) · [#1](https://github.com/Levtos/kaleido/issues/1) · [#2](https://github.com/Levtos/kaleido/issues/2) · [#6](https://github.com/Levtos/kaleido/issues/6) · [#11](https://github.com/Levtos/kaleido/issues/11) · [#12](https://github.com/Levtos/kaleido/issues/12) · [#13](https://github.com/Levtos/kaleido/issues/13) · [#14](https://github.com/Levtos/kaleido/issues/14) · [#16](https://github.com/Levtos/kaleido/issues/16) · [Übergabe #14](https://github.com/Levtos/kaleido/issues/14#issuecomment-7641346303) · [frühere Merge-Grenze](https://github.com/levtos/kaleido/issues/14#issuecomment-7650328104)

| Phase | Verbleibende Nachweise |
|---|---|
| E0 | Lastfreier einzelner Prüfschalter, reale Schaltung und Herkunft über Traber mit Journalbeleg. |
| E1 | Echter Supervisor bei Kill und Hänger, IPC und Speicher am Host, Katalogereignisse, K21 je Fehlerpfad, reale Ingress-Bedienung und gemeinsame MCP-Abnahme vor dem Pinsel-Live-Test. |
| E2 | G2/E+7-Bedarf, echte Historie, Betriebsdateien und Restore, Live-Simulation, Hoheitsrückweg, Ring und Datenmigration vor dem Lichtumstieg. F1 nur an synthetischen Zielen. |
| E3 | Hostlast 13/30, Speicherwarnung, Update-Anzeige und manuelle UI, Katalog- und Releaseanzeigen sowie Navigation bei vielen Modulen. |

Keine zusätzliche Produktentscheidung. Die [Matrix](integration-14.md) trennt Prüfstand und reale Abnahme. V1 verbietet Shadow-Betrieb. F1 schließt automatische PC-Abschaltung und das Abschalten seiner Steckdose aus.
