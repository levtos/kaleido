-- Append-only history is read newest-first. Correlation is independent of page boundaries.
CREATE INDEX journal_correlation ON journal ((payload ->> 'correlation_id'), id DESC)
    WHERE payload ->> 'correlation_id' IS NOT NULL;
CREATE INDEX journal_plugin ON journal (plugin, id DESC);
CREATE INDEX journal_time ON journal (at DESC);
