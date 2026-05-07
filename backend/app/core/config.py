from pydantic_settings import BaseSettings
from functools import lru_cache


class Settings(BaseSettings):
    # Database
    DATABASE_URL: str

    # Auth
    SECRET_KEY: str
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60
    ALGORITHM: str = "HS256"

    # App
    ENVIRONMENT: str = "development"

    # Scraper
    SCRAPE_INTERVAL_MINUTES: int  # Required — no default. Must be set in .env
    SCRAPE_REQUEST_TIMEOUT: int = 30  # seconds per page load
    SCRAPE_USER_AGENT: str = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/123.0.0.0 Safari/537.36"
    )

    # Serper
    SERPER_API_KEY: str = ""

    # Proxy (optional — residential proxy for bot-blocked sites)
    # When PROXY_URL is not set, all scraping uses direct connections.
    # When set, both httpx and Playwright route through this proxy.
    # Supported formats:
    #   http://proxy.example.com:8080
    #   http://user:pass@proxy.example.com:8080  (credentials embedded)
    # If credentials are supplied separately via PROXY_USERNAME / PROXY_PASSWORD,
    # they take precedence over any credentials embedded in PROXY_URL.
    PROXY_URL: str = ""
    PROXY_USERNAME: str = ""
    PROXY_PASSWORD: str = ""

    # Shopify App credentials (Phase 3)
    # Obtained from the Shopify Partners dashboard → App → Client credentials.
    # Required for OAuth flow. Leave blank in local dev until testing OAuth.
    SHOPIFY_API_KEY: str = ""
    SHOPIFY_API_SECRET: str = ""

    # Public URL of this application — used as the OAuth redirect_uri base.
    # Local dev: http://localhost:8000
    # Production: http://pricesense-alb-1732027809.ap-south-2.elb.amazonaws.com
    APP_URL: str = ""

    class Config:
        env_file = ".env"


@lru_cache()
def get_settings() -> Settings:
    return Settings()

settings = get_settings()
