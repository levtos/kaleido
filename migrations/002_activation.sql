CREATE TABLE plugin_activation (
    plugin text PRIMARY KEY REFERENCES plugin_storage(plugin),
    active boolean NOT NULL
);
