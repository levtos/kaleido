-- Existing rows keep their inline payload. Only new decisions can carry refs.
ALTER TABLE journal ADD COLUMN part_refs jsonb;
CREATE TABLE journal_part (
    fingerprint bytea PRIMARY KEY,
    entry bigint NOT NULL REFERENCES journal(id)
);
CREATE TRIGGER keep_parts BEFORE UPDATE OR DELETE OR TRUNCATE ON journal_part
FOR EACH STATEMENT EXECUTE FUNCTION keep_journal();
