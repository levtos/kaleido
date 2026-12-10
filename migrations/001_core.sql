CREATE TABLE journal (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    at timestamptz NOT NULL DEFAULT clock_timestamp(),
    kind text NOT NULL CHECK (kind IN ('decision', 'execution', 'feedback', 'worker')),
    plugin text NOT NULL,
    payload jsonb NOT NULL
);
CREATE FUNCTION keep_journal() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'Journal is append-only';
END;
$$;
CREATE TRIGGER keep_journal_rows BEFORE UPDATE OR DELETE ON journal
FOR EACH STATEMENT EXECUTE FUNCTION keep_journal();
CREATE TRIGGER keep_journal_table BEFORE TRUNCATE ON journal
FOR EACH STATEMENT EXECUTE FUNCTION keep_journal();

CREATE TABLE claimed_action (
    plugin text NOT NULL,
    action_id text NOT NULL,
    PRIMARY KEY (plugin, action_id)
);
CREATE TABLE plugin_storage (
    plugin text PRIMARY KEY,
    revision integer NOT NULL
);
