CREATE TABLE products (
    id SERIAL PRIMARY KEY,
    product_id TEXT UNIQUE,   -- some unique identifier (SKU, URL, etc.)
    name TEXT,
    price TEXT,
    image_url TEXT,
    scraped_at TIMESTAMP DEFAULT NOW()
);
