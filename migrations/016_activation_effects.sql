-- Receipt comparison only. Legacy markers carry no proof and never authorize a retry.
ALTER TABLE prisma_pending ADD COLUMN proof jsonb CHECK (jsonb_typeof(proof) = 'object');
