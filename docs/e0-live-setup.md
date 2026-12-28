# Kaleido E0 live prüfen

Vor jeder Übergabe prüft Kaleido Zustand und Registry-Eintrag des einzelnen MQTT-Schalters in der laufenden HA-Verbindung. Eine fehlende oder ausgetauschte Identität, Gruppenmerkmale und ungeklärte Zustände sperren das Ziel. Die Identität gilt nur im laufenden Host. Prüfe vor jedem Neustart und jeder realen Freigabe den lastfreien Aufbau aus [#2](https://github.com/Levtos/kaleido/issues/2). Die lokale Prüfung ersetzt keinen Nachweis am Gerät.

Das Testplugin verwendet ausschließlich `switch.turn_on` und `switch.turn_off`. Als lastfreies Ziel eignet sich ein über die MQTT-Integration angelegtes Testgerät mit einem einzeln registrierten Schalter ohne Zustands-Topic. Sein Befehls-Topic darf kein reales Gerät ansteuern. Ein Helfer der Domäne `input_boolean` ist für diesen Test ungeeignet. Ein angezeigter Schaltzustand ohne Zustands-Topic belegt keine physische Gerätewirkung.

E0 ist für den Durchstich mit **einer ausdrücklich freigegebenen Testentität** bestimmt. Verwende einen separaten Schalter ohne angeschlossene Last. Die PC-Steckdose, produktive Lampen und Rollos bleiben außerhalb der Freigabe. Die App startet mit leerer Hoheitsliste und ausgeschalteter globaler Sendefreigabe.

1. Lege auf dem vorhandenen PostgreSQL-Server die eigene Login-Rolle und Datenbank `kaleido` an. Stelle sicher, dass weder die Kaleido- noch die Prisma-Rolle über `PUBLIC` oder vererbte Rechte auf die jeweils andere Datenbank zugreifen kann. Verwende in den App-Optionen `postgres_host` = `[REDACTED]`, `postgres_database` = `kaleido`, `postgres_user` = `kaleido` und `postgres_password` = `[REDACTED]`. Der Standard `postgres_sslmode: require` verschlüsselt die Verbindung ohne Zertifikatsprüfung. Für `verify-full` musst du die vertrauenswürdige CA unter `/ssl/` ablegen und ihren Pfad in `postgres_ca` hinterlegen. Das Serverzertifikat muss den Namen oder die IP-Adresse aus `postgres_host` enthalten. Externe PostgreSQL-Daten sicherst du separat mit `pg_dump`.
2. Richte in Prisma den Consumer-Zugang ein. Trage als `prisma_url` die interne App-Adresse im Format `http://<app-hostname>:8787` ein. Verwende den App-Hostnamen. Prisma veröffentlicht Port 8787 nicht als Host-Port. Trage `prisma_token` = `[REDACTED]` und `prisma_installation_id` = `[REDACTED]` ein. Kopiere den Consumer-Token ohne Präfix, Anführungszeichen oder Anhängsel.
3. Lege in der Prisma-Erzeugerpflege `kaleido.synthetic` mit der Berechtigung zur Kontextanmeldung an.
4. Lege in Prisma den Vertrag `fixture.kaleido` an. Lege im Textfeld `entity_id` die ID des Testschalters ab. Veröffentliche im selben Vertrag die booleschen Felder `requested` (Testvorgabe) und `actual` (Ist-Wert dieses Testschalters) sowie `manual` (für den synthetischen Test `false`). Die Vertrags-ID ist die logische Ressourcen-ID. Der Fachkern arbeitet nur bei bestätigten, gesunden Eingängen. Ändere zum Auslösen des Tests `requested`.
5. Ergänze in den Kaleido-App-Optionen unter `authority` genau einen Eintrag. Setze `entity` auf dieselbe Testentität, `owner` auf `kaleido:synthetic` und `only_on` für den Test auf `false`. Verwende einen einzeln registrierten `switch`, der keine Gruppe und kein Template ist.
6. Füge [Levtos/kaleido](https://github.com/Levtos/kaleido) als App-Repository in Home Assistant hinzu und installiere Kaleido. Die Schritte 1–5 kannst du vorbereiten und nach der Installation vor dem ersten Start in die App-Optionen eintragen. Ergänze unter `plugins` den Eintrag mit `id` = `synthetic`, `source` = `/app/examples/plugin-synthetic`, `version` = `0.1.0` und `configuration` = `{}`. Starte die App, öffne sie über Ingress und warte im Status auf den bestätigten Prisma-Snapshot und den HA-Aktionskatalog. Aktiviere das Testplugin.
7. Lass die globale Sendefreigabe zunächst aus. Ändere den Sollwert in Prisma und prüfe, dass der Testschalter seinen Zustand behält. Schalte die Sendefreigabe an. Prüfe, dass der Testschalter den Sollzustand annimmt. Im Journal findest du Entscheidung mit Eingangsstand, Ausführung mit Ziel und HA-Kontext-ID sowie die Rückmeldung zur Herkunftsanmeldung. Schalte die Sendefreigabe nach dem Test wieder aus.
8. Prüfe, ob das App-Token HA-Adminrechte für `orbis.register_context` (vor dem Wechsel und nach der Rückgabe `traber.register_context`) hat. Öffne dazu die Rückmeldung zur Herkunftsanmeldung. Bei „Abgelehnt“ prüfst du die Berechtigung und Erzeugerpflege. Eine abgelehnte oder ausbleibende Quittung löst keine Wiederholung aus.

## Prisma-Verbindung prüfen

| Meldung | Nächster Schritt |
|---|---|
| Prisma-Adresse nicht erreichbar | Prüfe App-Hostname und Port 8787. |
| Token abgelehnt | Prüfe den Consumer-Token. Kaleido versucht es nach 60 Sekunden erneut. |
| Installations-ID passt nicht | Prüfe, ob Adresse und Installations-ID zur gleichen Prisma-Instanz gehören. Kaleido versucht es nach 60 Sekunden erneut. |
| Token oder Installations-ID enthält ungültige Zeichen | Kopiere die Werte erneut. Entferne Leerzeichen oder Zeilenumbrüche innerhalb der Werte. |
| Verbindung wird aufgebaut oder wiederhergestellt | Warte auf die Verbindung. Bei wiederholten Abbrüchen prüfe Prisma und das App-Protokoll. |
| Veröffentlichung nicht bestätigt | Prüfe die Veröffentlichung im Prisma-Status. |
| Wartet auf den ersten bestätigten Snapshot | Prüfe bei anhaltender Wartezeit den Prisma-Status und das App-Protokoll. |
| Verbunden, Snapshot bestätigt | Prisma ist für den E0-Test bereit. |
