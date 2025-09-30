import psycopg2
from psycopg2.extras import RealDictCursor

def get_connection():
    return psycopg2.connect(
        host="localhost",
        port=5433,
        database="scrapingdb",
        user="postgres",
        password="postgres"
    )

def create_table():
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("""
            CREATE TABLE IF NOT EXISTS products (
                id SERIAL PRIMARY KEY,
                product_id TEXT UNIQUE,   -- some unique identifier (SKU, URL, etc.)
                name TEXT,
                price NUMERIC,
                image_url TEXT,
                scraped_at TIMESTAMP DEFAULT NOW()
            );
            """)
            conn.commit()

# create_table()

