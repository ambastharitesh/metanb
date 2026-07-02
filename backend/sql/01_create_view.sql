-- Normalized, read-only view over metavideos.
-- Cleans inconsistent casing and collapses coding artifacts so facets/charts are clean.
-- Run against the clair-meta-db database.

CREATE OR REPLACE VIEW v_metavideos AS
SELECT
    video_id,
    date_added,
    video_path,
    client_name,
    project_name,
    fielding_name,
    fielding_category,
    country,
    CASE
        WHEN LOWER(TRIM(gender)) IN ('female', 'f', 'mujer') THEN 'Female'
        WHEN LOWER(TRIM(gender)) IN ('male', 'm', 'hombre') THEN 'Male'
        WHEN LOWER(TRIM(gender)) = 'other' THEN 'Other'
        WHEN gender IS NULL OR TRIM(gender) = '' OR LOWER(TRIM(gender)) = 'none'
            THEN 'Unknown'
        ELSE gender
    END AS gender,
    transcription,
    fielding_type,
    cell_type,
    retailer,
    category,
    trip_mission,
    CASE WHEN findability IN ('Uncode', 'Unmarked', '') OR findability IS NULL
         THEN 'Uncoded' ELSE findability END AS findability,
    CASE WHEN organization IN ('Uncode', 'Unmarked', '') OR organization IS NULL
         THEN 'Uncoded' ELSE organization END AS organization,
    CASE WHEN variety IN ('Uncode', 'Unmarked', '') OR variety IS NULL
         THEN 'Uncoded' ELSE variety END AS variety,
    planned_vs_actual,
    category_barriers
FROM metavideos;
