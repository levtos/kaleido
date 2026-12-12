-- A committed attempt is evidence of intent, never proof of a send.
ALTER TABLE journal DROP CONSTRAINT journal_kind_check;
ALTER TABLE journal ADD CONSTRAINT journal_kind_check
    CHECK (kind IN ('decision','attempt','execution','feedback','worker'));

-- Earlier versions could lose in-memory uncertainty even before journaling.
-- Require a deliberate reconciliation for every pre-existing plugin.
INSERT INTO dispatch_guard(plugin, resource)
SELECT plugin, '__upgrade__' FROM plugin_storage ON CONFLICT DO NOTHING;
