-- Recommended indexes on the base metavideos table to keep facets/filters/aggregates fast.
-- Run as an admin user. Adjust/skip any that already exist.

ALTER TABLE metavideos ADD INDEX idx_date_added (date_added);
ALTER TABLE metavideos ADD INDEX idx_client_name (client_name);
ALTER TABLE metavideos ADD INDEX idx_category (category);
ALTER TABLE metavideos ADD INDEX idx_retailer (retailer);
ALTER TABLE metavideos ADD INDEX idx_country (country);
ALTER TABLE metavideos ADD INDEX idx_fielding_type (fielding_type);

-- Full-text index powers the transcription keyword filter (phase 1).
ALTER TABLE metavideos ADD FULLTEXT INDEX ft_transcription (transcription);

-- Covering index for the 2025 attribute rollups the chat engine runs against
-- app_video_entities (join on video_id, filter attr_type, group/count value).
-- Keeps "top brands, one per person"-style queries sub-second over ~2M rows.
ALTER TABLE app_video_entities
    ADD INDEX ix_entity_vid_type_val (video_id, attr_type, value(64));
