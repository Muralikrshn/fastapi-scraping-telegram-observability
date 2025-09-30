from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from db_connection import get_connection

app = FastAPI(title="MyStore API", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],  # frontend URL
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# database connection
try:
    conn = get_connection()
    # Create a cursor
    cur = conn.cursor()
    print("Database connection established")

except Exception as e:
    print(f"Error connecting to the database: {e}")


# Root route
@app.get("/")
def root():
    return {"message": "Welcome to MyStore API"}

@app.get("/products")
def get_product_data():
    print(conn.status)
    if conn.status:
        cur.execute("SELECT * FROM products")
        rows = cur.fetchall()
        return {"data": rows}
    
    return {"error": "Database connection is not established"}



