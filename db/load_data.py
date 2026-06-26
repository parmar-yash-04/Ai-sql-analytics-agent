import os
import csv
import psycopg2
from psycopg2.extras import execute_values
from dotenv import load_dotenv
from pathlib import Path

load_dotenv()

DB_CONFIG = {
    "host": os.getenv("DB_HOST", "localhost"),
    "port": int(os.getenv("DB_PORT", 5432)),
    "dbname": os.getenv("DB_NAME", "olist_db"),
    "user": os.getenv("DB_USER", "postgres"),
    "password": os.getenv("DB_PASS", "postgres"),
}

ARCHIVE_DIR = Path(__file__).resolve().parent.parent / "archive"

CSV_TABLE_MAP = {
    "olist_customers_dataset.csv": "customers",
    "olist_orders_dataset.csv": "orders",
    "olist_order_items_dataset.csv": "order_items",
    "olist_order_payments_dataset.csv": "order_payments",
    "olist_order_reviews_dataset.csv": "order_reviews",
    "olist_products_dataset.csv": "products",
    "olist_sellers_dataset.csv": "sellers",
    "olist_geolocation_dataset.csv": "geolocation",
    "product_category_name_translation.csv": "product_category_name_translation",
}

def load_csv_to_table(conn, csv_path, table_name):
    cur = conn.cursor()
    with open(csv_path, "r", encoding="utf-8-sig") as f:
        reader = csv.reader(f)
        headers = next(reader)
        cols = ",".join(headers)
        rows = [[None if cell == "" else cell for cell in row] for row in reader]

    print(f"  Loading {len(rows):,} rows into {table_name}...")
    execute_values(cur, f"INSERT INTO {table_name} ({cols}) VALUES %s", rows, page_size=5000)
    conn.commit()
    cur.close()
    print(f"  Done: {table_name} ({len(rows):,} rows)")

def create_database_if_not_exists():
    conn = psycopg2.connect(
        host=DB_CONFIG["host"],
        port=DB_CONFIG["port"],
        user=DB_CONFIG["user"],
        password=DB_CONFIG["password"],
        dbname="postgres",
    )
    conn.autocommit = True
    cur = conn.cursor()
    cur.execute("SELECT 1 FROM pg_database WHERE datname = %s", (DB_CONFIG["dbname"],))
    if not cur.fetchone():
        cur.execute(f"CREATE DATABASE {DB_CONFIG['dbname']}")
        print(f"Created database: {DB_CONFIG['dbname']}")
    else:
        print(f"Database {DB_CONFIG['dbname']} already exists")
    cur.close()
    conn.close()

def run_schema(conn):
    schema_path = Path(__file__).resolve().parent / "schema.sql"
    with open(schema_path, "r", encoding="utf-8") as f:
        sql = f.read()
    cur = conn.cursor()
    cur.execute(sql)
    conn.commit()
    cur.close()
    print("Schema created successfully")

def main():
    create_database_if_not_exists()

    conn = psycopg2.connect(**DB_CONFIG)
    run_schema(conn)

    for csv_file, table_name in CSV_TABLE_MAP.items():
        csv_path = ARCHIVE_DIR / csv_file
        if not csv_path.exists():
            print(f"  Warning: {csv_file} not found, skipping")
            continue
        load_csv_to_table(conn, csv_path, table_name)

    conn.close()
    print("\nAll data loaded successfully!")

if __name__ == "__main__":
    main()
