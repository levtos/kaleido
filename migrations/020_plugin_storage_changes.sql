-- plugin_storage remains the baseline and the owner of the settings FK.
CREATE TABLE plugin_storage_change (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    plugin text NOT NULL REFERENCES plugin_storage(plugin),
    at timestamptz NOT NULL DEFAULT clock_timestamp(),
    previous_revision integer NOT NULL CHECK (previous_revision > 0),
    revision integer NOT NULL CHECK (revision > 0),
    backup_schema text UNIQUE NOT NULL,
    restored_from bigint REFERENCES plugin_storage_change(id),
    settings jsonb
);
CREATE INDEX storage_change_plugin ON plugin_storage_change (plugin, id DESC);
CREATE TRIGGER keep_storage_changes BEFORE UPDATE OR DELETE OR TRUNCATE ON plugin_storage_change
FOR EACH STATEMENT EXECUTE FUNCTION keep_journal();
