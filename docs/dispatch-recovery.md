# Wiederanlauf nach unklarer Sendung

Der Host übernimmt die gespeicherte Sendefreigabe. Ein gespeicherter Modulschalter darf erst nach einem bestätigten Prisma-Snapshot zur Auswertung führen. Alle Tests in diesem Paket verwenden synthetische Ziele.

## Selbstheilung ab beta.21

Nach einem Neustart erkennt Kaleido im Journal übrig gebliebene Versuche für
wiederholbare Lichtziele. Es wartet auf die bestätigte HA-Verbindung, denselben
Einzelkanal und einen aktuellen Prisma-Snapshot, der zum HA-Zustand passt.
Kaleido protokolliert die Freigabe und wertet erst dann den heutigen Wunsch aus.
Eine bekannte Bedienung von Hand bleibt erhalten. Bei unklarer Herkunft zählt
die bestätigte Beobachtung als Ausgangspunkt. Die Kennung dieser Beobachtung
wird im Fachkern bis zur nächsten Änderung nicht als Schaltvorgang gewertet.

Einmalaktionen bleiben reserviert. Fehlt der Nachweis für eine automatische
Freigabe, prüfe die Lampe und wähle an ihrer Meldung „Wieder freigeben“.
Beim geordneten Beenden nimmt der Host keine neuen Schaltaufträge an. Die
offenen Lichtaufrufe bekommen bis zu zwei Sekunden für ihre Antwort.

## Was bei einem Ausfall passiert

1. Hoheit, Katalog, indirekte Auswirkungen und das enge Testprofil werden vor dem Versand geprüft. Bei Einmalaktionen wird zuerst die Kennung reserviert. Bei einem Abbruch gibt es deshalb keine garantierte Ausführung, aber auch keine automatische Wiederholung.
2. Vor dem Aufruf schreibt der Kern eine Sperre für Plugin und logische Ressource in PostgreSQL. Scheitert der Schreibvorgang, wird nicht gesendet. Vor der Übergabe an den Socket prüft der Kern erneut Freigabe, Generation, Bindung, Frist und konkurrierende Ansprüche.
3. Erst nach dokumentierter Rückmeldung darf die Sperre fallen. Fehlende Quittung, ungeklärte Herkunft oder ein Abbruch dazwischen lassen sie auch nach dem Neustart bestehen. Eine explizite Ablehnung der Herkunftsanmeldung bleibt von einem unbekannten Ergebnis unterscheidbar. Die Quittung bestätigt keine Gerätewirkung.
4. Eine neue Zielbindung entwertet die alte Rückmeldung für den Fachkern. Das Journal behält den Versuch mit seiner ursprünglichen Zielentität. Der Kern setzt am alten Ziel nichts zurück. Eine unsichere logische Ressource bleibt bis zur manuellen Prüfung gesperrt.

## Bedienung und Grenzen vor beta.21

Prüfe bei einer Sperre zuerst den letzten Versuch, seine Herkunftsanmeldung und den Ist-Zustand. Bei einem alten Versuch ohne passenden Nachweis bleibt nur die bewusste Aktivierung nach dem Pausieren. Die globale Freigabe und ein automatischer Wiederanlauf heben sie nicht auf. Ein Absturz vor der tatsächlichen Übergabe kann ebenfalls eine Prüfung erfordern.

Die neue Tabelle in `003_dispatch_guards.sql` bleibt bei einer Rückkehr auf ältere App-Versionen eine zusätzliche Migration. Die bisherige Migrationsprüfung verweigert unbekannte Versionen. Vor einer späteren Installation Sicherung und Wiederherstellung getrennt testen.

Migration 014 legt vorsorglich `__upgrade__` für jedes bereits gespeicherte Plugin an. In Beta 4 konnte selbst ein unprotokollierter Ausgang ungeklärt sein. Der Hinweis in der Pluginliste gilt dann für alle Ressourcen. Prüfe den alten Verlauf und die zwischenzeitlichen Zustände. Bei offenem Ausgang bleibt die Freigabe aus. Aktivierung, Entsperrbeleg und Aufhebung aller Sperren bilden eine Transaktion. [Probe und Rückkehr zu Beta 4](rc-korrekturen.md)

## Einzelne Sperre ab Beta 6

Migration 017 ergänzt den Versuch um eine Bindung und einen Beobachtungsbeleg.
Das Plugin erhält die offene Sperre nach dem Abschluss des Versuchs. Erst
wenn es ein später bestätigtes Ist fachlich geprüft hat, darf es die Freigabe
für genau den passenden Versuch beantragen. Der Host prüft die Kennungen und
Zeitfolge. Löschung, Entscheidung und Journaleintrag bilden eine Transaktion.
Der Freigabeschritt darf für diese Ressource keine Aktion enthalten.
Nach einem Prozessneustart ist eine Beobachtung nach Wiederanlauf nötig.

Bei abweichender Bindung, fehlendem Nachweis oder `__upgrade__` bleibt die
automatische Einzelfreigabe gesperrt. Prüfe vor einer manuellen Aktivierung
**alle** aufgeführten Ressourcen. Die manuelle Bestätigung wirkt auf die gesamte Liste.

## Zielprüfung und Rückkehr

Die Einzelprobe ohne `registry_id` bleibt auf den bisherigen Testschalter
beschränkt. Für mehrere explizit zugewiesene Kanäle ist pro Hoheitseintrag
eine eigene Registry-ID nötig. Sie bezeichnet den Eintrag der Entität,
nicht das Gerät. Der Adapter prüft Plattform, aktiven Registry-Eintrag,
Gerätezuordnung und Einzelkanal. Bei Zigbee2MQTT muss das Gerät eine
IEEE-Kennung tragen. Gruppen, Template-Entitäten und `switch_as_x` bleiben
gesperrt. Bei Umleitungen wäre der ursprüngliche Kanal zu prüfen.

[Prisma #277](https://github.com/Levtos/prisma/issues/277) bleibt Voraussetzung.
Die neue Bindung wird ausschließlich mit synthetischen Testdaten nachgewiesen.
Keine echten Ziele freigeben. Vor einem späteren Update die externe Datenbank
und die Konfiguration sichern. Beta 5 kennt Migration 017 nicht. Eine Rückkehr
erfordert einen dazu passenden Datenstand. Keine Sperrzeilen manuell löschen.
