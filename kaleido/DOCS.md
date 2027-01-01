# Kaleido

Kaleido ist die Plugin-Plattform für dein Smart Home. Die Fachlogik steckt in Plugins wie Luma. Kaleido berechnet ihre Entscheidungen und schaltet nur, was du freigegeben hast.

## Voraussetzungen

- Home Assistant auf einem `amd64`-System.
- Eine eigene PostgreSQL-Datenbank mit eigenem Benutzer, zum Beispiel `kaleido`. Der Benutzer darf nicht auf die Datenbank von Prisma zugreifen.
- Prisma ab `2.0.0` für die Verbindung und die Prisma-Oberfläche in Kaleido.

## Datenbank vor dem Update sichern

**Die Kaleido-Datenbank ist nicht im Home-Assistant-Backup enthalten.** Sichere sie vor jedem Update selbst, zum Beispiel mit `pg_dump`. Ein Update kann die Datenbank umbauen. Danach startet eine ältere Kaleido-Version nicht mehr mit ihr.

## App-Optionen

| Option | Was du einträgst |
|---|---|
| `postgres_host`, `postgres_port`, `postgres_database`, `postgres_user`, `postgres_password` | Zugang zur Datenbank |
| `postgres_sslmode`, `postgres_ca` | `require` verschlüsselt ohne Zertifikatsprüfung. Für `verify-full` legst du die CA unter `/ssl/` ab und trägst den Pfad ein |
| `prisma_url` | interne Adresse der Prisma-App, `http://<app-hostname>:8787` |
| `prisma_token`, `prisma_installation_id` | Consumer-Zugang aus Prisma |
| `prisma_target_read_token` | Schlüssel „Geräte-Auskunft“ aus Prisma. Kaleido fragt damit nur ab, welche Entität zu einer Lampe gehört |
| `prisma_admin_token` | nur nötig für die Vertragspflege in Kaleido, oder wenn du keinen Geräte-Schlüssel hast |
| `authority` | je Gerät, wer es schalten darf (Hoheitsliste) |
| `color_sources` | Farbquellen für Plugins, sonst leer lassen |
| `dispatch_min_interval_ms`, `dispatch_max_per_second` | Sendeabstand je Kanal und Höchstzahl je Sekunde |
| `log_level` | wie ausführlich das App-Protokoll ist |
| `mcp_enabled`, `mcp_read_token` | Lesezugang für Diagnosen, standardmäßig aus |

Passwörter und Schlüssel trägst du nur hier ein.

## Plugins installieren und aktualisieren

Lege die heruntergeladene `.kaleido`-Datei im Netzwerkordner **share → Kaleido** ab. Öffne **Plugins** und klicke bei der Datei auf **Aktivieren**.

Für ein Update klickst du unter **Plugins** auf **Nach Updates suchen** oder legst die neuere Datei im Ordner ab. Prüfe den Versionshinweis und klicke dann auf **Aktualisieren**. Die Online-Suche läuft auch beim Öffnen der Seite, wenn die letzte Prüfung länger als eine Minute her ist, und alle zehn Minuten im Hintergrund.

Die Schritte für Luma stehen in [Luma in Kaleido installieren](https://github.com/Levtos/kaleido/blob/main/docs/luma-installieren.md).

## Erster Start

Kaleido startet mit leerer Hoheitsliste und ausgeschalteter Sendefreigabe. Es schaltet also nichts, bis du beides bewusst setzt. Im Systemstatus siehst du, ob Datenbank, Prisma und Home Assistant verbunden sind.

## Verknüpfungen

Wähle im Plugin **Verknüpfungen**. Prüfe den aktuellen Wert und bestätige den passenden
Vorschlag. Bei mehreren Treffern wählst du selbst. Die automatische Auswahl verwendet nur
den gleichnamigen Vertrag. Bei einer Farbquelle gilt ohne Auswahl weiter die bisherige
App-Einstellung. Ausgeschaltet bedeutet, dass die Quelle gerade inaktiv ist. Ist sie
gestört, prüfe den Farbraster-Sensor.

**Verbindung zu Home Assistant** bleibt normalerweise leer. Bieten mehrere Integrationen
den passenden Dienst `register_context` an, trage die gewünschte Domain ein.
