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

## Plugin hinzufügen

1. Öffne in Kaleido **Plugins**. Fehlt die Datenbank, gib die Verbindung ein. Wähle **Verbindung testen** und dann **Speichern und starten**.
2. Lade die Datei mit der Endung `.kaleido` aus der Veröffentlichung des Plugins. Nutze nur Quellen, denen du vertraust. Eine Plugin-Datei enthält ausführbaren Code.
3. Lege die Datei in der Home-Assistant-Netzwerkfreigabe unter **share → Kaleido** ab. Öffne **Plugins**. Warte, bis die Datei vollständig kopiert ist. Prüfe Name und Version. Wähle **Aktivieren**. Das Plugin öffnet sich anschließend über die Seitenleiste im Einrichtungsmodus.
4. Wähle unter **Hoheitsliste** das Plugin und ein einzelnes Gerät. Erst **Erlauben** gibt dieses Gerät frei. Dort kannst du die Erlaubnis auch zurücknehmen. Das Gerät muss in Prisma angelegt und erreichbar sein. Eine bestehende Sperre bleibt bestehen. Die allgemeine Erlaubnis zum Schalten ändert sich nicht.

Eine neuere Datei im Ordner oder ein passendes Online-Release erscheint als **Update verfügbar**. Lies **Was ist neu?** und wähle **Aktualisieren**. Nur dieses Plugin startet neu. Bei einem fehlgeschlagenen Starttest bleibt die alte Version erhalten. Passt der Speicherstand nach einem späteren Fehler nicht mehr zur alten Version, bleibt das Plugin zum Schutz der Daten aus. Beachte den [Rückweg mit Sicherung](docs/speicherstand.md).

Bisherige Plugins, Einstellungen und Freigaben bleiben erhalten. Die Kopplung mit Prisma ist weiterhin ein gesonderter Schritt. Ohne diese Verbindung kannst du Plugins einbinden, aber keine Geräte schalten.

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
