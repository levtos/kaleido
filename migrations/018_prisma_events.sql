-- Buttons and motion share one Prisma epoch and may use the same number.
-- `session` is Kaleido's own epoch, which decides what is still open.
ALTER TABLE view_event ADD COLUMN source text NOT NULL DEFAULT 'view';
ALTER TABLE view_event ADD COLUMN stream text;
ALTER TABLE view_event ADD COLUMN session text;
UPDATE view_event SET stream = plugin, session = epoch;
ALTER TABLE view_event ALTER COLUMN source DROP DEFAULT;
ALTER TABLE view_event ALTER COLUMN stream SET NOT NULL;
ALTER TABLE view_event ALTER COLUMN session SET NOT NULL;
ALTER TABLE view_event DROP CONSTRAINT view_event_pkey;
ALTER TABLE view_event DROP CONSTRAINT view_event_plugin_epoch_sequence_key;
ALTER TABLE view_event ADD PRIMARY KEY (plugin, source, stream, epoch, event_id);
ALTER TABLE view_event ADD UNIQUE (plugin, source, stream, epoch, sequence);
