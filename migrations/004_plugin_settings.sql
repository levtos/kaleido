-- The schema version belongs to the plugin, the write revision to the operator.
CREATE TABLE plugin_settings (
    plugin text PRIMARY KEY REFERENCES plugin_storage(plugin),
    revision bigint NOT NULL CHECK (revision > 0),
    schema_version integer NOT NULL CHECK (schema_version > 0),
    configuration jsonb NOT NULL CHECK (jsonb_typeof(configuration) = 'object')
);
