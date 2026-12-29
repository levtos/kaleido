CREATE TABLE sequence_index (
    key text PRIMARY KEY, revision bigint NOT NULL DEFAULT (extract(epoch from clock_timestamp()) * 1000000)::bigint,
    name text NOT NULL, interval_ms integer NOT NULL CHECK (interval_ms > 0),
    fade_ms integer NOT NULL CHECK (fade_ms BETWEEN 0 AND interval_ms),
    total integer NOT NULL CHECK (total > 0)
);
CREATE TABLE sequence_frames (
    key text NOT NULL, position integer NOT NULL CHECK (position >= 0),
    pixels bytea NOT NULL CHECK (octet_length(pixels) = 1728),
    PRIMARY KEY (key, position)
);
