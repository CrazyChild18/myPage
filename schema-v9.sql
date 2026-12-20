-- Give existing item illustrations a distinct role without moving or copying files.
ALTER TABLE attachments ADD COLUMN purpose text NOT NULL DEFAULT 'attachment',
  ADD CONSTRAINT attachments_purpose_check CHECK (
    purpose = 'attachment' OR (purpose = 'photo' AND owner_type = 'itinerary_item' AND kind = 'image')
  );

UPDATE attachments a SET purpose = 'photo'
WHERE a.owner_type = 'itinerary_item' AND a.kind = 'image' AND a.deleted_at IS NULL
  AND NOT EXISTS (SELECT 1 FROM expenses e WHERE e.attachment_id = a.id AND e.deleted_at IS NULL);
