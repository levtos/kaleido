# Kaleido MCP für Diagnose und Unterstützung

## Änderungen auf deinen Auftrag

Beschluss vom 01.01.2027, [Kaleido #75](https://github.com/Levtos/kaleido/issues/75).
Unter „KI-Zugang“ kannst du „KI darf auf meinen Auftrag handeln“ einschalten.
Die Einstellung wird auf dem Server gespeichert, ist ab Werk aus und kann
über MCP nicht geändert werden. Der vorhandene Schlüssel bleibt gültig.
Der aufrufende Assistent bestätigt den ausdrücklichen Auftrag von Benni für
jede Änderung. Diese Bestätigung wird vom Aufrufer übermittelt.

- `dashboard_lesen` liefert die Anordnung und Revision für die Startseite oder eine Modulübersicht.
- `dashboard_speichern` und `dashboard_wiederherstellen` verwenden dieselbe Prüfung und denselben Revisionsspeicher wie die Oberfläche. Bei Erfolg liefert MCP die neue Revision und die Journal-ID.
- `einstellungen_stand` nennt die aktuelle und frühere Revisionen eines Moduls. `einstellungen_speichern` und `einstellungen_wiederherstellen` nutzen die Schritte und Prüfungen der Oberfläche. Sie melden die neue Revision und den Journalbeleg.
- `lampen` liefert die verfügbaren logischen Lampenziele und die aktuelle Auftragsepoche des Moduls. `licht_schalten` braucht die Epoche, eine selbst erzeugte UUID ohne Bindestriche und den bestätigten Auftrag. `licht_auftrag` liest den Beleg anhand von Epoche und Auftragskennung. Die Rückmeldung nennt den Sendezustand und, soweit vorhanden, den Journaleintrag.
- Bei einem unklaren Ausgang liest der Assistent zuerst die aktuelle Revision und das Journal. Er wiederholt die Änderung nicht auf Verdacht.

Der optionale LAN-Zugang aus #13 verwendet weiterhin den am 12.12.2026 bestätigten Schlüssel. Änderungen der Sendefreigabe und der MCP-Erlaubnis bleiben der Oberfläche vorbehalten. Die [Journalansicht](journal.md) zeigt die Nachweise.

## Freigabe und Grenzen

Standardmäßig sind der Listener und die [Supervisor-Portfreigabe](https://contributors.home-assistant.io/apps/reference/configuration/) ausgeschaltet. Für einen später freigegebenen Test im vertrauenswürdigen Netz sind drei Einstellungen erforderlich.

1. In den App-Optionen einen eigenen zufälligen `mcp_read_token` hinterlegen. Zulässig sind 32 bis 128 Zeichen aus Buchstaben, Ziffern, Unterstrich und Bindestrich. Einen Passwortmanager mit mindestens 32 Zufallsbytes verwenden. Keine anderen Zugangsdaten wiederverwenden. Prisma erhält einen anderen Schlüssel.
2. `mcp_enabled` ausdrücklich aktivieren und im Netzwerkbereich einen Host-Port für `8098/tcp` zuordnen. Die App muss die Einstellungen beim nächsten Start neu laden. Zum Sperren wieder deaktivieren, Portfreigabe entfernen und neu starten. Zum Rotieren Schlüssel in App und Client wechseln.
3. Im Client den Pfad `/mcp` am gewählten Port und den separaten Schlüssel als Bearer-Header konfigurieren. Der Dienst spricht HTTP ohne eigene TLS-Terminierung. Nur im geschützten Netz nutzen und für Transportverschlüsselung einen vertrauenswürdigen TLS-Proxy vorsehen. Keine Internetfreigabe und keine Schlüssel in URLs, Logs oder Issues.

Die Prüfung nutzt den direkten Peer, akzeptiert private LAN-Netze und Loopback und verwirft Browser-Origin und URL-Parameter. Jede Anfrage benötigt genau einen passenden Authorization-Header. Der Listener bietet ausschließlich MCP an. Auf dem Ingress-Port gibt es keinen MCP-Endpunkt. Ein ungültiger Schlüssel oder belegter Port lässt Kaleido weiterlaufen. Der Ingress-Status liefert `mcp_status` mit `disabled`, `invalid_key`, `bind_failed` oder `listening`.

## Protokoll und Werkzeuge

[Streamable HTTP](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports) mit JSON-Antworten. POST mit `Content-Type: application/json` und `Accept: application/json, text/event-stream`. Unterstützt werden die Initialisierung für 2025-11-25, 2025-06-18 und 2025-03-26 sowie [anfragebezogene Metadaten für 2026-07-28](https://modelcontextprotocol.io/specification/2026-07-28/basic/transports/streamable-http). Kein SSE-Abonnement. Maximal zwei gleichzeitige Anfragen. Das Eingabelimit beträgt 8 KiB für Diagnose und 64 KiB für autorisierte Dashboard- und Einstellungsänderungen.

- `zustand`, `hoheit`, `konfiguration` zeigen Laufzeit, Timer, Sperren, Berechtigungen und numerische oder boolesche Konfigurationswerte. Freitext bleibt verborgen. Bei verschachtelten Einstellungen sind nur freigegebene Zahlen und Schalter sichtbar.
- `warum`, `entscheidungen`, `eingaenge` verknüpfen die letzten Entscheidungen und Prisma-Eingänge per `correlation_id`. Für Versionsvergleiche können die gespeicherten Versionsfelder und Zeitfenster verwendet werden.
- `ausfuehrungen`, `rueckmeldungen`, `fehler`, `metriken` und `uebersteuerungen` liefern Journalbelege. Der Abstand vom Empfang bis zur Auswertung kann bei Fristen auch das Alter der Veröffentlichung enthalten. Das Gerät gilt dadurch nie als bestätigt. Herkunftsbefund und Soll-Ist-Abweichung benötigen einen entsprechenden Prisma-Beleg.

MCP liefert Regel-IDs, technische Status und skalare Zahlen oder boolesche Werte. Die Diagnose zeigt statische Begründungen, die das zuständige Modul im Manifest für MCP freigegeben hat. Freie Begründungstexte bleiben in der geschützten Journalansicht. Die Konfigurationsdiagnose kann auch numerische und boolesche Unterfelder aus dem Modul-Schema anzeigen.

Die Historie liefert standardmäßig zehn Einträge je Seite. `limit` wählt
zwischen 1 und 50 Einträgen. `next_before` als `before` übernehmen.
`entscheidungen` blendet mit `only_changes` wiederholte Sollzustände und
Regelentscheidungen innerhalb der Abfrage aus. Technische Bindungs- und
Ausführungskennungen liefert `include_ids` bei Bedarf. Zur Fehlersuche
sind Ein/Aus, Helligkeit, Farbe und technische Anmeldegründe sichtbar.
Für längere Warum-Spuren die Werkzeuge für Ausführungen und Rückmeldungen
mit der Korrelationskennung nutzen.

## Abnahme der Erweiterung vom 01.01.2027

Bei ausgeschalteter Erlaubnis müssen alle Schreibwerkzeuge Änderungen ablehnen.
Die Abnahme prüft Dashboards und Einstellungsrevisionen über die Oberfläche und
über MCP. Lampenaktionen benötigen eine vom zuständigen Modul verarbeitete
Handbedienung über den regulären Sendeweg mit Hoheit und F1. Das Journal muss
die Herkunft „über MCP“ ausweisen. Bei einem unklaren Ergebnis wird über die
Journal-ID nachgesehen. Die Abnahme verwendet synthetische Geräte, einschließlich
der Prüfung von F1. Die Diagnose muss für die Frage „Warum ist diese Lampe an?“
Regel, Begründung und Sollwert liefern. Medientitel und Zugangsdaten bleiben geschützt.

## Bisherige Prüfstände

Lokal wurden die HTTP-Grenzen, fehlende oder doppelte Credentials, die Portfehler, die Trennung von Ingress, Leserechte, maskierte Ausgaben und moderne Protokollmetadaten geprüft. Der offizielle Python-Client `mcp==1.30.0` hat auf einem isolierten Loopback-Testserver mit synthetischer Laufzeit die Initialisierung, die Liste aller elf Werkzeuge, `zustand` und `entscheidungen` erfolgreich ausgeführt. Er ist keine Laufzeitabhängigkeit.

Im erweiterten Loopback-Prüfstand liefen beide Apps mit getrennten Schlüsseln und synthetischen Daten. Der offizielle Python-Client 1.30.0 prüfte sieben Prisma- und elf Kaleido-Werkzeuge, fehlende, ungültige und vertauschte Schlüssel sowie abgewiesene Verwaltungsaufrufe. Der Abgleich von `eingaenge` und `verlauf` verwendet `epoch_ref` (SHA-256 der UUID-Bytes), Zeitpunkt, Status und Wert. Dieselbe Vertragssequenz 42 trat in zwei Epochen auf. Ein Lückenmarker war vorhanden. Der neuere Snapshot 44 enthielt den unveränderten Vertragsstand 42. Eine fehlende Epochenreferenz lässt die Zuordnung offen. Die Installation muss separat feststehen.

Die Prüfung nutzt Speicherersatz und eine simulierte Laufzeit. Review, Supervisor-Test und reale Abnahme bleiben offen.

## Für das Changelog

Der optionale MCP-Zugang liefert maskierte Diagnosen. Unter „KI-Zugang“ kannst du Änderungen an Dashboards, Moduleinstellungen und unterstützten Lampen auf deinen Auftrag freigeben. Diese zusätzliche Erlaubnis ist anfangs ausgeschaltet.

## Zusammenspiel mit der Prisma-Verwaltung

Der [Prisma-Bereich](prisma-ux-handoff.md) stellt keine Verwaltungsaktionen über MCP bereit. Der Host erkennt die Wiederverwendung des optionalen Admin-Schlüssels als MCP-Leseschlüssel und verweigert beide optionalen Zugänge. Die Consumer-Abfrage bleibt verfügbar. Die [gemeinsamen Nachweise](review-14.md) ergänzen die Einzeltests.
