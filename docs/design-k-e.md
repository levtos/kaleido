# K-E · Lichtbetrieb

Entwurf für [Kaleido #26](https://github.com/Levtos/kaleido/issues/26) vor Luma L1.
Basis ist Beta 5 (`ff3547a`). Dieser PR legt das Verfahren zur Prüfung vor.
Er ändert weder Laufzeit noch Freigaben.

**Eine Bedienung ist ein Eingang. Eine Entscheidung kann viele Ressourcen betreffen.
Jede Sendung hat ihren eigenen Lebenslauf.** Ein zweiter Tastendruck darf den ersten
nicht verschlucken. Ein neuer Helligkeitswunsch für eine Ressource darf die übrigen
19 nicht aus der Warteschlange werfen. Nach fehlender Quittung darf nur eine neue
Fachentscheidung auf bestätigter Grundlage die betroffene Ressource entsperren.

Maßgeblich sind [Entscheidungsakte](entscheidungsakte.md) und
[Issue #1](https://github.com/Levtos/kaleido/issues/1), insbesondere P0.2a, K3–K9,
K12, K14, K16, K21 und F1, dazu [Lastenheft](lastenheft.md) §§4–5,
[SDK](plugin-sdk.md) und [Luma-Design](https://github.com/Levtos/luma/blob/21cb3dce4c5e16865601461eb68ab42951b06eab/docs/design-luma.md)
§§2 und 11. Die Proben unten stammen aus §11. Sie sind Ausgangsbefunde, keine
in diesem PR ausgeführten Tests.

## 1. Was sich gegenüber Beta 5 ändert

| Befund | Beleg im aktuellen Stand | Entscheidung |
| --- | --- | --- |
| B11 | [Runtime._inputs und _targets](../src/kaleido/core/runtime.py#L360-L376) laufen nur über feste Manifestlisten. | Deklarierte Vorlagen werden je Installation mit logischen Referenzen belegt. |
| B6 | [Authority.check](../src/kaleido/core/authority.py) weist jedes nicht leere Datenobjekt zurück. [Options.ownership](../src/kaleido/host/options.py#L101-L109) erlaubt ein Ziel, [Host](../src/kaleido/host/__main__.py#L294-L304) nimmt das erste, [HA-Adapter](../src/kaleido/adapters/ha.py#L235-L259) prüft einen MQTT-Schalter. | Geprüfte direkte Ziele und enge Datenprofile am HA-Port. |
| B10 | [Auswertung und Versand](../src/kaleido/core/runtime.py#L483-L576) brechen bei neuer Slot-Generation ab. Bei 197 Meldungen in drei Sekunden kamen 4 von 6 Aufrufen durch, ohne Last 6. | Auswertung und Versand trennen. Nur die betroffene Ressource ablösen. |
| B8 | [Versuchsabschluss](../src/kaleido/core/runtime.py#L744-L794) hält die Sperre bei unbekanntem Ausgang oder Anmeldeergebnis. Selbst bestätigtes Ist half in der Probe erst nach [manueller Aktivierung](../src/kaleido/core/runtime.py#L204-L222). | Gebundene, protokollierte Freigabe je Versuch ohne Wiederholung. |
| B7 | [ViewProps](../frontend/src/plugin-panel.tsx#L8) kennt nur Plugin, Konfiguration und Betriebszustand. Beim Zustandsweg sah der Worker nur das zweite von zwei Ereignissen (B1). | Geordnete Ereignisse neben dem neuesten Zustand und eine lesende Entscheidungsansicht. |
| B14 | Verschachtelte Werte erscheinen als JSON-Text. [SettingsChange und save](../src/kaleido/api/plugin_ui.py#L17-L75) können bereits ganze Objekte prüfen und speichern. | Die Ansicht verwendet denselben Dienst mit der beim Bearbeiten gelesenen Revision. |

## 2. B11 · Vom Manifest zur wirksamen Ressourcenliste

Das Manifest darf zusätzlich `resource_templates` deklarieren. Jede Vorlage nennt
einen stabilen Schlüssel, erlaubte Dienste und die benötigten Feldnamen je Rolle
(Ist, Herkunft, ggf. Fähigkeiten). Die Installation wählt in einem schema-validierten
Konfigurationsfeld Paare aus Vorlage und logischer Prisma-Ressource. Das folgende Beispiel belegt
zwei synthetische Ressourcen im selben Plugin.

```json
[
  {"template": "adjustable", "resource": "fixture.a"},
  {"template": "binary", "resource": "fixture.b"}
]
```

Die Vorlage bestimmt die Obergrenze der Rechte. Die Auswahl enthält weder Zieladresse
noch frei wählbare Verträge, Dienste oder Parameterrechte. Keine Wildcard, keine
vorab reservierten Plätze. Null Belegungen erzeugen keine Eingänge, Ansprüche,
Fehler oder Aufrufe. Feste Einträge bleiben gültig. Doppelte Schlüssel, Kollisionen
mit festen Ressourcen und unbekannte Vorlagen scheitern vor dem Speichern.

1. Der Resolver erweitert [PrismaResolver](../src/kaleido/adapters/prisma.py)
   hinter dem vorhandenen Port. Aus **einem** bestätigten Consumer-Stand kommen
   je Ressource Ziel, Ist- und Herkunftsreferenz samt Bindungsrevision. Die
   Auswahl folgt K8. Keine lokale Zuordnungstabelle und kein HA-Lesepfad für Ist.
   Ein fehlender oder gemischter Nachweis sperrt den betreffenden Ausgang sichtbar.
   Die E0-Konvention bleibt auf das alte Prüfprofil begrenzt.
2. Dieselbe unveränderliche Expansion steuert Abonnements bzw. Änderungsvergleich,
   Worker-Eingänge, Ausgabeprüfung einschließlich `Once`, Ansprüche, Diagnose und
   Replay. Der Fachkern erhält logische Namen, Feldumschläge und eine opake
   Bindungskennung. Nur der Host kennt die aufgelöste Entität. Eine Ausgabe für
   eine unbelegte Ressource macht das Ergebnis ungültig, kein Teilwiderruf.
3. Aktivierung und Konfigurationswechsel prüfen unter der Verwaltungssperre alle
   Ansprüche einschließlich Mitglieder. Zwei logische Namen für dasselbe Ziel oder
   Überschneidungen mit einem aktiven Plugin werden abgewiesen. Bei späterer
   Kollision beide betroffenen Wege sperren, Konflikt anzeigen. Kein automatischer
   Hoheitswechsel. Auch eine bereits aktive Konfiguration erwirbt keine Rechte.
4. Bei Entfernung oder Neubindung die betroffene Bindung sofort ungültig machen,
   wartende Aufträge verwerfen, alte Rückmeldungen nur am alten Versuch ergänzen.
   Auch A → B → A erzeugt neue Generationen. Keine Rückstellung am alten Ziel.
   Erst nach neuer Auflösung, Hoheitsprüfung und Neuberechnung darf gesendet werden.
   Eine alte Unsicherheit bleibt erhalten (§5). Unberührte Bindungen bleiben stabil.

**Externe Voraussetzung.** [Prisma #277](https://github.com/Levtos/prisma/issues/277)
ist offen. Gebraucht werden atomare K8-Zuordnung einschließlich Wechselkennung,
Fähigkeiten, Zeit und eindeutige Beobachtungsreferenz für Ist und zugehörige
Herkunft, auch bei erneut bestätigtem gleichem Wert. Die genaue Feldabbildung
folgt dem veröffentlichten Consumer-Vertrag. Bis dahin mit einem synthetischen
Port testen und bei fehlendem Beleg gesperrt bleiben. Keine Prisma-Änderung in K-E.

## 3. B6 · Ein Sendeweg mit begrenzten Rechten

[Action](../sdk/src/kaleido_sdk/__init__.py#L120-L124) trägt bereits Dienst und Daten.
Der Fachkern übersetzt seine Absicht und berücksichtigt Gerätefähigkeiten.
Der Host liefert dem allgemeinen Berechtigungsschritt ein geprüftes Profil aus dem
HA-Adapter. Der Kern führt keine Liste von Lichtdomänen, berechnet keine Farben
und prüft keine Gerätewirkung. Das Profil begrenzt, welche Daten einen freigegebenen
Empfänger erreichen dürfen. Der dynamische HA-Katalog bleibt maßgeblich für
Verfügbarkeit und Änderungen, HA übernimmt die endgültige Dienstvalidierung (K14).

| Direktes Profil | Erlaubte optionale Schlüssel in `Action.data` |
| --- | --- |
| `light.turn_on` | `brightness` als ganze Zahl 1–255, entweder `color_temp_kelvin` als positive ganze Zahl oder `xy_color` als Paar endlicher Zahlen in [0,1], dazu optional `transition` in Sekunden, endlich und ≥ 0 |
| `light.turn_off` | Nur `transition` wie oben |
| `switch.turn_on`, `switch.turn_off` | Nur leeres Objekt |

Einschalten ohne Farbparameter ist erlaubt. Aus wird ausdrücklich angefordert.
Keine Typumwandlung von Text oder Bool, kein Abschneiden, kein Mischen beider
Farbmodelle. Unbekannte Schlüssel, andere Arrays, verschachtelte Objekte,
Zielangaben jeder Art und indirekte Dienste sind ausgeschlossen. Aus den geprüften
Daten ein neues Objekt bilden. Nur das aufgelöste Einzelziel geht in `target`.
Bei `only_on` ist ausschließlich parameterloses Einschalten erlaubt, auch bei
`Once`. Keine Ausschaltwirkung über Helligkeit null, Umwege oder Dienstfreigaben.

**Prüfkette für jede Herkunft des Wunsches**

1. Host und App-Optionsschema unterstützen mehrere explizite Hoheitseinträge.
   Doppelte Einträge bleiben Fehler. Standard ist `keiner`, globaler Start gesperrt.
   Bestehende Testfreigaben erhalten beim Upgrade keine zusätzlichen Parameterrechte.
   Erweiterte Profile müssen je Ziel ausdrücklich gewählt sein.
2. Der Adapter ersetzt das Einzelziel durch Nachweise je Ziel. Beim Verbindungsaufbau
   Katalog und Struktur einmal laden, Registry-Identität, Plattform, direkte
   Adressierbarkeit und Ausschluss von Gruppen je Kandidat prüfen. Für den ersten
   Ausbau nach [Review #28](https://github.com/Levtos/kaleido/pull/28)
   native Kanäle über Plattform, Registry und Gerät prüfen (A1). MQTT über
   Zigbee2MQTT, Shelly und ESPHome können Einzelkanäle liefern. Zwei Kanäle
   am selben Gerät behalten eigene Hoheit und Aufträge (A2). Ein Domänenpräfix oder fehlende
   Mitgliederliste allein genügt nie. Bei unbekannter Plattform, Sammelziel,
   Identitätswechsel oder unklarem Nachweis sperren. Keine automatische Übernahme
   einer gleichnamigen Ersatzentität. Die Freigabe an die bestätigte Identität binden.
3. Registry-, Mitgliedschafts- und Katalogänderungen entwerten betroffene Nachweise
   sofort. Gebündelt und begrenzt erneuern, keine vollständige Zustandsabfrage je
   Lampe. Fehlt eine verlässliche Änderungsüberwachung, bleibt der Weg geschlossen.
   Nach Verbindungswechsel erst vollständigen Katalog und Zielnachweise abwarten.
4. Vor Reservierung und nach jedem wartenden Schritt spätestens im
   [Socket-Prädikat](../src/kaleido/adapters/ha.py#L293-L334) erneut prüfen, ob
   Plugin aktiv, globale Freigabe offen, Prisma synchron, HA bereit, Auftrag aktuell,
   Bindung unverändert, Hoheit exklusiv, F1 erfüllt, Dienst im wirksamen Manifest
   und Katalog, Profil und Frist gültig sind. Adapter prüft Ziel und Daten auch
   selbst. Kein Sonderweg über Ansicht, Einstellungen oder Entsperrung.
5. Bei Annahme mit Kontext sofort und vor dem nächsten Auftrag
   `traber.register_context(context_id, producer_id, lifetime_s)` mit Antwort
   anfordern. Genau eine feste Producer-ID des Plugins. Die Anmeldung der bereits
   erfolgten Sendung auch bei inzwischen geschlossener Freigabe abschließen.
   Kein Kontext bedeutet unbekanntes Anmeldeergebnis. Keine Ersatz-ID, kein Retry.
   `sent` belegt Annahme durch HA, keine Wirkung.

## 4. B10 · Welche Aufträge bleiben gültig?

Die Slot-Generation dient heute sowohl als Wecksignal als auch als Abbruchgrund.
Das kann bereits die Speicherung eines Worker-Ergebnisses verhindern. K-E trennt
drei Dinge. Der Slot sammelt den neuesten Prisma-Zustand, ein Worker verarbeitet
jeweils einen eingefrorenen Stand und ein gemeinsamer Sender bearbeitet die
bestätigten Aufträge fair. Ein Eingangswechsel während der Berechnung markiert
den Folgelauf. Er entwertet für sich allein weder den laufenden Schritt noch
alle wartenden Sendungen. Pro Plugin gibt es nur eine laufende Auswertung.
Für sicherheitsrelevante Änderungen reicht ein Folgelauf allein nicht.
Ändert sich der gebundene Ist- oder Herkunftsumschlag, ruht der Versand für
diese Ressource bis zur Fachentscheidung mit dem neuen Stand. Der Kern vergleicht
nur die Eingangsrevisionen. Das Plugin bestätigt die Fortsetzung oder widerruft
sie. Andere Ziele und unbeteiligte Publikationen blockieren den Versand nicht.
Ergebnisse alter Worker, alter Einstellungen oder eines verlorenen
Synchronisationsstands dürfen keine neuen Aufträge freigeben.

**Vertrag für D2 und K4.** Ein neuer optionaler Schlüssel `Desired.request_id`
bezeichnet einen Sendeversuch innerhalb einer logischen Ressource. Das Plugin
vergibt ihn deterministisch aus seinem fachlichen Vorgang, etwa Zielgeneration
und Versuchsnummer. Es setzt die Aktion einmal und trägt danach bei gleichem
Soll nur die Kennung weiter, solange der Auftrag gültig bleibt. Damit kann es bei
gleichem Soll ausdrücklich abbrechen, etwa nach einem manuellen Eingriff.
Ein bloßer Vergleich von `value` könnte diesen Fall nicht erkennen.

| Nächster erfolgreich gespeicherter Stand | Folge für den wartenden Auftrag |
| --- | --- |
| Gleiches Soll, gleiche Kennung, Aktion fehlt oder ist identisch | Platz, ursprüngliche Daten und Korrelation behalten. Nach Abschluss keine erneute Sendung. |
| Ressource fehlt, Kennung entfällt oder Soll wird ohne neuen Auftrag geändert | Widerrufen und als `suppressed` mit Grund abschließen. |
| Neuer Auftrag mit neuer Kennung | Vorgänger ablösen, Nachfolger genau einmal einplanen. |
| Bekannte Kennung mit anderen Daten oder anderem Soll | Vertragsfehler, kein Teilcommit. Eine Kennung ohne Aktion legt nie einen Auftrag an. |
| Bisheriges Plugin ohne Kennungen | Gleiche durchgängig vorhandene Aktion bleibt bestehen. Auslassen beendet sie wie bisher. |
| Fehler, unvollständiges oder verspätetes Ergebnis | Kein Widerruf durch Fehler. Gestörtes Plugin einfrieren, nach K7 neu berechnen. |

Beispiel mit blockierter erster HA-Antwort. A läuft, B und C warten. Die nächste
Entscheidung behält B mit seiner Kennung und ohne Aktion, ersetzt C durch C2.
Am Socket erscheinen A, B und C2. C bekommt `suppressed` an seiner ursprünglichen
Entscheidung. Eine verspätete Antwort auf A kann einen Nachfolger von A weder
bestätigen noch löschen. Der Fachkern erhält die jeweilige Auftragskennung mit
dem Feedback. Eine fehlende Antwort bleibt für ihn unbekannt (D3–D5).

**Ablauf und Grenzen**

- Je Plugin eine geordnete Menge sendebereiter Ressourcen, pro Ressource höchstens
  ein wartender Sollauftrag neben dem laufenden Versuch. Identische Fortsetzungen
  behalten ihre Position. Ein häufig geändertes Ziel kommt nach Bedienung ans Ende.
  Zwischen Plugins reihum wählen. Ein gemeinsamer Sender mit bestehendem
  `send_lock`, begrenzter Rate und höchstens einem laufenden HA-Aufruf verhindert
  Lastspitzen. Weder Worker noch Eingangsannahme warten auf die Quittung.
- Die neue Entscheidung wird unter einer kurzen Sperre je Plugin mit dem
  Versandbeginn geordnet. Während des Entscheidungscommits darf kein alter
  Auftrag neu an den Socket gehen. Erst nach Commit die wartende Menge abgleichen.
  Kein Datenbank-Lock über HA-I/O. Vor der tatsächlichen Übergabe nochmals
  Auftragskennung und Sicherheitsgeneration prüfen. Bis dahin kann ein Auftrag
  abgelöst werden. Ab Übergabe ist er unterwegs, das Ergebnis gehört immer
  zum ursprünglichen Versuch. Bindung, Kontext und Korrelation im Auftrag
  festhalten, nie aus dem inzwischen weitergelaufenen Slot nachlesen.
- `Once` bleibt eine eigene, begrenzte FIFO mit UTC-Frist und dauerhafter
  Reservierung je Plugin und ID vor Versand. Eine spätere Auswertung ohne
  dieselbe Einmalaktion löscht sie nicht. Keine Verschmelzung verschiedener IDs.
  Vor Übergabe Ablauf und alle Sperren prüfen. Für das neue Profil höchstens
  eine Aktion pro Ressource und Auswertung, auch über beide Ausgabearten.
  Beim Ersetzen eines noch wartenden Sollauftrags durch eine Einmalaktion
  die Sollkennung ausdrücklich zurückziehen. Sonst Ergebnis als mehrdeutig ablehnen.
- Pro Plugin und Ressource die verwendeten Auftragskennungen mit dem
  ursprünglichen Versuch verknüpfen und ihre Eindeutigkeit beim Commit sichern.
  Eine bereits abgeschlossene Kennung kann auch nach Wiederanlauf keine
  Sendung erzeugen. Das Plugin hält die fachliche Zielgeneration im Zustand.
- Speicher vor Annahme begrenzen. Plätze für K5-Antworten samt maximaler
  Nachrichtengröße vor Einplanung reservieren. Wenn die Kapazität erschöpft
  ist, keinen weiteren Auftrag still übernehmen oder verdrängen. Auswertung
  vor Commit anhalten, Überlast melden und nach Entlastung aus aktuellen Daten
  rechnen. Platz für den abschließenden Versuch und das Lesen seines Feedbacks
  separat vorhalten. Keine unbeschränkte Task- oder Antwortliste.
- Pause, geschlossene Sendefreigabe, HA-Ausfall, Resync oder Neustart entwerten
  ausstehende Sendungen. Keine Befehle für später sammeln. Abbruchgrund und K5
  festhalten, in Übergabe befindliche Versuche konservativ behandeln.
  Nach Rückkehr aktuelle Auswertung mit leerer Sendeliste. Eine Änderung der
  Konfiguration invalidiert Aufträge der alten Revision. Reine Neubindung
  betrifft nur die jeweilige Ressource. Kein Wiederaufbau aus dem Journal.

## 5. B8 · Eine Sperre gezielt auflösen

Die [bisherige Sicherung](dispatch-recovery.md) bleibt vor jedem Socket-Aufruf
erhalten. `protect` schreibt mit dem Versuch zusätzlich Bindungskennung, Versuch-ID,
Beobachtungsreferenz vor Versand und Zeit. Ein laufender Versuch ist nicht
entsperrbar. Bei fehlender Quittung (`unknown_outcome`), fehlendem Kontext nach
Annahme oder `unknown_result` der Anmeldung bleibt die Sperre dauerhaft bestehen.
Auch ein Absturz zwischen Versuch und Abschluss hinterlässt sie. Ungeklärte
Versuche nach Neustart als solche kennzeichnen und einen neuen Beobachtungsbeleg
nach Wiederanlauf verlangen. Andere Ressourcen laufen weiter.

Eine ausdrückliche HA-Ablehnung ist `rejected`. Eine abgelehnte Anmeldung ist
ein technischer Fehler bei `sent` mit Herkunftsanmeldung `rejected`. Wie bisher
sind beide von einem unbekannten Ergebnis getrennt. Der Prisma-Herkunftsbefund
bleibt unabhängig davon maßgeblich. Bei ungeklärter Herkunft unterbindet das
Plugin neue Automatik und zieht wartende Wünsche zurück (K6). Ein späteres
manuelles Ergebnis bleibt wirksam. Kein Ableiten aus dem Kontext allein.

**Beispiel für Ressource B**

1. Versuch V endet ohne Antwort. Der Host protokolliert den Ausgang, setzt eine
   zeitliche Untergrenze am Ende der Unsicherheitserkennung und verwirft wartende
   Nachfolger für B. Der nächste Aufruf erhält neben K5 die offene Sperre mit
   Versuch, Bindung und Beobachtungsgrenze. Auch nach Verbrauch des Feedbacks
   bleibt diese Information verfügbar. Es gibt keinen automatischen Zeitablauf.
2. **Nur der Fachkern** beurteilt an den Prisma-Umschlägen, ob ein frisches,
   bestätigtes Ist nach dem Vorfall vorliegt, die Herkunft geklärt ist und
   seine Fristen und manuellen Ausnahmen berücksichtigt sind. Bei fehlenden,
   gehaltenen, veralteten, widersprüchlichen oder unbekannten Belegen keine
   Freigabe. Ein bestätigter abweichender Wert kann die Unsicherheit klären.
   Die Entscheidung, ob daraus ein neuer Bedarf folgt, bleibt separat.
3. Das Plugin liefert `ReleaseGuard(resource, attempt_id, binding_ref,
   observation_ref)` in `Evaluation.releases` mit Regel und Grund. In diesem
   Schritt ist für B weder eine Aktion noch eine Fortsetzung zulässig.
   Andere Ressourcen dürfen handeln. Der Host prüft ausschließlich die
   Zuordnung zum offenen Versuch, dieselbe aktive Bindung, den aktuellen
   synchronen Eingangsstand und die referenzierte spätere Beobachtung.
   Die Referenz muss aus den für diesen Aufruf gelieferten Daten stammen.
   Ein neuer Publikationszähler für fremde Felder, ein altes `since` oder
   eine neue Hülle um denselben Messpunkt genügen nicht. Bei unklarer
   Zeitordnung oder Epochenwechsel ohne neuen vergleichbaren Beleg gesperrt
   bleiben. Keine Berechnung von Frische, Toleranz oder Soll-Ist im Kern.
4. Unter der Bindungssperre konditional genau die passende Sperrzeile entfernen.
   Entscheidung, Zustandsänderung und Freigabebeleg mit Verweis auf V in
   derselben Transaktion sichern. Bei konkurrierendem Wechsel, falscher ID,
   doppeltem Antrag oder Schreibfehler kein Erfolg und kein Versand aus
   diesem Ergebnis. Bei unklarem Commit zuerst aus PostgreSQL abgleichen.
   Ablehnung mit Grund sichtbar machen. Kein Freigabe-Endpunkt für die Ansicht.
5. Die Freigabe allein sendet nichts. Frühestens ein neuer Auswertungsanlass
   (etwa eine gesetzte Prüffrist) mit neuer Kennung und sämtlichen Prüfungen
   aus §3 kann senden. Alte `Once`-Reservierungen bleiben bestehen. Die
   globale Sperre und die Hoheitsliste werden nie durch eine Freigabe verändert.

Für alte Sperren ohne Beleg, gewechselte Bindungen und insbesondere
`__upgrade__` bleibt der dokumentierte, bewusste manuelle Abgleich über
Pause und Aktivierung mit Journal erhalten. Eine automatische Reaktivierung
hebt keine Sperre auf. Der neue Pfad kann weder diese Sammelsperre noch
eine fremde Sperre beseitigen. Bei einer manuellen Gesamtfreigabe weiterhin
alle betroffenen Ressourcen vor Bestätigung anzeigen und den Stand atomar prüfen.

## 6. B7 · Bedienung und gemeinsamer Eingang mit K-B

**Ein gemeinsamer SDK-Eingang, getrennte Quellen und Quittungen.** Für
[K-B in #11](https://github.com/Levtos/kaleido/issues/11#issuecomment-7749950903)
und die Ansicht gelten dieselben Anforderungen an Reihenfolge, Gültigkeit,
Verbrauch und Replay. Ein aktueller Zustandswert in `InputRef` verliert Flanken.
`Once` ist ein Ausgang und quittiert keine Eingabe. Beide scheiden als Transport aus.

| Gemeinsames Feld | Ansicht in K-E | Prisma in K-B, später |
| --- | --- | --- |
| `source, stream, epoch, sequence` | Host vergibt Quelle, Plugin-Strom, Laufepoche und fortlaufende Annahmenummer | Prisma-Strom mit eigener Epoche und Cursor |
| `event_id, kind, payload` | Eine ID je bewusster Bedienung, Typ und Nutzdaten laut Manifest | Ursprüngliche Ereignis-ID und deklarierte Daten, etwa zwei identische Gesten mit verschiedenen IDs |
| `occurred_at, valid_until` | Hostzeit in UTC und begrenzte Gültigkeit laut Deklaration | Quellzeit und Gültigkeit aus dem Strom |
| `order` | Fortlaufende Annahmefolge je Plugin über alle Quellen, im Replay festgehalten | Reihenfolge innerhalb der Quelle bleibt gewahrt, keine Sortierung nach Geräteuhren |

K-E implementiert nur den Ansichtsadapter. [Prisma #281](https://github.com/Levtos/prisma/issues/281)
liefert für die spätere Anbindung den Cursor. K-B prüft dann Lücken, meldet
`resync_required` und setzt nach Neustart oder Resync am aktuellen Ende auf.
Die Quelle darf ihren Cursor nur zusammen mit dem verarbeiteten Fachzustand
fortschreiben. Kein Nachspielen alter Taster oder Bewegungsflanken.

### Von der Ansicht zum Worker

1. Der Host ergänzt die bisherigen Props um `submitEvent`, `lastDecision`
   und die Einstellungsfunktionen aus §7. Die Ansicht übergibt Typ, Nutzdaten
   und eine pro Geste einmal erzeugte ID. Bei unklarer HTTP-Antwort dieselbe
   ID abfragen, nie automatisch eine neue erzeugen. Zwei echte Bedienungen
   bleiben zwei Ereignisse, auch bei identischem Inhalt.
2. Vorgeschlagen ist `POST /api/v1/plugins/{name}/events` mit ID, aktueller
   Ansichtsepoche, Konfigurationsrevision, Typ und Daten. Host prüft Ingress,
   Schreibrecht, Ursprung, Plugin und Version, aktiven Betriebszustand,
   Synchronisation, Revision, eindeutige JSON-Schlüssel, Größenlimit und
   geschlossenes Manifest-Schema. Nur deklarierte logische Argumente,
   keine HA-Ziele, Dienste, freien Skripte oder vertraulichen Daten.
   Quelle und Reihenfolge kann der Browser nicht setzen. Vor Annahme
   falsche Daten mit 400, fehlendes Recht mit 403, veraltete Sicht mit 409
   und volle Warteschlange mit 429 ablehnen. Kein automatischer Wiederanlauf.
3. Pro Plugin geordnet und dauerhaft annehmen. Eindeutigkeit über Plugin,
   Quelle, Strom, Epoche und ID in PostgreSQL erzwingen. Identische Wiederholung
   liefert den vorhandenen Beleg, geänderter Inhalt unter derselben ID ergibt
   409. Erst nach Commit 202 mit ID und Stand zurückgeben. Eine lesende
   Statusabfrage unter `events/{id}` zeigt ausstehend, verarbeitet mit
   Entscheidung, abgelaufen oder verworfen mit Grund. Annahme verspricht
   weder eine Sendung noch deren Wirkung.
4. Eine nicht leere FIFO weckt den Worker unabhängig vom zusammengefassten
   Zustand. Einen geordneten gültigen Präfix passend zum IPC-Budget abtrennen,
   Rest weiter vormerken. Für zwei schnelle Umschalter beide in Reihenfolge
   auswerten, auch wenn am Ende derselbe Sollwert herauskommt. Kein Überschreiben
   durch `Slot.offer`. Vor dem Commit Gültigkeit und Epoche erneut prüfen.
   Bei Ablauf das Ergebnis zurückweisen, den Ablauf dokumentieren und den
   gültigen Rest neu auswerten. Kein stilles Überspringen.
5. Die Verbrauchsmarke des Präfixes, die verwendeten Feedback-IDs, Fachzustand
   und Entscheidung gemeinsam committen. Ein Rollback verbraucht nichts.
   Bei unklarem Commit den gespeicherten Stand neu laden. Eine reine Berechnung
   darf wiederholt werden, ihre Wirkung auf den Fachzustand höchstens einmal.
   Keine Zusage einer genau einmaligen physischen Ausführung. Beim Ende der
   Plugin-Sitzung, bei Pause, Ausfall, Resync oder Neustart offene Bedienungen
   mit Grund abschließen und Epoche wechseln. Alte HTTP-Wiederholungen bleiben
   wirkungslos. Bei Konfigurationswechsel offene alte Eingaben sichtbar verwerfen.
   Bei geschlossener Sendefreigabe entsteht auch aus einer angenommenen Bedienung
   kein später abzuarbeitender Sendewunsch.

### Was die Ansicht lesen darf

`GET /api/v1/plugins/{name}/decision` liefert die letzte bestätigte Entscheidung
dieses Plugins als eigene Projektion aus dem Journal. Enthalten sind Zeitpunkt,
Korrelation, Revision, logischer Sollwert, Regel-IDs, verständlicher Grund,
Bedarf und getrennt der bekannte Ausführungsstand. Fehlende Entscheidung ist
ein leerer Zustand. Nach Versions- oder Bindungswechsel alte Ergebnisse als
historisch markieren. Keine privaten Rohdaten, Zieladressen, internen Zustände
oder fremden Entscheidungen. Nach Ereignisabschluss und Wiederverbindung neu
lesen. Verspätete Antworten dürfen eine neuere Anzeige nicht ersetzen.

Das ES-Modul läuft wie bisher als vertrauenswürdiger Code im selben Browserkontext.
Gebundene Callbacks sind keine Sandbox. Der Server autorisiert jeden Zugriff
für den angemeldeten Bediener und prüft Zielplugin und deklarierte Operation.
Die MCP-Erweiterung vom 01.01.2027 verwendet die in K22 festgelegten Ableitungen aus denselben Serverprüfungen. Shell-Zugriff und Zugangsdaten im Modul bleiben ausgeschlossen.

## 7. B14 · Einstellungen aus der eigenen Ansicht

Die Ansicht erhält zusätzlich zum geklonten Konfigurationsobjekt
`revision`, `schemaVersion` und `saveSettings(draft, baseRevision)`.
Der Host bindet Plugin und Schema an den geladenen Stand. Die Ansicht bearbeitet
Listen und verschachtelte Werte lokal. Sie speichert das vollständige Objekt
über den vorhandenen [GET/PUT-Weg](../src/kaleido/api/http.py#L31-L34)
mit `plugin, revision, schema_version, configuration`. Kein Schreiben über
Bedienereignisse. Beim Öffnen des Editors die Basisrevision einfrieren.

[Runtime.configure](../src/kaleido/core/runtime.py#L135-L164) prüft wie bisher
Schema, geschützte Felder und Revision einschließlich bedingtem Datenbankschreiben.
Zusätzlich die Expansion aus §2 vor dem Wechsel prüfen. Bei Erfolg den bestätigten
Stand in den gemeinsamen Abfragecache übernehmen und beide Ansichten aktualisieren.
Nur eine echte Änderung löst die Neuberechnung aus. Bei 409 bleibt der Entwurf
erhalten. „Die Einstellungen wurden geändert. Lade den aktuellen Stand und prüfe
deine Änderungen.“ Kein automatisches Überschreiben, auch nicht nach erneutem Laden.
Bei Validierungsfehlern keine Teiländerung. Bei unterbrochener Antwort zuerst
Stand lesen. Schemaformular, Import, Export und Rücksetzen bleiben nutzbar.

Beide Wege nutzen die vorhandene React-Shell und das versionierte UI Kit gemäß
[ADR 0003](https://github.com/Levtos/control/blob/main/docs/adr/0003-kaleido-app.md)
und [control #17](https://github.com/Levtos/control/issues/17). Deutsch, Tastatur,
sichtbarer Fokus, 44-px-Touchziele, Lade-, Leer-, Fehler- und Sperrzustände
mit Text. Bei fehlender Verbindung keine lokale Befehlswarteschlange.

## 8. SDK, Replay und Journal

- **SDK und Worker.** Die fünf Argumente von `evaluate` bleiben. Für das neue
  Profil wird `inputs` eine unveränderliche Mapping-Sicht auf die bisherigen
  Vertragsfelder mit zusätzlichen Attributen `events`, `resources` und
  `guards`. Im [IPC-Request](../src/kaleido/core/work_process.py) separat
  serialisieren und über denselben SDK-Konstruktor wie im Replay aufbauen.
  Keine künstlichen Prisma-Verträge. `Evaluation.releases` und Ereignisse
  standardmäßig leer, `Desired.request_id` und die Zuordnung in `Feedback`
  optional. `Once.id`, Ereignis-ID, Versuch-ID und Entscheidungskorrelation
  bleiben getrennt. Die sechs K5-Werte und die drei Anmeldeergebnisse bleiben
  unverändert. B13 bleibt Wunsch. Rückmeldungen kommen mit dem nächsten Anlass,
  das Plugin setzt weiter absolute UTC-Prüffristen.
- **Kompatibilität.** Neues Profil mit eigener exakter SDK-Version im Build.
  Für die bisherige `0.1.0` einen explizit getesteten Kompatibilitätsweg mit
  bisherigen fünf Argumenten, altem Mapping und ohne neue Rechte verwenden.
  Installation, Worker und Replay wählen denselben Vertrag. Unbekannte
  Versionen und neue Optionen in alten Manifesten scheitern geschlossen.
  Keine Lockerung auf beliebige Versionsbereiche. Alte Ansichten brauchen
  die neuen Props nicht. Gemeinsam mit dem SDK die Beispiele und
  `docs/plugin-sdk.md` samt vollständigem Hin- und Rückweg aktualisieren.
- **Replay.** [Sample, Frame und Checkpoint](../sdk/src/kaleido_sdk/replay.py)
  um geordnete Ereignisse, wirksame logische Belegung, Bindungs- und
  Beobachtungsreferenzen, Sperren, Konfigurationsstand und erwartete Freigaben
  ergänzen. Alle Eingaben tief isolieren. Vollständiges Soll einschließlich
  Kennungen, Aktionen, `Once`, Freigaben, Gründe, Zustand und Fristen vergleichen.
  Keine Ereignisse aus Zustandshistorie rekonstruieren. D1–D10 gelten weiter,
  insbesondere ganzzahlige Zustandswerte für Farbort und Zeiten, keine laufenden
  Zähler ohne fachlichen Wechsel, additive Einstellungen mit Standards.
  Keine echte Uhr, kein Netzwerk, kein produktiver Speicher oder Sender.
- **Speicher.** Additive SQL-Migration für Eingang und Verbrauch, ergänzte
  Sperrbelege und Verweise auf Versuche. Bestandszeilen ohne neue Metadaten
  bleiben manuell gesperrt. Keine Änderung der Plugin-Speicherrevision.
  Nur geänderte Zeilen je Auswertung in einer Transaktion. Keine unkontrollierte
  Vergrößerung des 128-KiB-Frames. Maximale Belegung, Zustand, Sperren,
  Ereignisse und reserviertes Feedback gemeinsam vorab in Bytes prüfen.
  Zu große Einzelobjekte vor Annahme zurückweisen. Kein Abschneiden.
  Bei Rollback unbekannte Migrationen weiter ablehnen, Rückkehr mit
  kompatiblem Stand und gesicherter Testwiederherstellung prüfen.
- **K12/K21.** [Entscheidung](../src/kaleido/core/runtime.py#L578-L640)
  um geordnete verbrauchte IDs samt tatsächlich genutzten, geprüften Daten,
  Belegung und Freigabeanträge erweitern. Anlass, alter Zustand, Konfiguration
  samt beiden Revisionen, UTC-Zeit, Versionen, Feldumschläge, pseudonyme
  Installation, Epoche, Sequenz und verwendete Rückmeldungen erhalten.
  Neue Ereignisse auch bei identischem Ergebnis dokumentieren. Wiederholte
  unveränderte Auswertungen ohne neue Fakten erzeugen keine Einträge.
  Versuch, Ablösung, Widerruf, Nicht-Handeln, Versand, Quittung, Kontext,
  Anmeldung und Freigabe mit Abschnittszeiten und Grund append-only an die
  ursprüngliche Korrelation hängen. Freigabe zusätzlich mit der entscheidenden
  Auswertung verknüpfen. Das reale Ziel bleibt im geschützten Betriebsjournal.
  Nur logische Referenzen in Replay, Beispielen und Repo. Wirkung bleibt ein
  Verweis auf Prisma. Keine zweite Wahrheitshistorie und keine Fachtabellen.

## 9. Abnahme im Build

Alle folgenden Prüfungen verwenden synthetische Daten. Sie entstehen mit dem
jeweiligen Baupaket und laufen gesammelt zum Abschluss. Die Messwerte sind
Ziele und werden berichtet. Für K-E zählen Korrektheit und Stabilität.

| Fall | Auslöser und erwarteter Beleg | Gegenprobe |
| --- | --- | --- |
| B11 | Dasselbe Paket mit 0, 1 und 20 Belegungen, gemischten Profilen, Hinzufügen und Entfernen. Nur belegte Felder und Rechte erscheinen. | Doppelbelegung, unbekannte Vorlage, fremde Ressource, atomarer Wechsel A → B → A während eines Aufrufs. Kein alter Versand und keine alte Quittung am neuen Ziel. |
| B6 | Erlaubte Kombinationen als exakte Socket-Nachrichten samt einzelnem Ziel prüfen. Je Annahme mit Kontext unmittelbar eine Anmeldung mit richtiger Producer-ID. | Zusätzlicher Empfänger, ungültiges Paar, Bool, Nullhelligkeit, Kelvin plus XY, Schalter mit Daten, fremde Hoheit, Gruppe, Skript, Szene, F1, Katalogwechsel und globale Sperre unmittelbar vor Übergabe. Null unzulässige Aufrufe, auch für Once. |
| B7 | Zwei IDs mit gleichem Inhalt vor einer Auswertung in Reihenfolge verarbeiten. Doppeltes paralleles POST und verlorene Antwort ergeben nur eine Zustandsänderung je ID. Warum-Ansicht mit passender Korrelation. | ID mit anderen Daten, falsche Revision, Überlauf, Ablauf, Resync, Crash vor und nach Commit. Keine zweite Wirkung, kein Nachholen. Quellenwechsel und Cursorlücke als SDK-Fixture ohne Prisma-Adapter testen. |
| B8 | Timeout für B, C sendet weiter. Gleicher alter Messpunkt hält B gesperrt. Neue bestätigte Beobachtung mit geklärter Herkunft erlaubt genau eine Freigabe. Erst neue Entscheidung sendet. Auch bei bestätigtem abweichendem Ist prüfen. | Fehlender Kontext, unbekannte oder abgelehnte Anmeldung getrennt testen. Falsche Versuch-ID, veraltete Bindung, ungeklärte Herkunft, Freigabe plus Aktion, Transaktionsabbruch, Neustart und Upgrade-Sperre. Keine automatische Wiederholung. |
| B10 | Mit Barrieren vor Reservierung, nach Schutzschreiben und direkt vor Socket-Übergabe ablösen. Unveränderte Aufträge laufen weiter. | Nach Übergabe nur noch Ergebnis zuordnen. Kein Doppelversand bei spätem Feedback, abgelaufener Once-ID, Wiederverbindung, Pause oder Worker-Fehler. |
| B14 | Zwei Browseransichten bearbeiten dieselbe Liste. Erste speichert, zweite erhält 409 und behält Entwurf. Nach bewusstem Abgleich sehen beide die bestätigte Revision. | Geschützte Werte, ungültige Einträge, fremdes Plugin, altes Schema und abgebrochene Antwort. Keine Teiländerung, kein versteckter Versand. Älteren gültigen Export mit Standards importieren. |

### Dauerlast mit dem Referenzplugin

Ein separat installierbares, standardmäßig inaktives Paket unter `examples/`
nutzt nur das SDK und das UI Kit. Es bildet vorgegebene synthetische Wünsche
auf 20 logische Einzelziele ab. Keine produktiven Lichtregeln. Echter Worker,
echter Host, isoliertes PostgreSQL, kontrollierte Prisma-Publikationen und
eine simulierte HA-WebSocket-Gegenstelle einschließlich Registry, Katalog,
Quittungen und Traber. Ein zweites Plugin prüft Fortschritt und Isolation.

1. Zunächst die Sechserprobe mit 197 Änderungen in drei Sekunden und einen
   ruhigen Kontrolllauf als Regression aufnehmen. Danach über viele Runden
   ohne Ruhephase alle 20 Ziele anfordern. Zwischen zwei bestätigten Aufrufen
   immer neue relevante Eingänge liefern, auch während Worker und Commit.
   In Folgeauswertungen die Kennungen ohne erneute Aktion fortführen.
2. Die erste Quittung kontrolliert zurückhalten. Von den wartenden 19
   Aufträgen zwei ersetzen und einen widerrufen. Den Eingangsstrom während
   der gesamten Abarbeitung fortsetzen. Erwartet sind genau 19 Übergaben
   einschließlich der ersten und der beiden Ersatzaufträge. Die drei alten
   Aufträge erscheinen nur als unterdrückt. In einer zweiten Runde ein Ziel
   ständig ändern, die übrigen 19 müssen weiter bedient werden.
3. Ein unabhängiges Testmodell führt je Ziel die gültige Kennung aus den
   vorgegebenen Schritten. An jeder Socket-Übergabe die beobachteten Daten
   gegen den zuletzt verbindlichen Stand prüfen. Je Runde die vollständige
   Menge und Häufigkeit vergleichen, auch Korrelation, Anmeldung und
   Journalabschluss. Fortschritt in Senderunden unter weiterlaufender Last
   nachweisen. Nur eine Endzählung nach Abschalten des Generators reicht nicht.
4. Fehlerläufe mit verzögertem Speicher, voller FIFO, abreißender Verbindung,
   unbekannter Antwort, Sperrwechsel, Neubindung und Ausfall eines Workers.
   Kein unbeschränktes Wachstum, keine Retry- oder Reconnect-Schleifen,
   keine Vollabfrage je Befehl. Queue-Tiefe, Auslassungsgründe, IPC-Bytes,
   Speicher, Datenbankschreibvorgänge, HA-Aufrufrate und Abschnittslatenzen
   mit Median und p99 berichten. Eine Simulation belegt keine reale Gerätezeit.

Zusätzlich zwei isolierte Offline-Durchläufe mit verschiedenen Hash-Seeds,
gesperrtem Netzwerk und identischen Frames bytegleich vergleichen. Gezielte
Abweichungen von Reihenfolge, Freigabe und Parametern müssen am richtigen Schritt
scheitern. Beide bisherigen Beispiele, Importgrenzen, Betrieb ohne Plugin,
Migration aus Beta 5 und Browserlauf mit vorgebautem Modul bleiben Regressionstests.

## 10. Baupakete nach Go

| Reihenfolge | Umfang | Fertig im gemeinsamen Build, wenn … |
| --- | --- | --- |
| 1 | SDK, Replay, IPC und Manifest einschließlich Ereignissen, Vorlagen und Sperren | Alte Beispiele und neue Frames reproduzierbar sind und ungültige Ausgaben scheitern. |
| 2 | Resolver-Port, App-Optionen, Host, Authority und HA-Adapter (B11/B6) | Die wirksame Liste alle Prüfungen steuert und nur belegte direkte Ziele mit erlaubten Daten passieren. |
| 3 | SQL, Store, Runtime und Journal (B10/B8) | Versand über Auswertungen hinweg fair bleibt und die Crash-, Freigabe- und Migrationsfälle bestehen. |
| 4 | Eingang, API, Plugin-Panel und gemeinsamer Einstellungsdienst (B7/B14) | Bedienung, Verbrauch, Warum-Ansicht und Konfliktfälle im Browser durchgängig belegt sind. |
| 5 | Referenzpaket, Dauerlast, SDK- und Betriebsdoku, CHANGELOG und nächste Beta | Die Matrix, fokussierte lokale Prüfungen und vollständige Pflicht-CI im Build-PR belegt sind. |

Ein Issue, ein Build-PR nach Designreview und Go. Claude prüft den gesamten
Bau vor Merge und Release. Die technische Abnahme von K-E ersetzt weder den
Prisma-Nachweis noch Bennis Live-Freigabe. Keine Installation oder Freigabe
echter Lampen. K-B-Adapter, Bildbedarf, Assets, K-F, Live-Simulation und ein
eigener Rückmeldungsauslöser bleiben außerhalb dieses Pakets.
