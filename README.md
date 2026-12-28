# Kaleido

Kaleido ist die Plugin-Plattform für die Fachmodule von Bennis Smart Home (Einhörner: Funkel, Pinsel, Träller, Kuschel, Blinzel, Pluggy und weitere). Prisma bleibt die Wahrheitsinstanz, Orbis (bisher Traber) die einzige eigene Home-Assistant-Integration. Kaleido berechnet die Fachentscheidungen seiner Plugins und führt sie aus. Kaleido enthält selbst keine Fachlogik.

## Wechsel zu Orbis

Aktualisiere zuerst Prisma und Kaleido auf die Versionen mit Orbis-Unterstützung.
Folge dann der [Anleitung für den Wechsel und den Rückweg](https://github.com/Levtos/traber#readme).
Lass den alten Eintrag in Home Assistant deaktiviert stehen.

Kaleido liest die verfügbaren Dienste bei Home Assistant. Ist
`orbis.register_context` vorhanden, nutzt Kaleido diesen Dienst. Sonst
verwendet es das vorhandene `traber.register_context`. Fehlen beide Dienste,
bleibt die Herkunft unbekannt. Eine fehlende Antwort führt zu keinem zweiten
Aufruf. Prüfe nach dem Wechsel im Journal, ob die Herkunft bestätigt wird.

## Dokumentation

- Verbindlicher Plan: [`docs/lastenheft.md`](docs/lastenheft.md)
- Beschlüsse im Wortlaut (Stand 10.12.2026): [`docs/entscheidungsakte.md`](docs/entscheidungsakte.md), fortgeführt in [Issue #1](https://github.com/Levtos/kaleido/issues/1)
- [Gemeinsames Review für Claude und Astra](docs/review-14.md) und [technische Abnahmematrix](docs/integration-14.md)
- [Journal](docs/journal.md) und [MCP-Diagnose](docs/mcp.md)
- [Umbrella-UX und UI Kit](docs/ux/README.md) mit Screenshots, Theme-Tokens und Plugin-Beispiel
- [Plugin-SDK, Zeitprüfung und Offline-Replay](docs/plugin-sdk.md)
- [Luma in Kaleido installieren](docs/luma-installieren.md)
- Arbeitsregeln für Agents: [`AGENTS.md`](AGENTS.md)
- Einrichtung für den E0-Test: [Live-Anleitung](docs/e0-live-setup.md)

Status: Entwicklung nach Strategie E+ (Phasen E0 bis E3). Noch nichts davon ist für die produktive Steuerung freigegeben.
