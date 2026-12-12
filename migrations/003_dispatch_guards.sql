-- Absence of a receipt is not evidence that an action did not run.
CREATE TABLE dispatch_guard (
    plugin text NOT NULL REFERENCES plugin_storage(plugin),
    resource text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (plugin, resource)
);
