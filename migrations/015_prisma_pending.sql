-- One in-flight identity per host database. Never persist an activation payload.
CREATE TABLE prisma_pending (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    installation text NOT NULL,
    request_id text NOT NULL,
    draft text NOT NULL,
    ref text NOT NULL
);
