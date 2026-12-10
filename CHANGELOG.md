# Änderungen

## 0.1.0-beta.3

- Kaleido wartet beim Prisma-Start auf den bestätigten Snapshot.
- Die Statusseite zeigt, wo die Prisma-Verbindung gerade hängt.
- Nach einem Anmeldefehler versucht Kaleido die Verbindung nach 60 Sekunden erneut.
- Beim Einfügen von Verbindungsdaten entfernt Kaleido Leerzeichen und Zeilenumbrüche am Rand.

## 0.1.0-beta.2

- Status und App-Protokoll zeigen die Ursache bei Startproblemen.
- Die Statusseite zeigt, wenn Prisma und Home Assistant auf die Datenbank warten.
- Neue Datenbankverbindungen verwenden standardmäßig TLS ohne Zertifikatsprüfung. Du kannst die Serverprüfung mit `verify-full` einschalten.

## 0.1.0-beta.1

- Kaleido startet als Home-Assistant-App mit ausgeschalteter Sendefreigabe.
- Ein synthetisches Plugin wertet Prisma-Eingänge in seinem eigenen Worker aus.
- Kaleido prüft die Hoheit vor dem Senden an eine freigegebene Testentität.
- Das Journal zeigt Eingänge, Entscheidung, HA-Kontext und Herkunftsanmeldung.
- Die Oberfläche zeigt Status, Plugins, Hoheitsliste und Journal.
- Nach einem unklaren Ausgang kannst du die Sendesperre durch Pausieren und erneutes Aktivieren des Plugins aufheben.
