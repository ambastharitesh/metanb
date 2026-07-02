"""Schema knowledge for the v_metavideos view."""

# Low/medium-cardinality categorical columns → filter facets + chart group-bys.
CATEGORICAL_COLUMNS = [
    "client_name",
    "project_name",
    "fielding_name",
    "fielding_category",
    "country",
    "gender",
    "fielding_type",
    "cell_type",
    "retailer",
    "category",
    "trip_mission",
    "findability",
    "organization",
    "variety",
    "planned_vs_actual",
    "category_barriers",
]

DATE_COLUMN = "date_added"
TEXT_COLUMN = "transcription"
ID_COLUMN = "video_id"

# Columns selectable in the explore data grid (transcription excluded by default; large).
LIST_COLUMNS = [
    "video_id",
    "date_added",
    "client_name",
    "project_name",
    "country",
    "gender",
    "fielding_type",
    "retailer",
    "category",
    "trip_mission",
    "findability",
    "organization",
    "variety",
    "planned_vs_actual",
    "category_barriers",
    "video_path",
]

# Everything that may be referenced in ORDER BY / GROUP BY / filters.
ALLOWED_COLUMNS = set(CATEGORICAL_COLUMNS) | {DATE_COLUMN, ID_COLUMN, "video_path"}

TIME_BUCKETS = {
    "day": "%Y-%m-%d",
    "week": "%Y-%u",
    "month": "%Y-%m",
    "year": "%Y",
}
