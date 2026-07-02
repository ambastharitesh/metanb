#!/usr/bin/env python3
"""
setup_db.py — one-shot database setup for Meta Insights.

Run this ON THE EC2 SERVER (which can reach RDS) with an ADMIN MySQL account.

What it does (by default):
  - Creates/updates the two restricted MySQL users:
        app_rw        -> full CRUD on the app_* tables only
        analytics_ro  -> SELECT on v_metavideos only (this is the user the LLM SQL runs as)
  - Generates strong random passwords for them and prints the .env lines to copy.

Optional flags:
  --create-view     (re)create the normalized v_metavideos view
  --create-indexes  add recommended indexes (slow on a large table; run in a window)
  --app-password / --ro-password  use specific passwords instead of generated ones

Admin credentials are read from env vars, or you will be prompted:
  ADMIN_DB_USER, ADMIN_DB_PASSWORD
  DB_HOST (default: the RDS endpoint), DB_NAME (default: clair-meta-db)

Requires: pip install pymysql
Usage examples:
  ADMIN_DB_USER=admin ADMIN_DB_PASSWORD='***' python3 setup_db.py
  ADMIN_DB_USER=admin ADMIN_DB_PASSWORD='***' python3 setup_db.py --create-view --create-indexes
"""
import argparse
import getpass
import os
import secrets
import sys

try:
    import pymysql
except ImportError:
    sys.exit("pymysql is not installed. Run:  pip install pymysql")

DEFAULT_HOST = "nail-biter-prod-latest.cugz9mthufgn.us-west-2.rds.amazonaws.com"
DEFAULT_DB = "clair-meta-db"

APP_TABLES = [
    "app_users",
    "app_projects",
    "app_project_members",
    "app_chats",
    "app_messages",
]

VIEW_SQL = """
CREATE OR REPLACE VIEW v_metavideos AS
SELECT
    video_id, date_added, video_path, client_name, project_name,
    fielding_name, fielding_category, country,
    CASE
        WHEN LOWER(TRIM(gender)) IN ('female','f','mujer') THEN 'Female'
        WHEN LOWER(TRIM(gender)) IN ('male','m','hombre') THEN 'Male'
        WHEN LOWER(TRIM(gender)) = 'other' THEN 'Other'
        WHEN gender IS NULL OR TRIM(gender) = '' OR LOWER(TRIM(gender)) = 'none' THEN 'Unknown'
        ELSE gender
    END AS gender,
    transcription, fielding_type, cell_type, retailer, category, trip_mission,
    CASE WHEN findability IN ('Uncode','Unmarked','') OR findability IS NULL
         THEN 'Uncoded' ELSE findability END AS findability,
    CASE WHEN organization IN ('Uncode','Unmarked','') OR organization IS NULL
         THEN 'Uncoded' ELSE organization END AS organization,
    CASE WHEN variety IN ('Uncode','Unmarked','') OR variety IS NULL
         THEN 'Uncoded' ELSE variety END AS variety,
    planned_vs_actual, category_barriers
FROM metavideos
"""

INDEX_STATEMENTS = [
    "ALTER TABLE metavideos ADD INDEX idx_date_added (date_added)",
    "ALTER TABLE metavideos ADD INDEX idx_client_name (client_name)",
    "ALTER TABLE metavideos ADD INDEX idx_category (category)",
    "ALTER TABLE metavideos ADD INDEX idx_retailer (retailer)",
    "ALTER TABLE metavideos ADD INDEX idx_country (country)",
    "ALTER TABLE metavideos ADD INDEX idx_fielding_type (fielding_type)",
    "ALTER TABLE metavideos ADD FULLTEXT INDEX ft_transcription (transcription)",
]


def gen_password() -> str:
    # URL/MySQL-safe (no quotes or @ that complicate connection strings).
    return secrets.token_urlsafe(24)


def run(cur, sql: str, label: str):
    try:
        cur.execute(sql)
        print(f"  [ok]   {label}")
        return True
    except Exception as e:  # noqa: BLE001
        print(f"  [FAIL] {label}\n         {e}")
        return False


def main():
    ap = argparse.ArgumentParser(description="Set up Meta Insights DB users/view/indexes.")
    ap.add_argument("--create-view", action="store_true", help="(re)create v_metavideos")
    ap.add_argument("--create-indexes", action="store_true", help="add recommended indexes")
    ap.add_argument("--app-password", default=os.getenv("APP_DB_PASSWORD"))
    ap.add_argument("--ro-password", default=os.getenv("ANALYTICS_DB_PASSWORD"))
    args = ap.parse_args()

    host = os.getenv("DB_HOST", DEFAULT_HOST)
    db = os.getenv("DB_NAME", DEFAULT_DB)
    admin_user = os.getenv("ADMIN_DB_USER") or input("Admin MySQL user: ").strip()
    admin_pw = os.getenv("ADMIN_DB_PASSWORD") or getpass.getpass("Admin MySQL password: ")

    app_pw = args.app_password or gen_password()
    ro_pw = args.ro_password or gen_password()

    print(f"\nConnecting to {host}/{db} as '{admin_user}'...")
    conn = pymysql.connect(
        host=host, port=3306, user=admin_user, password=admin_pw,
        database=db, connect_timeout=15,
    )
    cur = conn.cursor()
    print("Connected.\n")

    if args.create_view:
        print("Creating view v_metavideos:")
        run(cur, VIEW_SQL, "CREATE OR REPLACE VIEW v_metavideos")
        print()

    print("Creating users + grants:")
    # app_rw
    run(cur, f"CREATE USER IF NOT EXISTS 'app_rw'@'%' IDENTIFIED BY '{app_pw}'", "CREATE USER app_rw")
    run(cur, f"ALTER USER 'app_rw'@'%' IDENTIFIED BY '{app_pw}'", "set app_rw password")
    for t in APP_TABLES:
        run(
            cur,
            f"GRANT SELECT, INSERT, UPDATE, DELETE, CREATE, INDEX, ALTER, REFERENCES "
            f"ON `{db}`.`{t}` TO 'app_rw'@'%'",
            f"GRANT on {t} -> app_rw",
        )
    # analytics_ro
    run(cur, f"CREATE USER IF NOT EXISTS 'analytics_ro'@'%' IDENTIFIED BY '{ro_pw}'", "CREATE USER analytics_ro")
    run(cur, f"ALTER USER 'analytics_ro'@'%' IDENTIFIED BY '{ro_pw}'", "set analytics_ro password")
    run(cur, f"GRANT SELECT ON `{db}`.`v_metavideos` TO 'analytics_ro'@'%'", "GRANT SELECT on v_metavideos -> analytics_ro")
    run(cur, "FLUSH PRIVILEGES", "FLUSH PRIVILEGES")
    print()

    if args.create_indexes:
        print("Adding indexes (this can take a while on metavideos):")
        for stmt in INDEX_STATEMENTS:
            run(cur, stmt, stmt.split("ADD ")[-1])
        print()

    conn.commit()
    conn.close()

    print("=" * 64)
    print("DONE. Put these lines into backend/.env (replacing the dev-mode values):")
    print("=" * 64)
    print(f"APP_DB_USER=app_rw")
    print(f"APP_DB_PASSWORD={app_pw}")
    print(f"ANALYTICS_DB_USER=analytics_ro")
    print(f"ANALYTICS_DB_PASSWORD={ro_pw}")
    print("=" * 64)


if __name__ == "__main__":
    main()
