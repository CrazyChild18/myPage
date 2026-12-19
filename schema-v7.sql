-- Signed cookies and native tokens can be revoked per device. No bearer tokens are stored.
CREATE TABLE auth_sessions (
    id text PRIMARY KEY,
    user_id text NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    expires_at timestamptz NOT NULL
);
CREATE INDEX auth_sessions_expires ON auth_sessions(expires_at);

-- Only a retry with the same body can use an earlier successful save.
ALTER TABLE itinerary_saves ADD COLUMN request_digest text;
ALTER TABLE itinerary_saves ADD COLUMN result_ids text[];
ALTER TABLE itinerary_saves ADD COLUMN created_at timestamptz NOT NULL DEFAULT now();
CREATE INDEX itinerary_saves_created ON itinerary_saves(created_at);
