# Speicherstand wechseln und wiederherstellen

**Sichere vor der Installation die gesamte Kaleido-Datenbank. Eine ältere
Kaleido-Version startet nach der Migration nicht mehr.** Ein Home-Assistant-
Backup enthält die externe Datenbank nicht. Bewahre auch die zugehörigen
Plugin-Versionen und den Konfigurationsexport auf.

## Was Kaleido automatisch sichert

Ab Migration 020 archiviert Kaleido vor einem Anstieg von
`storage_revision` und auch vor zusätzlichen Plugin-Migrationen das
vollständige bisherige Plugin-Schema unter einem eigenen Namen. Das umfasst
`plugin_state`, alle Fachtabellen und die Migrationshistorie. Die Tabelle
`plugin_storage_change` hält den Wechsel, die vorige und neue Revision und
einen Stand der gespeicherten Plugin-Einstellungen fest. Es gibt keine
automatische Löschung. Plane Platz für die Kopie ein.

Die Migrationsdateien des Plugins bleiben unverändert und werden in
sortierter Reihenfolge ergänzt. Kaleido prüft die bisherigen Prüfsummen,
erstellt das bisherige Schema aus diesen Dateien neu, übernimmt die Zeilen
und spielt die neuen Migrationen ein. Nutze für die Fachtabellen die
[Tabellenform des SDK](plugin-sdk.md) und rein strukturelle Migrationen.
Bereits beim Anlegen belegte Schlüssel können beim Kopieren kollidieren.
Ein Fehler rollt den gesamten Wechsel zurück. Eine unveränderte Version
erzeugt keine weitere Sicherung. Ein automatisches Zurückschalten auf eine
inkompatible Plugin-Version bleibt gesperrt.

## Bewusster Rückweg für ein Plugin

1. Stoppe Kaleido. Sichere auch den aktuellen Stand. Lass die Sendefreigabe
   aus. Halte das ursprüngliche, vertrauenswürdige Plugin-Paket mit exakt
   seinen damaligen Migrationen bereit.
2. Wähle die Sicherung in der Kaleido-Datenbank aus. Maßgeblich sind
   Plugin-ID, Zeitpunkt und `previous_revision`. Lies keine Einstellungswerte
   ins Protokoll.

   ```sql
   SELECT id, plugin, at, previous_revision, revision, restored_from
   FROM plugin_storage_change ORDER BY id DESC;
   ```

3. Verwende die Umgebung von Kaleido beta.10 oder neuer. Setze die
   PostgreSQL-Verbindung für die eigene Kaleido-Rolle über die geschützte
   Umgebung (`PGDATABASE`, `PGHOST`, `PGPORT`, `PGUSER`, passende TLS-Einstellungen
   und Passwortdatei). Übergib keine Zugangsdaten als Argumente.
   Ein Beispiel für eine erfundene Sicherungsnummer ist

   ```sh
   python -m kaleido.host.restore --plugin data_probe --directory examples/plugin-data-probe --backup 1
   ```

4. Kaleido prüft die Plugin-ID, den alten Speicherstand und alle Prüfsummen.
   Es archiviert auch den abgelösten Stand und stellt aus der ausgewählten
   Sicherung eine neue Arbeitskopie her. Bei einem Fehler bleibt das Schema
   unverändert. Beide Sicherungen bleiben erhalten.
5. Wähle vor dem Neustart die passende Plugin-Version. Prüfe die Kompatibilität
   der aktuellen Einstellungen. Bei Bedarf verwende den passenden
   Konfigurationsexport. Journal, Einstellungen, Hoheit und Versandsperren
   werden durch den Rückweg nicht zurückgedreht. Prüfe den Zustand vor der
   erneuten Sendefreigabe.

Für einen **älteren Kaleido-Host** brauchst du hingegen die vollständige
externe Sicherung von vor der Installation. Stelle sie in einer separaten
Datenbank wieder her und verwende die passenden Versionen und Einstellungen.
Die interne Plugin-Sicherung setzt keine Host-Migration zurück.

## Bildfolgen ab SDK 0.7.0

Die beiden Tabellen im Plugin-Schema gehören zur externen Datenbanksicherung und zur archivierten Fassung bei einem Speicherwechsel. Plane Platz für die zusätzliche Kopie ein. Die Raster werden weder durch das Einstellungsarchiv noch durch das Journal wiederhergestellt.
