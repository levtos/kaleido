# K-G · Lampen und Ereignisse aus Prisma anbinden

**Gebaut** nach Bennis Go vom 24.12.2026 mit drei Ergänzungen aus dem Review (§9). Entwurf für [#34](https://github.com/Levtos/kaleido/issues/34) und [#30](https://github.com/Levtos/kaleido/issues/30), Basis Beta 6. Er ergänzt [K-E](design-k-e.md) §§2, 5 und 6. Geprüft gegen Prisma [`v1.3.0`](https://github.com/Levtos/prisma/tree/v1.3.0) und `claude/prisma-2.0-p7` (`31be8a8`). Nutzer ist Luma, Zweig `claude/luma-kernlicht` (`f609da2`).

## 1. Was Prisma wirklich liefert

- **Fehlende Herkunft ist ein Wert.** `origin`, `observation_id`, `observed_at` und `producer_id` sind immer vorhanden, ohne beobachtete Schaltung mit `status: unknown`. Das gilt nach einem Neustart und **nach jeder vollen Aktivierung** in Prisma, auch wenn die Lampe unverändert blieb.
- **`binding_revision` ist die Revision der ganzen Registry.** Eine volle Aktivierung ändert sie bei allen Lampen. Ein Teilspeichern erhöht nur die Registry. Unbeteiligte Lampen behalten den alten Wert, und die dokumentierte Abfrage damit ergibt dauerhaft 409.
- **Nicht erreichbar** heißt `reachable: false` und `snapshot: unknown`.
- **Prisma 2.0** liefert in der Probe dieselben Felder und Antworten. Neu sind `Retry-After` bei 429 und umbenennbare Kennungen. Zielabfrage und `?motion=` kennen nur die stabile Kennung. Kaleido verwendet deshalb immer den Schlüssel aus der Publikation.

## 2. Feldabbildung

Alles stammt aus einem Vertrag einer Publikation. Umschläge gehen unverändert an das Plugin.

| Kaleido | Prisma `resource.light` / `resource.cover` |
| --- | --- |
| `fields.actual` | `snapshot` |
| `fields.origin`, `reachable`, `observed_at`, `observation_id`, `producer_id` | gleichnamiges Feld, auch mit `unknown` |
| `Resource.observed_at` | spätester Zeitpunkt `snapshot.fields.*.at`, also die Messung |
| `Resource.observation_ref` | Prüfsumme aus Bindung, `observation_id` (oder leer) und Messzeit |
| `Resource.binding_ref` | HMAC aus logischer Kennung und Ziel, Schlüssel ist die geheime Installations-ID |

Der Kanal öffnet, wenn `resource_id` und `binding_revision` gültig und gesund sind, `snapshot` gültig ist und dieselbe Kennung und Revision nennt und das Ziel aufgelöst ist. **Die Herkunft ist keine Bedingung.** Eine erneute Meldung desselben Werts ergibt einen neuen Beleg, eine neue Hülle um dieselbe Messung nicht. Damit bleibt K-E §5 erfüllt. Die Bewertung von Qualität und Herkunft bleibt beim Fachkern (K5, K8).

Ohne `snapshot` bekommt das Plugin keinen Kanal. Luma liest das bereits als „unklar, nicht erreichbar“. Die Bindung bleibt bestehen, wartende Aufträge der Lampe werden verworfen. `resource.cover` wird nur gelesen. Ein Sendeprofil für Rollos kommt mit Umbra.

## 3. Ziel auflösen und wechseln

**Zugang.** Das Ziel liest ein eigener kleiner Baustein im Host mit dem vorhandenen `prisma_admin_token`. Er kann nur `GET registry/active?resource=…&binding_revision=…`. Alles andere bleibt beim Verbraucherzugang. Ein Verbraucherzugang bekommt 403, und eine eigene Zuordnung verbietet K8. Fehlt der Token, bleiben die Kanäle mit sichtbarem Grund zu. Das weicht von K9 ab („ohne Prisma-Adminrechte“, siehe §8). **Nachtrag 27.12.2026:** Prisma 2.0 hat dafür den schmalen Schlüssel `target_read` (Option `prisma_target_read_token`). Ist er eingetragen, benutzt der Baustein ihn statt des Admin-Schlüssels.

**Abfrage.** Gefragt wird mit der `registry_revision` derselben Publikation. Eine Antwort 200 belegt, dass Ziel und Lampenwerte zum selben Registry-Stand gehören, auch nach einem Teilspeichern. Kaleido prüft Kennung und Revision in der Antwort. Das Ergebnis gilt je Installation, Epoche und `binding_revision` der Lampe und liegt nur im Arbeitsspeicher.

| Fall | Verhalten |
| --- | --- |
| Neue `binding_revision` oder Epoche | Kanal sofort schließen, wartende Aufträge verwerfen, neu auflösen |
| Gleiches Ziel | Gleiche `binding_ref`, offene Ereignisse und Sperren bleiben |
| Anderes Ziel | Neue Bindung nach K7 (5): Hoheit neu prüfen, nichts nachholen, eine alte Sperre bleibt |
| 409 | Geschlossen lassen, nächste Publikation abwarten, sonst nach 5 s erneut mit wachsendem Abstand |
| 400, 404 | Geschlossen bis zur nächsten Änderung der Lampe |
| 401, 403, 429, Netzfehler | Geschlossen, Wiederholung nach `Retry-After`, sonst 60 s (Netz 1–30 s) |

Abfragen laufen nacheinander, höchstens 60 je Minute. Prisma erlaubt 120 je Minute für alle Zugriffe von Kaleido zusammen. Vor jeder Übergabe an HA gelten weiter alle Prüfungen aus K-E §3: Hoheit je Lampe, globale Freigabe, Standard `keiner`, F1.

**Schutz des Ziels.** Es bleibt im Resolver, in der Hoheitsprüfung und im HA-Aufruf. Taucht es in einem Kanalfeld auf, bleibt der Kanal zu. Das Journal speichert statt `entity` und `resolved_targets` künftig Ressource, `binding_ref` und Registry-Revision. Das Ziel lässt sich damit in Prisma nachschlagen. Der Journalfilter „Entität“ wird zu „Ressource“, alte Zeilen werden ohne Ziel angezeigt.

## 4. Ereigniseingang

Ein Leser im Host nutzt den Verbraucherzugang und verteilt an alle Plugins. Er liest, sobald ein `delta` den Schlafablauf (`sleep.flow`, Taster) oder den Bewegungsvertrag ändert, zusätzlich alle 20 s. In der Probe löste jede angenommene Geste ein `delta` aus. Ereignisse gelten in Prisma 30 s.

1. **Start ohne Nachspielen.** Beim Start, bei neuer Epoche und beim Aktivieren eines Plugins holt Kaleido zuerst das Lesezeichen ohne `after`. Zugestellt wird nur, was danach kommt. Das Lesezeichen wird nicht gespeichert.
2. **Genau einmal.** Ein Stapel wird dauerhaft angenommen, erst dann rückt das Lesezeichen vor. Eindeutig ist ein Ereignis über Plugin, Quelle, Strom, Epoche und Kennung. Verbrauch und Fachzustand werden wie bisher gemeinsam gespeichert. Ein Absturz führt nie zu doppelter Wirkung.
3. **Reihenfolge.** `sequence` kommt aus Prisma, `order` vergibt Kaleido je Plugin über Ansicht und Prisma hinweg.
4. **Lücke (`resync_required`).** Neues Lesezeichen aus derselben Antwort übernehmen, Lücke im Journal vermerken, Plugin mit aktuellem Zustand auswerten. Nichts wird erraten oder nachgeholt.
5. **Verwerfen mit Grund** bei Ablauf, ungültigen Daten oder mehr als 64 offenen Ereignissen. Ein Plugin hält andere nicht auf.

## 5. SDK 0.3.0 und Replay

Für Lampen ändert sich das SDK nicht, Luma läuft dafür mit 0.2.0 weiter. Neu ist nur die Quelle eines Ereignisses im Manifest:

```json
"events": {
  "room_button": {"ttl_seconds": 30, "payload_schema": {}, "prisma": {"stream": "button"}},
  "hall_motion": {"ttl_seconds": 30, "payload_schema": {}, "prisma": {"stream": "motion", "contract": "presence.hallway"}}
}
```

(Schemata gekürzt.) Je Strom ist eine Ereignisart erlaubt. Nur im Schema genannte Felder erreichen das Plugin, etwa `source`, `button`, `gesture` oder `active`. Neue Felder aus Prisma 2.0 stören daher nicht. Eine Ansicht darf solche Arten nicht einreichen. 0.1.0 und 0.2.0 bleiben gültig, `prisma` in alten Manifesten wird abgelehnt.

Replay prüft Prisma-Ereignisse künftig wie Ansichtsereignisse gegen das Manifest. Aufzeichnungen enthalten nur logische Daten, alte Szenarien laufen unverändert. Beispiel, `plugin-sdk.md` und `journal.md` ziehen mit, `resource_binding` entfällt samt Tests.

## 6. Migration und Rückweg

Migration 018 ergänzt `view_event` um Quelle, Strom und Sitzung und erweitert die Eindeutigkeit. Taster und Bewegung teilen sich sonst Epoche und Nummern. Bestehende Zeilen werden zu Ansichtsereignissen. Einen Journalindex auf die Ressource gibt es bewusst nicht (§9). Sperren, Einstellungen und Plugin-Zustände bleiben.

**Rückweg:** Plugin pausieren oder globale Freigabe schließen. Beta 6 startet mit Migration 018 nicht. Eine Rückkehr braucht deshalb Bennis Datenbanksicherung von vor dem Update, die Voraussetzung der Installation ist.

## 7. Testliste

Die Antwortformen kommen aus dem echten Prisma-Code `v1.3.0` mit synthetischen Daten und laufen auch gegen den 2.0-Zweig.

| Bereich | Fälle |
| --- | --- |
| Lampe | an/aus, reine An/Aus-Lampe, Schalterkanal, nicht erreichbar und zurück, ohne Herkunft nach Neustart und nach Aktivierung, Zuordnung läuft noch, gleicher Wert erneut gemeldet |
| Ziel | Neuzuordnung vor, während und nach der Übergabe, A → B → A, gleiches Ziel mit neuer Revision, Teilspeichern plus Kaleido-Neustart, 400/401/403/404/409/429, falsche Kennung in der Antwort, Token fehlt, 64 Lampen im Limit |
| Ereignisse | zwei schnelle Drücke, Neustart mit altem Ereignis, Lücke, Epochenwechsel, Absturz vor und nach Annahme, gleiche Nummer in zwei Strömen, Überlauf, zwei Plugins, Ansicht fälscht Prisma-Art |
| Schutz | Suche nach dem Testziel in Plugin-Eingang, Logs, Journal, API, MCP und Ansicht. Hoheit, globale Freigabe, `keiner` und F1 unverändert |
| Bestand | Luma-Vertragstests mit SDK 0.2.0, Migration aus Beta 6, alte Replays |

## 8. Abweichungen für das Review

- **K9** verlangt Live-Zugriff ohne Adminrechte. Nötig ist ein Nachtrag für genau diese eine Leseabfrage. Besser wäre später eine schmale Leserolle in Prisma (Befund nach E+7, blockiert nicht).
- **K5 und G4** sehen das physische Ziel im Journal vor. Die Vorgabe aus #34 ist neuer und strenger, der Entwurf folgt ihr. Auch das braucht einen Nachtrag.

## 9. Stand nach dem Bau

**Ergänzungen aus dem Review**

1. *Taster ohne `sleep.flow`:* Kein Vertrag kündigt dann einen Druck an. Kaleido fragt die Taster alle 2 s ab, solange ein aktives Plugin sie braucht. Zielwert im Normalfall ist unter 1 s, ohne Sperre.
2. *Handbedienung:* Der Vertragstest `test_manual_change_survives_restart_and_activation` startet Prisma mit neuer Epoche neu und aktiviert voll. Die Ausnahme bleibt, weil der Fachkern sie speichert und `unknown` nie als „automatisch“ liest.
3. *Nachträge* zu K9, K5 und G4 stehen in der [Entscheidungsakte](entscheidungsakte.md).

**Abweichungen vom Entwurf**

- *Kein Journalindex in Migration 018.* Der Aufbau über ein großes Journal kann die Zeitgrenze von 5 s reißen. Dann startet die App nicht. Der bisherige Filter hatte auch keinen Index.
- *Leserate der Ereignisse:* 40 je Minute mit einer Reserve von 10. Zusammen mit 60 Zielabfragen bleibt es unter Prismas 120 je Minute. Eine feste Minutengrenze hätte den Leser länger angehalten, als Ereignisse gelten.
- *Verfall nach K7:* „Gleiches Ziel behält offene Ereignisse“ gilt für neue Revisionen. Bei neuer Epoche oder unterbrochener Verbindung verfallen offene Ereignisse wie bisher.
- *Status:* Der Systemstatus zeigt zusätzlich, ob Taster und Bewegung ankommen.

**Prüfung:** Der CI-Job `prisma-contract` läuft gegen festgelegte Commits von Prisma 1.3.0 und 2.0 (Paket 7).
