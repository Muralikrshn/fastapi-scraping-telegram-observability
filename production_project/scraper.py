import asyncio
import csv
import logging
import random
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import List, Optional, Tuple, Dict, Any
import sys
import os

import requests
from lxml import html
from telegram import Bot
from telegram.error import TelegramError
from database import get_connection

from dotenv import load_dotenv
load_dotenv()

# OpenTelemetry imports
from opentelemetry import trace, metrics
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.resources import Resource
from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
from opentelemetry.exporter.otlp.proto.grpc.metric_exporter import OTLPMetricExporter
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
from opentelemetry.instrumentation.requests import RequestsInstrumentor
from opentelemetry.instrumentation.logging import LoggingInstrumentor
from opentelemetry.trace.status import Status, StatusCode

# Configure OpenTelemetry
resource = Resource.create({
    "service.name": "ecommerce-scraper",
    "service.version": "1.0.0",
    "deployment.environment": "production"
})

# Initialize tracing
trace_provider = TracerProvider(resource=resource)
trace.set_tracer_provider(trace_provider)

# Add OTLP exporter for traces (configure your OTLP endpoint)
otlp_trace_exporter = OTLPSpanExporter(
    endpoint="http://localhost:4317",  # Jaeger/OTEL collector endpoint
    insecure=True
)
span_processor = BatchSpanProcessor(otlp_trace_exporter)
trace_provider.add_span_processor(span_processor)

# Initialize metrics
metric_reader = PeriodicExportingMetricReader(
    OTLPMetricExporter(
        endpoint="http://localhost:4317",
        insecure=True
    ),
    export_interval_millis=60000  # Export every 60 seconds
)
metric_provider = MeterProvider(resource=resource, metric_readers=[metric_reader])
metrics.set_meter_provider(metric_provider)

# Get tracer and meter
tracer = trace.get_tracer(__name__)
meter = metrics.get_meter(__name__)

# Metrics
pages_scraped_counter = meter.create_counter(
    "scraper.pages_scraped",
    description="Total number of pages scraped"
)
products_counter = meter.create_counter(
    "scraper.products_extracted",
    description="Total number of products extracted"
)
errors_counter = meter.create_counter(
    "scraper.errors_total",
    description="Total number of errors encountered"
)
request_histogram = meter.create_histogram(
    "scraper.request_duration",
    description="HTTP request duration in seconds",
    unit="s"
)
telegram_messages_counter = meter.create_counter(
    "scraper.telegram_messages_sent",
    description="Total number of Telegram messages sent"
)
retry_counter = meter.create_counter(
    "scraper.retries_total",
    description="Total number of request retries"
)
csv_writes_counter = meter.create_counter(
    "scraper.csv_writes",
    description="Total number of CSV write operations"
)
db_write_counter = meter.create_counter(
    "scraper.db_writes",
    description="Number of product writes to PostgreSQL"
)

# Instrument requests and logging
RequestsInstrumentor().instrument()
LoggingInstrumentor().instrument(set_logging_format=True)

# Create logger
logger = logging.getLogger(__name__)
logger.setLevel(logging.DEBUG)

# Remove default handlers if any
if logger.hasHandlers():
    logger.handlers.clear()

# File handler
file_handler = logging.FileHandler(r"C:\Users\murha\production_project\scraper.log")
file_handler.setLevel(logging.DEBUG)

# Console handler
console_handler = logging.StreamHandler(sys.stdout)
console_handler.setLevel(logging.DEBUG)

# Formatter (with OTel trace/span IDs if available)
formatter = logging.Formatter(
    "%(asctime)s - %(name)s - %(levelname)s - %(message)s - trace_id=%(otelTraceID)s span_id=%(otelSpanID)s"
)

file_handler.setFormatter(formatter)
console_handler.setFormatter(formatter)

# Attach handlers
logger.addHandler(file_handler)
logger.addHandler(console_handler)



class ScrapingError(Exception):
    """Custom exception for scraping errors"""
    pass

class RateLimitError(ScrapingError):
    """Exception for rate limiting"""
    pass

class BlockedError(ScrapingError):
    """Exception for being blocked"""
    pass

class ProductScraper:
    def __init__(self, bot_token: str, channel_id: str, csv_filename: str = 'products.csv'):
        self.bot_token = bot_token
        self.channel_id = channel_id
        self.csv_filename = csv_filename
        self.session = requests.Session()
        self.bot = None
        
        # Rate limiting configuration
        self.min_delay = 2.0  # Minimum delay between requests
        self.max_delay = 5.0  # Maximum delay between requests
        self.retry_delays = [10, 30, 60, 180, 300]  # Exponential backoff delays
        self.max_retries = 5
        
        # Request headers rotation
        self.headers_pool = [
            {
                "user-agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
                "accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
                "accept-encoding": "gzip, deflate, br",
                "accept-language": "en-US,en;q=0.9",
                "referer": "https://themes.woocommerce.com/"
            },
            {
                "user-agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
                "accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
                "accept-encoding": "gzip, deflate, br",
                "accept-language": "en-GB,en;q=0.9,en-US;q=0.8",
                "referer": "https://themes.woocommerce.com/"
            },
            {
                "user-agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
                "accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
                "accept-encoding": "gzip, deflate, br",
                "accept-language": "en-IN,en-GB;q=0.9,en-US;q=0.8,en;q=0.7",
                "referer": "https://themes.woocommerce.com/"
            }
        ]
        
        # XPath selectors
        self.xpaths = {
            'electronics_list': "//ul[@class='products columns-4']/li[contains(@class, 'purchasable')]",
            "product_id": "(.//li[contains(@class, 'purchasable')]/a)[2]/@data-product_id",
            "image": ".//a[@class='woocommerce-LoopProduct-link woocommerce-loop-product__link']/img/@src",
            "name": ".//a[@class='woocommerce-LoopProduct-link woocommerce-loop-product__link']/h2/text()",
            "price": ".//span[@class='woocommerce-Price-amount amount']/bdi/text()",
            "next_page": "(//a[@class='next page-numbers'])[1]/@href"
        }
        
        self.scraped_products = []
        self.total_scraped = 0

    def save_product(self, product):
        with tracer.start_as_current_span("save_product_to_db") as span:
            span.set_attributes({
                "product.id": product.get("id"),
                "product.name": product.get("name"),
                "product.price": product.get("price"),
                "product.image_url": product.get("image_url")
            })

            try:
                conn = get_connection()
                cur = conn.cursor()
                cur.execute("""
                    INSERT INTO products (product_id, name, price, image_url)
                    VALUES (%s, %s, %s, %s)
                    ON CONFLICT (product_id) DO UPDATE
                    SET name = EXCLUDED.name,
                        price = EXCLUDED.price,
                        image_url = EXCLUDED.image_url,
                        scraped_at = NOW()
                """, (product["id"], product["name"], product["price"], product["image_url"]))
                conn.commit()
                cur.close()
                conn.close()

                # Update metrics
                db_write_counter.add(1, {"status": "success"})
                span.set_status(Status(StatusCode.OK))
                
            except Exception as e:
                span.record_exception(e)
                span.set_status(Status(StatusCode.ERROR, str(e)))
                db_write_counter.add(1, {"status": "error"})
                raise
     
    @tracer.start_as_current_span("initialize_bot")
    async def initialize_bot(self) -> None:
        """Initialize Telegram bot"""
        span = trace.get_current_span()
        
        try:
            span.set_attributes({
                "bot.token_length": len(self.bot_token),
                "channel.id": self.channel_id
            })
            
            self.bot = Bot(token=self.bot_token)
            # Test bot connection
            bot_info = await self.bot.get_me()
            
            span.set_attributes({
                "bot.username": bot_info.username,
                "bot.first_name": bot_info.first_name,
                "bot.id": bot_info.id
            })
            
            logger.info(f"Telegram bot initialized successfully: {bot_info.username}")
            span.set_status(Status(StatusCode.OK))
            
        except Exception as e:
            span.record_exception(e)
            span.set_status(Status(StatusCode.ERROR, str(e)))
            errors_counter.add(1, {"error_type": "telegram_init", "component": "bot"})
            logger.error(f"Failed to initialize Telegram bot: {e}")
            raise
    
    def get_random_headers(self) -> Dict[str, str]:
        """Get random headers from the pool"""
        with tracer.start_as_current_span("get_random_headers") as span:
            headers = random.choice(self.headers_pool).copy()
            span.set_attributes({
                "headers.user_agent": headers.get("user-agent", ""),
                "headers.count": len(self.headers_pool)
            })
            return headers
    
    def random_delay(self) -> None:
        """Add random delay between requests"""
        with tracer.start_as_current_span("random_delay") as span:
            delay = random.uniform(self.min_delay, self.max_delay)
            span.set_attributes({
                "delay.seconds": delay,
                "delay.min": self.min_delay,
                "delay.max": self.max_delay
            })
            logger.debug(f"Waiting {delay:.2f} seconds...")
            time.sleep(delay)
    
    @tracer.start_as_current_span("make_request")
    def make_request(self, url: str, retry_count: int = 0) -> Tuple[str, html.HtmlElement]:
        """Make HTTP request with error handling and retries"""
        span = trace.get_current_span()
        start_time = time.time()
        
        if retry_count >= self.max_retries:
            span.set_status(Status(StatusCode.ERROR, "Max retries exceeded"))
            errors_counter.add(1, {"error_type": "max_retries", "component": "http"})
            raise ScrapingError(f"Max retries exceeded for URL: {url}")
        
        headers = self.get_random_headers()
        
        span.set_attributes({
            "http.url": url,
            "http.method": "GET",
            "http.retry_count": retry_count,
            "http.max_retries": self.max_retries,
            "http.user_agent": headers.get("user-agent", "")
        })
        
        try:
            logger.info(f"Requesting URL: {url} (attempt {retry_count + 1})")
            
            response = requests.get(
                url, 
                headers=headers, 
                timeout=30,
                allow_redirects=True
            )
            # print(response.headers.get("Content-Encoding", ""))

            
            
            duration = time.time() - start_time
            request_histogram.record(duration, {
                "http.status_code": str(response.status_code),
                "http.method": "GET"
            })
            
            span.set_attributes({
                "http.status_code": response.status_code,
                "http.response.size": len(response.content),
                "http.duration": duration
            })
            
            # Check for rate limiting or blocking
            if response.status_code == 429:
                span.set_status(Status(StatusCode.ERROR, "Rate limited"))
                errors_counter.add(1, {"error_type": "rate_limit", "component": "http"})
                raise RateLimitError("Rate limited by server")
            elif response.status_code == 403:
                span.set_status(Status(StatusCode.ERROR, "Access forbidden"))
                errors_counter.add(1, {"error_type": "blocked", "component": "http"})
                raise BlockedError("Access forbidden - possibly blocked")
            elif response.status_code == 404:
                span.set_status(Status(StatusCode.ERROR, "Page not found"))
                errors_counter.add(1, {"error_type": "not_found", "component": "http"})
                raise ScrapingError(f"Page not found: {url}")
            elif not response.ok:
                span.set_status(Status(StatusCode.ERROR, f"HTTP {response.status_code}"))
                errors_counter.add(1, {"error_type": "http_error", "component": "http"})
                raise ScrapingError(f"HTTP {response.status_code}: {response.reason}")
            
            # Check for common blocking indicators in content
            content_lower = response.text.lower()
            blocking_indicators = [
                "access denied", "blocked", "captcha", "cloudflare",
                "please verify you are human", "security check"
            ]
            
            if any(indicator in content_lower for indicator in blocking_indicators):
                span.set_status(Status(StatusCode.ERROR, "Blocking mechanism detected"))
                errors_counter.add(1, {"error_type": "content_blocked", "component": "http"})
                raise BlockedError("Detected blocking mechanism in response")
            
            
            
            tree = html.fromstring(response.text)
            
            span.set_attributes({
                "html.elements_count": len(tree.xpath("//*"))
            })
            span.set_status(Status(StatusCode.OK))
            
            logger.info(f"Successfully parsed HTML for: {url} (duration: {duration:.2f}s)")
            return url, tree
            
        except (RateLimitError, BlockedError) as e:
            retry_counter.add(1, {"error_type": type(e).__name__.lower(), "retry_count": str(retry_count)})
            delay = self.retry_delays[min(retry_count, len(self.retry_delays) - 1)]
            
            span.add_event("retry_scheduled", {
                "retry.delay": delay,
                "retry.reason": str(e)
            })
            
            logger.warning(f"{e} - Waiting {delay} seconds before retry...")
            time.sleep(delay)
            return self.make_request(url, retry_count + 1)
            
        except requests.exceptions.RequestException as e:
            span.record_exception(e)
            errors_counter.add(1, {"error_type": "request_exception", "component": "http"})
            logger.error(f"Request failed for {url}: {e}")
            
            if retry_count < self.max_retries:
                retry_counter.add(1, {"error_type": "request_exception", "retry_count": str(retry_count)})
                delay = self.retry_delays[min(retry_count, len(self.retry_delays) - 1)]
                logger.info(f"Retrying in {delay} seconds...")
                time.sleep(delay)
                return self.make_request(url, retry_count + 1)
            
            span.set_status(Status(StatusCode.ERROR, str(e)))
            raise ScrapingError(f"Request failed after {self.max_retries} retries: {e}")
        
        except Exception as e:
            span.record_exception(e)
            span.set_status(Status(StatusCode.ERROR, str(e)))
            errors_counter.add(1, {"error_type": "unexpected", "component": "http"})
            logger.error(f"Unexpected error for {url}: {e}")
            raise ScrapingError(f"Unexpected error: {e}")
    
    @tracer.start_as_current_span("extract_product_data")
    def extract_product_data(self, product_element) -> Optional[Dict[str, str]]:
        """Extract product data from HTML element with error handling"""
        span = trace.get_current_span()
        
        try:
            # Extract product id
            product_ids = product_element.xpath('.//a[2]/@data-product_id')
            product_id = product_ids[0] if product_ids else "unknown_id"

            # Extract name
            name_elements = product_element.xpath(self.xpaths['name'])
            name = name_elements[0].strip() if name_elements else "Unknown Product"
            
            # Extract price
            price_elements = product_element.xpath(self.xpaths['price'])
            price = price_elements[0].strip() if price_elements else "Price not available"
            
            # Extract image
            image_elements = product_element.xpath(self.xpaths['image'])
            image_url = image_elements[0].strip() if image_elements else "No image"
            
            span.set_attributes({
                "product.id": product_id,
                "product.name": name,
                "product.price": price,
                "product.has_image": image_url != "No image_url",
                "xpath.name_found": bool(name_elements),
                "xpath.price_found": bool(price_elements),
                "xpath.image_found": bool(image_elements)
            })
            
            # Validate extracted data
            if not name or name == "Unknown Product":
                span.set_status(Status(StatusCode.ERROR, "Product name not found"))
                errors_counter.add(1, {"error_type": "missing_name", "component": "extraction"})
                logger.warning("Product name not found, skipping...")
                return None
                
            product_data = {
                'id': product_id,
                'name': name,
                'price': price,
                'image_url': image_url
            }

            # save the product to the database
            self.save_product(product_data)
            
            span.set_status(Status(StatusCode.OK))
            logger.debug(f"Extracted product: {product_data}")
            return product_data
            
        except Exception as e:
            span.record_exception(e)
            span.set_status(Status(StatusCode.ERROR, str(e)))
            errors_counter.add(1, {"error_type": "extraction_error", "component": "extraction"})
            logger.error(f"Error extracting product data: {e}")
            return None
    
    @tracer.start_as_current_span("get_next_page_url")
    def get_next_page_url(self, tree: html.HtmlElement) -> Optional[str]:
        """Get next page URL"""
        span = trace.get_current_span()
        
        try:
            next_page_elements = tree.xpath(self.xpaths['next_page'])
            next_url = next_page_elements[0] if next_page_elements else None
            
            span.set_attributes({
                "pagination.has_next": bool(next_page_elements),
                "pagination.next_url": next_url or "None"
            })
            
            span.set_status(Status(StatusCode.OK))
            return next_url
            
        except Exception as e:
            span.record_exception(e)
            span.set_status(Status(StatusCode.ERROR, str(e)))
            errors_counter.add(1, {"error_type": "pagination_error", "component": "extraction"})
            logger.error(f"Error getting next page URL: {e}")
            return None
    
    @tracer.start_as_current_span("save_to_csv")
    def save_to_csv(self, products: List[Dict[str, str]]) -> None:
        """Save products to CSV file"""
        span = trace.get_current_span()
        
        try:
            file_exists = Path(self.csv_filename).exists()
            
            span.set_attributes({
                "csv.filename": self.csv_filename,
                "csv.file_exists": file_exists,
                "csv.products_count": len(products)
            })
            
            with open(self.csv_filename, mode='a' if file_exists else 'w', 
                     newline='', encoding='utf-8') as file:
                writer = csv.writer(file)
                
                if not file_exists:
                    writer.writerow(['Name', 'Price', 'Image'])  # Header
                
                for product in products:
                    writer.writerow([product['name'], product['price'], product['image_url']])
            
            csv_writes_counter.add(1, {"products_count": str(len(products))})
            span.set_status(Status(StatusCode.OK))
            logger.info(f"Saved {len(products)} products to {self.csv_filename}")
            
        except Exception as e:
            span.record_exception(e)
            span.set_status(Status(StatusCode.ERROR, str(e)))
            errors_counter.add(1, {"error_type": "csv_write", "component": "storage"})
            logger.error(f"Error saving to CSV: {e}")
            raise
    
    @tracer.start_as_current_span("send_telegram_notification")
    async def send_telegram_notification(self, products: List[Dict[str, str]], 
                                       start_index: int = 0) -> None:
        """Send product notification to Telegram channel"""
        span = trace.get_current_span()
        
        try:
            if not self.bot:
                await self.initialize_bot()
            
            if not products:
                span.set_status(Status(StatusCode.ERROR, "No products to send"))
                logger.warning("No products to send to Telegram")
                return
            
            span.set_attributes({
                "telegram.products_count": len(products),
                "telegram.start_index": start_index,
                "telegram.channel_id": self.channel_id
            })
            
            # Create message
            message = f"🔥 New Products Alert! ({len(products)} items)\n\n"
            
            for i, product in enumerate(products[:10], start_index + 1):  # Limit to 10 products per message
                message += f"{i}. {product['id']} - {product['name']} - {product['price']}\n"
                if product['image_url'] != "No image":
                    message += f"Image: {product['image_url']}\n"
                message += "\n"
            
            # Add timestamp
            message += f"📅 Scraped at: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"
            
            span.set_attributes({
                "telegram.message_length": len(message)
            })
            
            # Send message
            time.sleep(5)
            await self.bot.send_message(chat_id=self.channel_id, text=message)
            
            telegram_messages_counter.add(1, {"products_count": str(len(products))})
            span.set_status(Status(StatusCode.OK))
            logger.info(f"Successfully sent Telegram notification with {len(products)} products")
            
        except TelegramError as e:
            span.record_exception(e)
            span.set_status(Status(StatusCode.ERROR, str(e)))
            errors_counter.add(1, {"error_type": "telegram_error", "component": "notification"})
            logger.error(f"Telegram error: {e}")
            raise
        except Exception as e:
            span.record_exception(e)
            span.set_status(Status(StatusCode.ERROR, str(e)))
            errors_counter.add(1, {"error_type": "notification_error", "component": "notification"})
            logger.error(f"Error sending Telegram notification: {e}")
            raise
    
    @tracer.start_as_current_span("scrape_page")
    def scrape_page(self, url: str) -> List[Dict[str, str]]:
        """Scrape a single page"""
        span = trace.get_current_span()
        
        try:
            span.set_attributes({
                "scraping.url": url,
                "scraping.page_type": "product_list"
            })
            
            url, tree = self.make_request(url)
            # print(tree.xpath(self.xpaths['electronics_list']))
            
            # Get product elements
            product_elements = tree.xpath(self.xpaths['electronics_list'])
            # print(product_elements)
            
            span.set_attributes({
                "scraping.elements_found": len(product_elements)
            })
            
            if not product_elements:
                span.set_status(Status(StatusCode.ERROR, "No products found"))
                logger.warning(f"No products found on page: {url}")
                return []
            
            logger.info(f"Found {len(product_elements)} products on page")
            
            # Extract product data
            products = []
            successful_extractions = 0
            
            for i, element in enumerate(product_elements):
                with tracer.start_as_current_span("extract_single_product") as product_span:
                    product_span.set_attributes({
                        "product.index": i,
                        "product.total": len(product_elements)
                    })
                    
                    product_data = self.extract_product_data(element)
                    if product_data:
                        products.append(product_data)
                        successful_extractions += 1
            
            products_counter.add(len(products), {"page_url": url})
            
            span.set_attributes({
                "scraping.products_extracted": len(products),
                "scraping.extraction_success_rate": successful_extractions / len(product_elements) if product_elements else 0
            })
            span.set_status(Status(StatusCode.OK))
            
            logger.info(f"Successfully extracted {len(products)} products from page")
            return products
            
        except Exception as e:
            span.record_exception(e)
            span.set_status(Status(StatusCode.ERROR, str(e)))
            errors_counter.add(1, {"error_type": "page_scraping", "component": "scraping"})
            logger.error(f"Error scraping page {url}: {e}")
            raise
    
    @tracer.start_as_current_span("scrape_all_pages")
    async def scrape_all_pages(self, start_url: str, max_pages: int = 50, 
                              telegram_batch_size: int = 20) -> None:
        """Scrape all pages starting from start_url"""
        span = trace.get_current_span()
        current_url = start_url
        page_count = 0
        all_products = []
        
        span.set_attributes({
            "scraping.start_url": start_url,
            "scraping.max_pages": max_pages,
            "scraping.telegram_batch_size": telegram_batch_size
        })
        
        try:
            while current_url and page_count < max_pages:
                page_count += 1
                
                with tracer.start_as_current_span("scrape_single_page") as page_span:
                    page_span.set_attributes({
                        "page.number": page_count,
                        "page.url": current_url
                    })
                    
                    logger.info(f"\n====== Scraping Page {page_count}: {current_url} ======")
                    
                    # Scrape current page
                    products = self.scrape_page(current_url)
                    
                    if products:
                        all_products.extend(products)
                        self.total_scraped += len(products)
                        
                        page_span.set_attributes({
                            "page.products_found": len(products),
                            "page.total_products": self.total_scraped
                        })
                        
                        # Save to CSV periodically
                        self.save_to_csv(products)
                        
                        # Send Telegram notification in batches
                        if len(all_products) >= telegram_batch_size:
                            await self.send_telegram_notification(
                                all_products[-telegram_batch_size:], 
                                self.total_scraped - telegram_batch_size
                            )
                    
                    # Get next page URL
                    _, tree = self.make_request(current_url)
                    next_url = self.get_next_page_url(tree)
                    
                    if not next_url:
                        logger.info("No more pages found")
                        break
                    
                    current_url = next_url
                    
                    # Add delay between pages
                    self.random_delay()
                
                pages_scraped_counter.add(1, {"status": "success"})
            
            # Send final notification for remaining products
            remaining_products = len(all_products) % telegram_batch_size
            if remaining_products > 0:
                await self.send_telegram_notification(
                    all_products[-remaining_products:], 
                    self.total_scraped - remaining_products
                )
            
            span.set_attributes({
                "scraping.pages_completed": page_count,
                "scraping.total_products": self.total_scraped,
                "scraping.status": "completed"
            })
            span.set_status(Status(StatusCode.OK))
            
            logger.info(f"\n====== Scraping Complete ======")
            logger.info(f"Total pages scraped: {page_count}")
            logger.info(f"Total products scraped: {self.total_scraped}")
            logger.info(f"Products saved to: {self.csv_filename}")
            
        except KeyboardInterrupt:
            span.add_event("scraping_interrupted")
            span.set_status(Status(StatusCode.ERROR, "Interrupted by user"))
            logger.info("Scraping interrupted by user")
        except Exception as e:
            span.record_exception(e)
            span.set_status(Status(StatusCode.ERROR, str(e)))
            errors_counter.add(1, {"error_type": "scraping_session", "component": "scraping"})
            logger.error(f"Error during scraping: {e}")
            raise
        finally:
            # Close session
            self.session.close()
            # if self.bot:
            #     await self.bot.close()
            
            span.add_event("cleanup_completed", {
                "session_closed": True,
                "bot_closed": self.bot is not None
            })

@tracer.start_as_current_span("main")
async def main():
    """Main function"""
    span = trace.get_current_span()
    
    # Configuration
    BOT_TOKEN = os.getenv("BOT_TOKEN", "your-telegram-bot-token")
    CHANNEL_ID = os.getenv("CHANNEL_ID", "@yourchannel")
    START_URL = "http://themes.woocommerce.com/storefront/product-category/electronics/"
    CSV_FILENAME = 'products.csv'
    MAX_PAGES = 10  # Adjust as needed
    TELEGRAM_BATCH_SIZE = 10  # Products per Telegram message
    
    span.set_attributes({
        "config.start_url": START_URL,
        "config.csv_filename": CSV_FILENAME,
        "config.max_pages": MAX_PAGES,
        "config.telegram_batch_size": TELEGRAM_BATCH_SIZE
    })
    
    # Initialize scraper
    scraper = ProductScraper(
        bot_token=BOT_TOKEN,
        channel_id=CHANNEL_ID,
        csv_filename=CSV_FILENAME
    )
    
    try:
        # Start scraping
        await scraper.scrape_all_pages(
            start_url=START_URL,
            max_pages=MAX_PAGES,
            telegram_batch_size=TELEGRAM_BATCH_SIZE
        )
        
        span.set_status(Status(StatusCode.OK))
        return 0
        
    except Exception as e:
        span.record_exception(e)
        span.set_status(Status(StatusCode.ERROR, str(e)))
        errors_counter.add(1, {"error_type": "application_error", "component": "main"})
        logger.error(f"Application error: {e}")
        return 1

if __name__ == "__main__":
    
    # New Scraper Run Header
    logger.info("=" * 100)
    logger.info("🚀 New Scraper Run Started")
    logger.info("=" * 100)

    # Initialize telemetry before starting the application
    logger.info("Starting E-commerce Scraper with OpenTelemetry instrumentation")
    
    try:
        exit_code = asyncio.run(main())
    except Exception as e:
        logger.error(f"Fatal error: {e}")
        exit_code = 1
    finally:
        # Ensure all telemetry data is exported before shutdown
        logger.info("Shutting down telemetry providers...")
        
        # Force flush of spans and metrics
        if hasattr(trace_provider, 'force_flush'):
            trace_provider.force_flush(timeout_millis=5000)
        if hasattr(metric_provider, 'force_flush'):
            metric_provider.force_flush(timeout_millis=5000)
        
        # Shutdown providers
        if hasattr(trace_provider, 'shutdown'):
            trace_provider.shutdown()
        if hasattr(metric_provider, 'shutdown'):
            metric_provider.shutdown()
        
        logger.info(f"Application exiting with code: {exit_code}")
    
    exit(exit_code)