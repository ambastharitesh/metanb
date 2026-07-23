-- Curated, read-only views over the 2025 attribute extraction (option 1).
-- These are what the LLM-generated SQL is allowed to read (never the raw app_* tables),
-- keeping the analytics user's surface limited to vetted, PII-free columns.
--
-- They also apply a LIGHT, NON-DESTRUCTIVE normalization to the controlled-vocabulary
-- fields so counts aren't split across serialization variants of the same value:
--   * cut at the first '<'  -> drops leaked tool/XML tags  (e.g. "loyal</loyalty>..."  -> "loyal")
--   * strip [ ] and "       -> undoes JSON-list wrapping    (e.g. '["purchased"]'      -> "purchased")
--   * lower + trim, spaces/hyphens -> '_'                   (e.g. "partially purchased" -> "partially_purchased")
--   * empty -> NULL
-- Free-text fields (brands, products, retailers, prices, flavors, store_zone, ...) are
-- left VERBATIM so display names like "Lay's" or "Coca-Cola" are preserved. Semantic
-- off-vocabulary values are intentionally NOT remapped (that would be guesswork); the raw
-- app_* tables remain the source of truth.
--
-- Run against clair-meta-db.

CREATE OR REPLACE VIEW v_video_extractions AS
SELECT
    video_id,
    NULLIF(REPLACE(REPLACE(LOWER(TRIM(REPLACE(REPLACE(REPLACE(SUBSTRING_INDEX(purchase_outcome, '<', 1), '[', ''), ']', ''), '"', ''))), ' ', '_'), '-', '_'), '') AS purchase_outcome,
    NULLIF(REPLACE(REPLACE(LOWER(TRIM(REPLACE(REPLACE(REPLACE(SUBSTRING_INDEX(purchase_type, '<', 1), '[', ''), ']', ''), '"', ''))), ' ', '_'), '-', '_'), '') AS purchase_type,
    NULLIF(REPLACE(REPLACE(LOWER(TRIM(REPLACE(REPLACE(REPLACE(SUBSTRING_INDEX(brand_loyalty, '<', 1), '[', ''), ']', ''), '"', ''))), ' ', '_'), '-', '_'), '') AS brand_loyalty,
    NULLIF(REPLACE(REPLACE(LOWER(TRIM(REPLACE(REPLACE(REPLACE(SUBSTRING_INDEX(label_choice, '<', 1), '[', ''), ']', ''), '"', ''))), ' ', '_'), '-', '_'), '') AS label_choice,
    NULLIF(REPLACE(REPLACE(LOWER(TRIM(REPLACE(REPLACE(REPLACE(SUBSTRING_INDEX(overall_sentiment, '<', 1), '[', ''), ']', ''), '"', ''))), ' ', '_'), '-', '_'), '') AS overall_sentiment,
    NULLIF(REPLACE(REPLACE(LOWER(TRIM(REPLACE(REPLACE(REPLACE(SUBSTRING_INDEX(price_sensitivity, '<', 1), '[', ''), ']', ''), '"', ''))), ' ', '_'), '-', '_'), '') AS price_sensitivity,
    NULLIF(REPLACE(REPLACE(LOWER(TRIM(REPLACE(REPLACE(REPLACE(SUBSTRING_INDEX(health_consciousness, '<', 1), '[', ''), ']', ''), '"', ''))), ' ', '_'), '-', '_'), '') AS health_consciousness,
    NULLIF(REPLACE(REPLACE(LOWER(TRIM(REPLACE(REPLACE(REPLACE(SUBSTRING_INDEX(shopping_mission, '<', 1), '[', ''), ']', ''), '"', ''))), ' ', '_'), '-', '_'), '') AS shopping_mission,
    store_zone,
    NULLIF(REPLACE(REPLACE(LOWER(TRIM(REPLACE(REPLACE(REPLACE(SUBSTRING_INDEX(new_product_interest, '<', 1), '[', ''), ']', ''), '"', ''))), ' ', '_'), '-', '_'), '') AS new_product_interest
FROM app_video_extractions
WHERE status = 'ok';

CREATE OR REPLACE VIEW v_video_entities AS
SELECT
    video_id,
    attr_type,
    CASE
        WHEN attr_type IN ('purchase_driver', 'purchase_barrier', 'decision_criterion', 'emotion')
        THEN NULLIF(REPLACE(REPLACE(LOWER(TRIM(REPLACE(REPLACE(REPLACE(SUBSTRING_INDEX(value, '<', 1), '[', ''), ']', ''), '"', ''))), ' ', '_'), '-', '_'), '')
        ELSE value
    END AS value,
    role
FROM app_video_entities;
