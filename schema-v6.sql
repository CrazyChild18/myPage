-- The legacy tables remain untouched. Backfill in events.import_legacy shares
-- this transaction. Only the event API is writable after the cutover.
UPDATE map_providers SET is_enabled = (id IN ('tencent','google'));
UPDATE trips SET map_provider = CASE WHEN trip_region='domestic' THEN 'tencent' ELSE 'google' END
WHERE map_provider NOT IN ('tencent','google');
ALTER TABLE attachments DROP CONSTRAINT attachments_owner_type_check;
ALTER TABLE attachments ADD CONSTRAINT attachments_owner_type_check CHECK
 (owner_type IN ('trip','node','stay','lodging','checklist_item','expense','itinerary_item'));
ALTER TABLE users ADD COLUMN auth_version int NOT NULL DEFAULT 1;

CREATE TABLE itinerary_items (
 id text PRIMARY KEY, trip_id text NOT NULL REFERENCES trips(id) ON DELETE CASCADE,
 type text NOT NULL CHECK(type IN ('activity','transport','lodging')),
 title text NOT NULL, description text NOT NULL DEFAULT '', status text NOT NULL,
 starts_at timestamptz, ends_at timestamptz, timezone text NOT NULL, end_timezone text NOT NULL,
 journey_id text, parent_item_id text,
 cover_attachment_id text REFERENCES attachments(id) ON DELETE SET NULL,
 metadata jsonb NOT NULL DEFAULT '{}', deleted_at timestamptz,
 updated_at timestamptz NOT NULL DEFAULT now(), revision bigint NOT NULL,
 UNIQUE(trip_id,id),
 FOREIGN KEY(trip_id,parent_item_id) REFERENCES itinerary_items(trip_id,id) DEFERRABLE INITIALLY DEFERRED
);
CREATE TABLE placements (
 item_id text PRIMARY KEY, trip_id text NOT NULL,
 day_index int, span_end_day_index int, sort_order int NOT NULL,
 updated_at timestamptz NOT NULL DEFAULT now(), revision bigint NOT NULL,
 FOREIGN KEY(trip_id,item_id) REFERENCES itinerary_items(trip_id,id) ON DELETE CASCADE
);
CREATE TABLE event_stops (
 item_id text NOT NULL REFERENCES itinerary_items(id) ON DELETE CASCADE, seq int NOT NULL,
 role text NOT NULL CHECK(role IN ('origin','destination','stop','meeting_point')),
 name text NOT NULL, address text NOT NULL, city text NOT NULL,
 lat double precision CHECK(lat BETWEEN -90 AND 90), lng double precision CHECK(lng BETWEEN -180 AND 180),
 provider text, provider_place_id text, code text, terminal text, platform text,
 updated_at timestamptz NOT NULL DEFAULT now(), revision bigint NOT NULL, PRIMARY KEY(item_id,seq)
);
CREATE TABLE activity_details (
 item_id text PRIMARY KEY REFERENCES itinerary_items(id) ON DELETE CASCADE,
 activity_subtype text, booking_no text,
 updated_at timestamptz NOT NULL DEFAULT now(), revision bigint NOT NULL
);
CREATE TABLE transport_details (
 item_id text PRIMARY KEY REFERENCES itinerary_items(id) ON DELETE CASCADE,
 mode text, carrier text, service_number text, seat text, booking_no text,
 updated_at timestamptz NOT NULL DEFAULT now(), revision bigint NOT NULL
);
CREATE TABLE lodging_details (
 item_id text PRIMARY KEY REFERENCES itinerary_items(id) ON DELETE CASCADE,
 room_type text, guests int CHECK(guests > 0), booking_site text, booking_no text,
 updated_at timestamptz NOT NULL DEFAULT now(), revision bigint NOT NULL
);
DO $$ DECLARE tab text;
BEGIN
 FOREACH tab IN ARRAY ARRAY['itinerary_items','placements','event_stops','activity_details','transport_details','lodging_details']
 LOOP
 EXECUTE format('CREATE TRIGGER bump BEFORE INSERT OR UPDATE ON %I FOR EACH ROW EXECUTE FUNCTION bump_revision()',tab);
 END LOOP;
END $$;
CREATE TABLE event_routes (
 item_id text NOT NULL REFERENCES itinerary_items(id) ON DELETE CASCADE,
 from_stop int NOT NULL, to_stop int NOT NULL, mode text NOT NULL, provider text NOT NULL,
 geometry jsonb NOT NULL, distance_m int, duration_s int, approximate boolean NOT NULL,
 expires_at timestamptz NOT NULL, PRIMARY KEY(item_id,from_stop,to_stop)
);
CREATE TABLE assistant_threads (
 id text PRIMARY KEY, user_id text NOT NULL REFERENCES users(id), trip_id text REFERENCES trips(id),
 title text NOT NULL, dsh_session_id text, updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX assistant_threads_owner ON assistant_threads(user_id,trip_id,updated_at);
CREATE TABLE assistant_messages (
 id text PRIMARY KEY, thread_id text NOT NULL REFERENCES assistant_threads(id) ON DELETE CASCADE,
 role text NOT NULL, content text NOT NULL, proposal jsonb, state text, base_revision bigint,
 created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX assistant_history ON assistant_messages(thread_id,created_at);
CREATE TABLE assistant_audit (
 message_id text PRIMARY KEY REFERENCES assistant_messages(id), user_id text NOT NULL REFERENCES users(id),
 trip_id text NOT NULL REFERENCES trips(id), after_revision bigint NOT NULL, undo_data jsonb NOT NULL,
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(), undone_at timestamptz
);
CREATE TABLE itinerary_saves (
 trip_id text REFERENCES trips(id), user_id text REFERENCES users(id), op_id text,
 revision bigint NOT NULL, PRIMARY KEY(trip_id,user_id,op_id)
);
