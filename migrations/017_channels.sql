-- Existing guards have no proof and remain manual.
ALTER TABLE dispatch_guard ADD COLUMN evidence jsonb;
CREATE TABLE view_event (
    plugin text NOT NULL,
    epoch text NOT NULL,
    event_id text NOT NULL,
    sequence bigint NOT NULL,
    body jsonb NOT NULL,
    status text NOT NULL DEFAULT 'pending',
    correlation text,
    PRIMARY KEY (plugin, epoch, event_id),
    UNIQUE (plugin, epoch, sequence)
);
CREATE INDEX view_event_pending ON view_event(plugin) WHERE status = 'pending';
CREATE TABLE desired_request (
    plugin text NOT NULL,
    resource text NOT NULL,
    request_id text NOT NULL,
    correlation text NOT NULL,
    PRIMARY KEY(plugin, resource, request_id)
);
