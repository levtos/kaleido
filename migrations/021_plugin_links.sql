-- Per-plugin operator choices survive upgrades independently of plugin settings.
CREATE TABLE plugin_links (
    plugin text PRIMARY KEY REFERENCES plugin_storage(plugin),
    revision bigint NOT NULL CHECK (revision > 0),
    choices jsonb NOT NULL CHECK (jsonb_typeof(choices) = 'object')
);
