import psycopg2


def get_connection():
    return psycopg2.connect(
        host="localhost",
        port=5433,
        database="scrapingdb",
        user="postgres",
        password="postgres"
    )


try:
    con = get_connection()
    print("Database connection established")

except Exception as e:
    print(f"Error connecting to the database: {e}")

