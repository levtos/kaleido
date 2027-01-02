# Änderungen

## 0.2.0-beta.1

- Der Aktivitätsverlauf zeigt neu wirksame Regeln aus dem Journal. Gleichbleibende Regeln und einzelne Farbwechsel erzeugen keinen Eintrag.

- MCP zeigt die passende Begründung je Sollwert, wenn das Modul den Text freigegeben hat.

- MCP kann auf deinen Auftrag Lampen über das zuständige Modul schalten. Der Sendeweg kontrolliert die Erlaubnis bis zur Übergabe. Im Journal steht „über MCP“.

- Die Übersicht zeigt Prozessorauslastung, Arbeitsspeicher und freien Speicherplatz.
- Im Einstellungsverlauf kannst du frühere Moduleinstellungen wiederherstellen. Mit deiner ausdrücklichen Erlaubnis kann MCP denselben Weg verwenden.
- Für ein Dashboard-Element kannst du einen benannten Prisma-Vertrag wählen. Wenn der Verlauf verfügbar ist, siehst du die tatsächlich aufgezeichneten Änderungen.

- Kaleido öffnet deine Übersicht. Über den Stift kannst du Elemente hinzufügen und die Anordnung für Handy und Desktop speichern.
- Unter „KI-Zugang“ kannst du einer KI erlauben, auf deinen ausdrücklichen Auftrag eine Übersicht zu bearbeiten. Die Erlaubnis ist anfangs ausgeschaltet.

- Kaleido führt neue gemeinsame Bedienelemente ein. Das bisherige Luma kann seine Ansicht bis zum Update weiter öffnen.
- Prisma gibt den Browser kurz nach dem Verlassen seiner Ansicht frei. Bei der Rückkehr öffnet sich dieselbe Seite. Ungesicherte Eingaben bleiben erhalten.

- Installiere Kaleido zuerst. Die bisherige Luma-Version bleibt bis zu ihrem Update bedienbar.
- Prisma liefert für die aktuelle Wiedergabe eine Titelkennung. Für Titeltext und Cover fehlt noch die freigegebene Schnittstelle.

## 0.1.0-beta.22

- Unter „Plugins“ kannst du direkt nach Updates suchen. Kaleido zeigt dir, wann es zuletzt gesucht hat und ob es eine neue Version gibt.
- Kaleido sucht auch beim Öffnen der Seite und alle zehn Minuten im Hintergrund. Bei einer Störung bleibt das letzte Ergebnis stehen. Ein Update startet erst mit deinem Klick.
- Wenn eine Plugin-Datei nicht passt, siehst du ihren Namen und den Grund.
- Kaleido erkennt jetzt auch Release-Kandidaten und stabile Versionen. Die Anleitungen erklären, wie du Plugins auf der Seite „Plugins“ installierst.

## 0.1.0-beta.21

- Nach einem Neustart prüft Kaleido gesperrte Lampen. Sobald ihr Zustand feststeht, zählt wieder der aktuelle Lichtwunsch. Hast du von Hand geschaltet, gilt deine Bedienung.
- Wenn eine Lampe gesperrt bleibt, siehst du ihren Namen und kannst sie nach der Prüfung direkt wieder freigeben.
- Eine Plugin-Seite kann das Live-Bild einer verbundenen Quelle zeigen. Kaleido hält die Quelle dafür an.

## 0.1.0-beta.20

- Kaleido schaltet verbundene Farbquellen ein, wenn ein Plugin ein Live-Bild braucht. Danach wartet Kaleido rund 30 Sekunden und schaltet die Quelle wieder aus.
- Hast du eine Quelle selbst eingeschaltet, bleibt sie an. Kaleido merkt sich die Schaltfreigabe beim Neustart.
- Ist Schalten aus, kommst du vom Hinweis oben direkt zum Schalter. Die Statusseite warnt nur bei geänderten oder fehlenden Aktionen, die ein Plugin braucht.

## 0.1.0-beta.19

- Passt genau eine Angabe aus Prisma, wählt Kaleido sie für dich. Du kannst die Wahl ändern.
- Du kannst Lichtgruppen direkt im Plugin auswählen. Du siehst, welche Lampen dazugehören.
- Nach dem Start prüft Kaleido schon nach zwei Sekunden, ob die App läuft.

## 0.1.0-beta.18

- Lege die Plugin-Datei im freigegebenen Ordner „Kaleido“ ab. Unter „Plugins“ siehst du, was neu ist. Erst dein Klick startet das Plugin.
- Kaleido zeigt neue Versionen an. Startet ein Update nicht, bleibt die bisherige Version erhalten.
- Du kannst Lampen erlauben oder die Erlaubnis zurücknehmen. Kaleido findet das Gerät selbst. Deine bisherigen Einstellungen bleiben erhalten.
- Die Datenbank kannst du auf der Seite „Plugins“ verbinden und testen. Texte sind auf farbigen Karten besser lesbar.

## 0.1.0-beta.17

- In Poppy One siehst du deine Auswahl in Gelb. Türkis zeigt den Fortschritt. Fehler siehst du in Rot. Auch deine eigenen Farben aus Prisma gelten in allen Modulen.
- Module können die Namen und Lampen deiner Lichtgruppen zeigen. Eigene Bildordner bekommen ein kleines Vorschaubild, wenn das Modul es mitliefert. Nach dem Einschalten siehst du die erste Entscheidung schneller.

## 0.1.0-beta.16

- Aktive Plugins starten nach einem Neustart wieder, auch wenn die Lampenziele erst beim Start eintreffen. Kaleido versucht es bis zu dreimal. Bleibt ein Plugin aus, zeigt dir der Systemstatus, wie du es einschaltest.
- Module können dir jetzt sagen, ob der Schlüssel für die Lampenziele fehlt.

## 0.1.0-beta.15

- Module können ihre eigenen Seiten direkt öffnen. Die Modulverwaltung und Verknüpfungen bleiben in Kaleido. Neue Ansichten können gespeicherte Bildfolgen bearbeiten und eigene Daten seitenweise anzeigen.

## 0.1.0-beta.14

- Bildfolgen wechseln höchstens einmal pro Sekunde. Eine Vorschau kann unabhängig von anderen Folgen laufen. Plugins erkennen eine neue Aktivierung und können eine eigene Laufzeit vorgeben.

- Plugins können mit SDK 0.7.0 Bildfolgen speichern und einzelne Bilder auswerten. Nur Farbraster werden gespeichert. Die Raster bleiben aus Journal und normaler Auswertung heraus.

## 0.1.0-beta.13

- Öffne im Plugin „Verknüpfungen“. Dort siehst du die aktuellen Werte und kannst Verträge, Lichtgruppen und Farbquellen auswählen. Gleichnamige Verträge und bisherige Farbquellen gelten weiter.
- Bestätige Vorschläge einzeln oder alle eindeutigen Vorschläge zusammen. Änderungen gelten sofort und schalten beim Speichern keine Lampe.
- Das Journal zeigt den Namen im Plugin und den verwendeten Vertrag. Die Datenbank erhält eine neue Tabelle für deine Auswahl.
- Kaleido erkennt die Verbindung zu Home Assistant am passenden Dienst. Bei mehreren Treffern wählst du die Integration in den App-Einstellungen. Eine unbestätigte Anmeldung wird nicht wiederholt.
- Das SDK 0.6.0 ergänzt Namen, Vertragsarten und Pflichtangaben. Ältere Plugins laufen weiter.

## 0.1.0-beta.12

- Home Assistant zeigt jetzt das Änderungsprotokoll und eine kurze Anleitung zu Kaleido.
- Kaleido hat sein Logo im Browser-Tab und oben in der Leiste.
- Plugins können ein eigenes Symbol mitbringen. Kaleido zeigt es in der Leiste neben dem Namen. Du siehst es, sobald ein Plugin eines angibt.
- Dafür gibt es das SDK 0.5.0. Plugins für ältere Versionen laufen unverändert weiter.
- Keine Änderung an der Datenbank.

## 0.1.0-beta.11

- Lampen und Rollos wählst du in Plugin-Einstellungen aus einer Liste. Du musst keine Kennung mehr abtippen.
- Die Liste zeigt den Namen aus Prisma und klein darunter die Kennung. Gespeichert wird nur die Kennung. Nach einem Gerätetausch in Prisma gilt deine Auswahl weiter.
- Die Namen aus Prisma gibt es ab Prisma 2.0.0b3. Mit älteren Versionen steht dort der Gerätename aus Home Assistant oder die Kennung.
- Bei jedem gewählten Gerät steht, ob das Plugin es schalten darf. Fehlt die Freigabe, sagt ein Satz, was du einträgst.
- Eintippen geht weiterhin, zum Beispiel wenn Prisma nicht erreichbar ist.
- Ein Plugin nutzt die Liste erst, wenn seine Ansicht dafür angepasst ist.
- Keine Änderung an der Datenbank.

## 0.1.0-beta.10

**Sichere vor der Installation die Kaleido-Datenbank. Eine ältere Kaleido-Version startet nach der Migration nicht mehr.** Die externe Datenbank ist im Home-Assistant-Backup nicht enthalten.

- Plugins können Farben aus dem Farbraster von image-colors lesen. Das Raster wird nicht gespeichert. Der Lampenversand läuft bei Bildwechseln weiter.
- Das Journal verweist auf wiederholte Daten. Du siehst weiterhin alle Werte und kannst Entscheidungen erneut auswerten.
- Plugins können große Datenbestände in kleinen Ausschnitten lesen. Kaleido speichert Fachdaten und Zustand gemeinsam.
- Vor einem Wechsel des Speicherstands sichert Kaleido die Plugin-Daten. Die Sicherungen bleiben erhalten.
- Unter „Warum?“ siehst du jetzt auf Deutsch, ob Prisma den letzten Wert beibehalten hat oder ob Daten veraltet sind. Die Rohwerte findest du unter „Technische Angaben“.
- Plugins für SDK 0.1.0 bis 0.3.0 laufen weiter. Die neuen Funktionen stehen ab SDK 0.4.0 bereit.

## 0.1.0-beta.9

- Alle Seiten sehen jetzt gleich aus: Kaleido, die Plugin-Ansichten und die Einstellungsformulare haben dieselben Farben, Schriften, Abstände und Reiter wie Prisma.
- Plugins stehen mit lesbarem Namen da, in der Leiste, in der Hoheitsliste und im Journal.
- Die Hoheitsliste zeigt den Namen des Geräts, wenn Home Assistant einen kennt.
- Fachwörter sind durch verständliche Sätze ersetzt. Aktionen heißen zum Beispiel „Licht einschalten“, und Rohdaten im Journal findest du unter „Technische Angaben“.

## 0.1.0-beta.8

- Kaleido ist die linke Leiste, daneben steht das geöffnete Modul. Prisma erscheint dort mit seiner echten Oberfläche, nicht mehr als Nachbau. Dafür brauchst du Prisma ab 2.0.0b3. Mit einer älteren Version steht dort ein Hinweis, und du öffnest Prisma direkt.
- Beim Wechsel zu einem anderen Modul bleiben deine Eingaben in Prisma erhalten. Zurück, Neuladen und Links führen zur selben Prisma-Seite.
- Hell, Dunkel und die Farben gelten jetzt gemeinsam für Kaleido und Prisma. Deine bisherige Wahl übernimmt Kaleido einmal. Einzeln angepasste Farben in Kaleido entfallen; eigene Farbwelten legst du in Prisma an.
- Die bisherigen Reiter Verträge, Entwürfe und Diagnose in Kaleido gibt es nicht mehr. Alles davon findest du in Prisma selbst.

## 0.1.0-beta.7

- Mit Prisma 2.0 trägst du unter `prisma_target_read_token` den Schlüssel „Geräte-Auskunft“ ein. Er darf nur nachschlagen, welche Entität zu einer Lampe gehört. Ohne ihn nutzt Kaleido wie bisher `prisma_admin_token`.
- Kaleido räumt erledigte Ereignisse einen Tag nach ihrem Ablauf aus der Datenbank. Offene Ereignisse bleiben.
- Neue Anleitung: [Luma in Kaleido installieren](https://github.com/Levtos/kaleido/blob/main/docs/luma-installieren.md).
- Kaleido liest Lampen direkt aus den Lampenverträgen von Prisma ab 1.3.0. Dafür brauchst du zusätzlich `prisma_admin_token`: Kaleido fragt damit ausschließlich ab, welche Entität zu einer Lampe gehört. Der Systemstatus zeigt, ob alle Lampen bereit sind oder warum nicht.
- Eine stromlose Lampe behält ihre Sperren und offenen Bedienungen. Nach einem Neustart von Prisma oder einer neuen Aktivierung geht es ohne dein Zutun weiter. Zeigt eine Lampe auf ein anderes Ziel, prüft Kaleido die Hoheit neu und holt nichts nach.
- Das Journal nennt statt der Entität die Ressource, eine Bindungsreferenz und die Registry-Revision. Der Filter „Entität“ heißt jetzt „Ressource“. Ältere Zeilen erscheinen ohne Ziel.
- Plugins können auf Taster und Bewegungsmelder aus Prisma reagieren. Jedes Ereignis zählt genau einmal, nach einem Neustart wird nichts nachgeholt. Der Systemstatus zeigt, ob Ereignisse ankommen, das Journal nennt verpasste und verworfene.
- Das SDK 0.3.0 ergänzt dafür die Angabe `prisma` je Ereignisart. Plugins für 0.1.0 und 0.2.0 laufen unverändert weiter.
- Sichere vor dem Update deine Datenbank. Beta 6 startet nach der Migration 018 nicht mehr mit ihr.

## 0.1.0-beta.6

- Mit `dispatch_min_interval_ms` stellst du den Abstand je Kanal ein (Standard 300 ms). Mit `dispatch_max_per_second` begrenzt du alle Plugins zusammen (Standard 20 Sendungen pro Sekunde). Einmalaktionen zählen mit. Bei schnellen Änderungen bleibt der neueste Sollzustand vorgemerkt.
- Du kannst in einer unterstützten Modulansicht eine Bedienung auslösen, die letzte Entscheidung lesen und Listen bearbeiten. Bei gleichzeitigen Änderungen bleibt dein Entwurf erhalten.
- Der Sendeweg prüft jeden Kanal einzeln. Neue Entscheidungen ersetzen nur die betroffenen Aufträge. Zwei Kanäle desselben Geräts behalten eigene Rechte.
- Nach einer fehlenden Quittung kann das Plugin die betroffene Sperre mit einem neuen Prisma-Beleg lösen. Kaleido wiederholt die Aktion dabei nicht.
- Die globale Sendefreigabe bleibt beim Start geschlossen. Das neue Prüfmodul ist nicht aktiviert. Die Freigabe echter Geräte steht weiterhin aus.

## 0.1.0-beta.5

- Eine bestätigte Pause bleibt beim Start erhalten. Die Pluginliste zeigt Versandsperren an. Nach einem Versionswechsel prüfst du zuerst Journal, Herkunft und Ist-Zustand, bevor du ein bestehendes Plugin wieder freigibst.
- Das Journal unterscheidet den vorbereiteten Versuch, die Übergabe an Home Assistant und dessen Antwort. Bei einer neuen Bindung erhält das Plugin keine alte Quittung.
- Die Rückkehr zu Beta 4 benötigt die vorherige externe Datenbank und die passenden Betriebsdateien. Entferne das Timer-Beispiel vor der Rückkehr aus der Registrierung. Beta 4 akzeptiert trotz derselben SDK-Version keine Plugin-Ansicht. [Rückweg und Grenzen](https://github.com/Levtos/kaleido/blob/main/docs/rc-korrekturen.md)

- Eingerichtete Plugins können eine vorgebaute Ansicht im gemeinsamen Designsystem anzeigen. Wenn eine Ansicht ausfällt, bleibt die Modulverwaltung erreichbar.
- Du kannst Plugin-Einstellungen speichern, auf Standardwerte zurücksetzen, importieren und exportieren. Gespeicherte Werte bleiben nach einem Neustart erhalten. Bei einem Schreibkonflikt kannst du den aktuellen Stand laden.
- Das SDK unterstützt reproduzierbares Offline-Replay. Zwei synthetische Beispiele zeigen einen Schalter und einen Timer.
- Nach einer unklaren Sendung bleibt die Ressource auch nach einem Neustart gesperrt. Beim Zielwechsel bleiben späte Rückmeldungen zum alten Ziel im Journal.
- Ein hängendes Plugin wird einzeln neu gestartet. Die anderen Plugins laufen weiter. Für jedes Plugin kannst du ein Speicherlimit festlegen.
- Kaleido verwirft verspätete Worker-Antworten und berechnet Fristen neu, die während einer Berechnung fällig wurden.
- Filtere das Journal nach Zeitraum, Plugin, Entität und Art oder Ergebnis. Die Warum-Ansicht verknüpft Entscheidung, Sendeversuche und Rückmeldungen. Du siehst, wann der Aufruf begann und endete.
- Scheitert der erste Worker-Start nach einem Plugin-Update, prüft Kaleido die vorige Version gegen die gespeicherten Einstellungen und die Datenbank. Nur eine kompatible Version kann wieder starten.
- Der optionale MCP-Zugang bietet elf Diagnosewerkzeuge mit eigenem Leseschlüssel. Er ist standardmäßig ausgeschaltet und erlaubt keine Verwaltung.
- Wenn Prisma eingerichtet ist, findest du Verträge, Feldzustände, Herkunft und Diagnose direkt in Kaleido. Du kannst nach Kennungen suchen und nach Qualität filtern.
- Mit einem separaten Admin-Zugang kannst du Anzeigenamen laden, Vertragsnamen und Beschreibungen ändern und einen Vorlagenwechsel als Entwurf speichern. Mit Prisma 1.1.0 und bestätigter Folgenprüfung kannst du den Entwurf nach einer getrennten Vorschau aktivieren. Ändern sich die Folgen oder ist der Auftrag endgültig gescheitert, musst du erneut prüfen und bestätigen. Bei älteren oder inkompatiblen Gegenstellen bleibt die Aktivierung gesperrt.
- Bei einem Prisma-Ausfall bleiben deine Plugin-Einstellungen erreichbar. Für die Prisma-Verwaltung und die MCP-Diagnose brauchst du getrennte Schlüssel.

## 0.1.0-beta.4

- Die neue Seitenleiste führt dich zu den eingerichteten Plugins und zu Kaleido.
- Status, Plugins, Hoheitsliste und Journal haben eine gemeinsame Navigation. Auf schmalen Bildschirmen öffnest du die Modulliste über das Menü.
- Unter „Erscheinungsbild“ kannst du Hell, Dunkel oder System sowie eigene Farben wählen. Die Einstellungen bleiben in deinem Browser gespeichert.
- Bei einer fehlgeschlagenen Aktualisierung siehst du den letzten bekannten Stand. Die betroffenen Schalter bleiben bis zur nächsten erfolgreichen Abfrage gesperrt.

Kaleido bleibt im E0-Testbetrieb für eine ausdrücklich freigegebene Testentität. Die Freigaben und der Sendeweg sind unverändert.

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
