import os
import sys

import pandas as pd
import pymysql

# Credentials come from the environment; never hardcode secrets.
#   export DB_HOST=... DB_USER=... DB_PASSWORD=... DB_NAME=clair-meta-db
DB_CONFIG = {
    'host': os.environ.get('DB_HOST', ''),
    'port': int(os.environ.get('DB_PORT', '3306')),
    'user': os.environ.get('DB_USER', ''),
    'password': os.environ.get('DB_PASSWORD', ''),
    'database': os.environ.get('DB_NAME', 'clair-meta-db'),
    'connect_timeout': 10
}

def verify_data():
    """Connect to the database and display the first 5 rows of metavideos table."""
    conn = None
    try:
        print(f"Connecting to database '{DB_CONFIG['database']}' on {DB_CONFIG['host']}...")
        conn = pymysql.connect(**DB_CONFIG)

        # Use pandas for a clean tabular output
        query = "SELECT * FROM metavideos ORDER BY video_id DESC LIMIT 5"
        df = pd.read_sql(query, conn)

        if df.empty:
            print("\nThe 'metavideos' table is empty.")
        else:
            print(f"\nSuccessfully fetched {len(df)} rows from 'metavideos':")
            # Display all columns
            pd.set_option('display.max_columns', None)
            pd.set_option('display.width', 2000)
            print(df)

            # Also show total count
            with conn.cursor() as cursor:
                cursor.execute("SELECT COUNT(*) FROM metavideos")
                total = cursor.fetchone()[0]
                print(f"\nTotal records in table: {total}")

    except Exception as e:
        print(f"\nError: {e}")
        sys.exit(1)
    finally:
        if conn:
            conn.close()
            print("\nDatabase connection closed.")

if __name__ == "__main__":
    verify_data()
