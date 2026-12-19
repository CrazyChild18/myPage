-- Only URLs actually returned by a successful lookup may appear as references.
ALTER TABLE assistant_messages ADD COLUMN sources jsonb NOT NULL DEFAULT '[]'::jsonb;
CREATE INDEX placements_trip_days ON placements (trip_id,day_index,sort_order);
CREATE INDEX event_routes_expiry ON event_routes (expires_at);
CREATE INDEX assistant_user_activity ON assistant_messages (thread_id,created_at) WHERE role='user';
