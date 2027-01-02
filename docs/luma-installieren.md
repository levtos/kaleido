# Luma in Kaleido installieren

Luma ist ein Kaleido-Plugin. Du installierst und aktualisierst es auf der Seite **Plugins** in Kaleido. Alle Namen und Kennungen in diesem Beispiel sind erfunden.

Vor dem ersten echten Schalten liest du [Umstieg und Rückweg](https://github.com/levtos/luma/blob/main/docs/umstieg.md). Solange die alte Lichtsteuerung läuft, darf Luma keine Lampe übernehmen.

## Was du brauchst

| Voraussetzung | Wozu |
|---|---|
| Kaleido ab `0.2.0-beta.1` für Luma `0.2.0-beta.1` | Zuerst Kaleido aktualisieren, anschließend Luma. Die neue Oberfläche und die MCP-Handbedienung brauchen den neuen Host. |
| Kaleido ab `0.1.0-beta.21` (SDK 0.8.0) für Luma `0.1.0-beta.13` | Ab Kaleido `0.1.0-beta.22` kannst du selbst nach Updates suchen |
| Prisma ab `2.0.0` | Lampenverträge, Raumdunkelheit und die übrigen Werte, die Luma liest |
| `prisma_target_read_token` oder `prisma_admin_token` | Kaleido fragt damit ausschließlich ab, welche Entität zu einer Lampe gehört |
| Eine Sicherung der Kaleido-Datenbank | Rückweg auf den Stand vor dem Update |

Nimm `prisma_target_read_token` („Geräte-Auskunft“ unter den Zugängen). Dieser Schlüssel darf nur die eine Abfrage. Ist er eingetragen, benutzt Kaleido ihn statt des Admin-Schlüssels. Die Namensanzeige und Vertragspflege in Kaleido brauchen weiterhin `prisma_admin_token`.

## Welche Lampen gehen

- Zigbee-Einzellampen über Zigbee2MQTT, Shelly und ESPHome, als `light` oder `switch`.
- Keine Gruppen, weder aus Home Assistant noch aus Zigbee2MQTT.
- Keine Umleitungen wie „Schalter als Licht“ oder Template-Lampen. Trage den darunterliegenden Kanal ein.

## 1. Luma installieren

1. Lade `luma.kaleido` aus den [Luma-Veröffentlichungen](https://github.com/levtos/luma/releases) herunter.
2. Lege die Datei im Netzwerkordner **share → Kaleido** ab.
3. Öffne in Kaleido **Plugins**. Klicke bei der gefundenen Datei auf **Aktivieren**.

Für ein Update öffnest du dieselbe Seite. Klicke bei Bedarf auf **Nach Updates suchen** oder lege die neuere Datei in den Ordner. Das Update startet, wenn du **Aktualisieren** anklickst.

## 2. Hoheit je Lampe eintragen

Jede Lampe, die Luma schalten soll, braucht einen Eintrag unter `authority`:

```yaml
authority:
  - entity: light.beispiel_stehlampe
    owner: kaleido:luma
    only_on: false
    registry_id: 0123456789abcdef0123456789abcdef
  - entity: light.beispiel_deckenlampe
    owner: kaleido:luma
    only_on: false
    registry_id: fedcba9876543210fedcba9876543210
```

- `entity` ist dieselbe Entität, an die Prisma die Lampe gebunden hat.
- `registry_id` ist für jede Lampe Pflicht. Sie bleibt gleich, wenn du die Entität umbenennst, und schützt davor, dass nach einem Tausch eine andere Lampe geschaltet wird. Du findest sie in der Datei `/config/.storage/core.entity_registry`: Suche dort die Entität und kopiere den Wert `id` aus demselben Block. Die Datei nur lesen, nicht speichern.
- `owner` ist `keiner` oder `legacy`, solange eine Lampe nicht von Luma geschaltet werden soll. Ohne Eintrag gilt `keiner`.

## 3. Starten und einrichten

1. Kaleido neu starten.
2. Im Systemstatus prüfen: Prisma verbunden, Lampenziele bereit, Ereignisse kommen an.
3. Unter „Module“ Luma aktivieren. Solange „Einrichtung abgeschlossen“ aus ist, wünscht Luma nichts.
4. In den Einstellungen von Luma die Lampen und Taster zuordnen, dann „Einrichtung abgeschlossen“ einschalten.
5. Die globale Sendefreigabe bleibt aus, bis du die Entscheidungen im Journal geprüft hast. Erst sie lässt Luma schalten.

## Wieder abschalten

Die globale Sendefreigabe aus stoppt jedes Senden sofort. Für den vollständigen Rückweg siehe [Umstieg und Rückweg](https://github.com/levtos/luma/blob/main/docs/umstieg.md).

## Wenn etwas nicht geht

| Anzeige | Nächster Schritt |
|---|---|
| Plugin-Datei erscheint mit einer Warnung | Lies den Grund neben dem Dateinamen. Prüfe, ob die Datei fertig kopiert ist und zur Kaleido-Version passt |
| Die Online-Suche ist gerade gesperrt | Beachte die angezeigte Wartezeit. Du kannst weiterhin eine Plugin-Datei in den Ordner legen |
| Lampenziele: Schlüssel fehlt oder abgelehnt | `prisma_target_read_token` oder `prisma_admin_token` prüfen |
| „Identität oder Verfügbarkeit des Einzelkanals ist ungeklärt“ | `registry_id` prüfen, Lampe mit Strom versorgen |
| „Gruppen sind keine direkten Einzelkanäle“ | die Einzellampen eintragen |
| Entscheidung im Journal, aber nichts passiert | Hoheit der Lampe und globale Sendefreigabe prüfen |
