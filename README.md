# E-commerce Product Scraper & API

A comprehensive web scraping solution with OpenTelemetry instrumentation that scrapes product data from WooCommerce stores, stores it in PostgreSQL, and provides a REST API for data access. Includes real-time Telegram notifications and observability features.

## 🚀 Features

- **Web Scraping**: Automated scraping of product listings with pagination support
- **Rate Limiting**: Built-in request throttling and retry mechanisms
- **Database Storage**: PostgreSQL integration for persistent product data
- **Telegram Notifications**: Real-time alerts for newly scraped products
- **REST API**: FastAPI-based API for accessing scraped data
- **Observability**: Full OpenTelemetry instrumentation (traces, metrics, logs)
- **Error Handling**: Robust error handling with automatic retries
- **CSV Export**: Products automatically saved to CSV files

## 📋 Prerequisites

- Python 3.8+
- PostgreSQL database
- Telegram Bot Token and Channel ID
- OpenTelemetry Collector (optional, for telemetry)

## 🛠️ Installation

### 1. Clone the Repository

```bash
git clone <your-repository-url>
cd <project-directory>
```

### 2. Install Dependencies

```bash
pip install -r requirements.txt
```

Required packages:
```
fastapi
uvicorn
requests
lxml
python-telegram-bot
psycopg2-binary
python-dotenv
opentelemetry-api
opentelemetry-sdk
opentelemetry-instrumentation-requests
opentelemetry-instrumentation-logging
opentelemetry-exporter-otlp-proto-grpc
```

### 3. Database Setup

Create a PostgreSQL database and execute the following SQL:

```sql
CREATE DATABASE ecommerce_scraper;

\c ecommerce_scraper

CREATE TABLE products (
    id SERIAL PRIMARY KEY,
    product_id VARCHAR(255) UNIQUE NOT NULL,
    name VARCHAR(500) NOT NULL,
    price VARCHAR(100),
    image_url TEXT,
    scraped_at TIMESTAMP DEFAULT NOW(),
    created_at TIMESTAMP DEFAULT NOW()
);

CREATE INDEX idx_product_id ON products(product_id);
CREATE INDEX idx_scraped_at ON products(scraped_at DESC);
```

### 4. Create Database Connection Files

**database.py** (for scraper):
```python
import psycopg2
import os

def get_connection():
    return psycopg2.connect(
        host=os.getenv("DB_HOST", "localhost"),
        database=os.getenv("DB_NAME", "ecommerce_scraper"),
        user=os.getenv("DB_USER", "postgres"),
        password=os.getenv("DB_PASSWORD", "your_password"),
        port=os.getenv("DB_PORT", "5432")
    )
```

**db_connection.py** (for API):
```python
import psycopg2
import os

def get_connection():
    return psycopg2.connect(
        host=os.getenv("DB_HOST", "localhost"),
        database=os.getenv("DB_NAME", "ecommerce_scraper"),
        user=os.getenv("DB_USER", "postgres"),
        password=os.getenv("DB_PASSWORD", "your_password"),
        port=os.getenv("DB_PORT", "5432")
    )
```

### 5. Environment Configuration

Create a `.env` file in the project root:

```env
# Telegram Configuration
BOT_TOKEN=your_telegram_bot_token_here
CHANNEL_ID=@your_channel_or_chat_id

# Database Configuration
DB_HOST=localhost
DB_NAME=ecommerce_scraper
DB_USER=postgres
DB_PASSWORD=your_database_password
DB_PORT=5432

# OpenTelemetry Configuration (optional)
OTEL_EXPORTER_OTLP_ENDPOINT=http://localhost:4317
```

### 6. Get Telegram Bot Token

1. Open Telegram and search for `@BotFather`
2. Send `/newbot` and follow the instructions
3. Copy the token provided
4. Create a channel or get your chat ID
5. Add the bot as an administrator to your channel

## 🚀 Usage

### Running the Scraper

```bash
python scraper.py
```

**Configuration options** (modify in `scraper.py` main function):
- `MAX_PAGES`: Number of pages to scrape (default: 10)
- `TELEGRAM_BATCH_SIZE`: Products per Telegram notification (default: 10)
- `START_URL`: Target website URL

### Running the API

```bash
uvicorn api:app --reload --host 0.0.0.0 --port 8000
```

The API will be available at `http://localhost:8000`

### API Endpoints

#### GET `/`
Root endpoint
```bash
curl http://localhost:8000/
```

Response:
```json
{
  "message": "Welcome to MyStore API"
}
```

#### GET `/products`
Retrieve all scraped products
```bash
curl http://localhost:8000/products
```

Response:
```json
{
  "data": [
    [1, "12345", "Product Name", "$99.99", "https://example.com/image.jpg", "2025-09-30T10:30:00", "2025-09-30T10:30:00"]
  ]
}
```

### API Documentation

Access interactive API docs at:
- Swagger UI: `http://localhost:8000/docs`
- ReDoc: `http://localhost:8000/redoc`

## 📊 OpenTelemetry Setup (Optional)

### Using Jaeger for Traces

1. Run Jaeger with Docker:
```bash
docker run -d --name jaeger \
  -e COLLECTOR_OTLP_ENABLED=true \
  -p 16686:16686 \
  -p 4317:4317 \
  jaegertracing/all-in-one:latest
```

2. Access Jaeger UI: `http://localhost:16686`

### Using Prometheus for Metrics

1. Install Prometheus
2. Configure `prometheus.yml`:
```yaml
scrape_configs:
  - job_name: 'otel-collector'
    static_configs:
      - targets: ['localhost:8889']
```

## 📝 Scraper Features

### Rate Limiting
- Random delays between requests (2-5 seconds)
- Exponential backoff on failures
- Maximum 5 retry attempts
- User-agent rotation

### Error Handling
- HTTP error detection (429, 403, 404)
- Content blocking detection
- Automatic retry with backoff
- Comprehensive logging

### Metrics Tracked
- `scraper.pages_scraped`: Total pages scraped
- `scraper.products_extracted`: Total products extracted
- `scraper.errors_total`: Total errors encountered
- `scraper.request_duration`: HTTP request duration
- `scraper.telegram_messages_sent`: Telegram notifications sent
- `scraper.retries_total`: Total retry attempts
- `scraper.csv_writes`: CSV write operations
- `scraper.db_writes`: Database write operations

## 📁 Project Structure

```
.
├── scraper.py              # Main scraper with OpenTelemetry
├── api.py                  # FastAPI REST API
├── database.py             # Database connection for scraper
├── db_connection.py        # Database connection for API
├── .env                    # Environment variables
├── products.csv            # Scraped products (auto-generated)
├── scraper.log            # Application logs (auto-generated)
└── README.md              # This file
```

## 🔧 Configuration

### Scraper Configuration

Modify in `scraper.py`:
```python
# Rate limiting
self.min_delay = 2.0  # Minimum delay (seconds)
self.max_delay = 5.0  # Maximum delay (seconds)
self.max_retries = 5  # Maximum retry attempts

# Retry delays (seconds)
self.retry_delays = [10, 30, 60, 180, 300]
```

### API Configuration

Modify CORS settings in `api.py`:
```python
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],  # Your frontend URL
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
```

## 🐛 Troubleshooting

### Database Connection Issues
```bash
# Check PostgreSQL status
sudo systemctl status postgresql

# Verify connection
psql -U postgres -d ecommerce_scraper -h localhost
```

### Telegram Bot Issues
- Verify bot token is correct
- Ensure bot is added as admin to channel
- Check channel ID format (@channelname or numeric ID)

### Scraper Blocking
- Increase delays between requests
- Reduce `MAX_PAGES` value
- Check for CAPTCHA or blocking mechanisms

### OpenTelemetry Connection
- Verify OTLP endpoint is running
- Check endpoint URL in configuration
- Ensure port 4317 is accessible

## 📊 Logs

Logs are written to:
- **Console**: Real-time output
- **File**: `C:\Users\murha\production_project\scraper.log`

Log format includes OpenTelemetry trace and span IDs for correlation.

## 🔐 Security Notes

- Never commit `.env` file to version control
- Use strong database passwords
- Keep Telegram bot token secure
- Implement rate limiting on API endpoints in production
- Use environment variables for all sensitive data

## 📈 Monitoring

The scraper includes comprehensive monitoring:

1. **Traces**: Track request flow through the system
2. **Metrics**: Monitor performance and errors
3. **Logs**: Detailed application logs with trace correlation

## 🤝 Contributing

1. Fork the repository
2. Create a feature branch
3. Commit your changes
4. Push to the branch
5. Create a Pull Request

## 📄 License

This project is licensed under the MIT License.

## 👥 Support

For issues and questions:
- Create an issue in the repository
- Check existing documentation
- Review logs for error details

## 🎯 Future Enhancements

- [ ] Add authentication to API
- [ ] Implement product change detection
- [ ] Add more data sources
- [ ] Create frontend dashboard
- [ ] Add scheduled scraping
- [ ] Implement data validation
- [ ] Add export to multiple formats
- [ ] Create Docker compose setup

---

**Note**: Ensure you have permission to scrape target websites and comply with their robots.txt and terms of service.
