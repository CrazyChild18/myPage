-- Keep unmatched illustrations without presenting them as travel documents.
-- Reclassification is explicit. A screenshot may be an important reservation.
ALTER TABLE attachments DROP CONSTRAINT attachments_purpose_check,
  ADD CONSTRAINT attachments_purpose_check CHECK (
    purpose = 'attachment'
    OR (kind = 'image' AND purpose = 'photo' AND owner_type = 'itinerary_item')
    OR (kind = 'image' AND purpose = 'reference' AND owner_type IN ('trip', 'itinerary_item'))
  );
