# Abschlussbericht zu Issue #6

| Nachweis | Stand |
|---|---|
| Version | `0.1.0-beta.3` |
| Pull Request | [Levtos/kaleido#7](https://github.com/Levtos/kaleido/pull/7) |
| Vollständige CI | [![CI-Stand](https://github.com/Levtos/kaleido/actions/workflows/ci.yml/badge.svg?branch=codex%2F6-prisma-verbindung&event=pull_request)](https://github.com/Levtos/kaleido/pull/7/checks) |
| Release | [GitHub-Prerelease `v0.1.0-beta.3`](https://github.com/Levtos/kaleido/releases/tag/v0.1.0-beta.3) |
| App-Image | `ghcr.io/levtos/amd64-kaleido:0.1.0-beta.3` |

Der Prisma-Adapter wartet bei `welcome → service_state → snapshot` auf den ersten Snapshot. Bestätigt Prisma eine zuvor unbestätigte Veröffentlichung anschließend per `service_state`, fordert Kaleido über eine neue Subskription einen frischen Snapshot an. In beiden Fällen bleibt die Sendefreigabe an einen bestätigten Snapshot gebunden.

Die Statusseite zeigt den Prisma-Verbindungsgrund. Im Protokoll stehen feste Codes und die Versuchszahl. Tokenablehnung und abweichende Installations-ID lösen nach jeweils 60 Sekunden einen neuen Versuch aus. Kaleido bereinigt die Ränder der kopierten Verbindungswerte und weist ungültige Zeichen innerhalb der Prisma-Zugangsdaten zurück.

## Selbst behoben

Der Testserver bildet die echte Nachrichtenreihenfolge nach. Die Regressionstests prüfen sowohl den ersten Snapshot als auch den Wiederanlauf nach unbestätigter Veröffentlichung. Die Status-API gibt für ungültige Zugangsdaten ausschließlich den Grundcode aus.

Die vorhandene Prisma-Schnittstelle trägt den Fix. Die Live-Abnahme auf Home Assistant bleibt offen.
