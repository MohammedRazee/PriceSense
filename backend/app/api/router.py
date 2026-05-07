from fastapi import APIRouter
from app.api.endpoints import auth, products, competitors, price_logs, scraper
from app.api.endpoints import analytics
from app.api.endpoints import sites      # Tier 1
from app.api.endpoints import discovery  # Tier 2
from app.api.endpoints import pipeline   # Tier 1→2→3 pipeline + suggested price
from app.api.endpoints import auth_shopify  # Shopify OAuth
from app.api.endpoints import shopify       # Shopify Product Sync (Phase 3.2)

api_router = APIRouter()

api_router.include_router(auth.router,          prefix="/auth")
api_router.include_router(auth_shopify.router,  prefix="/auth")
api_router.include_router(products.router,      prefix="/products",    tags=["Products"])
api_router.include_router(competitors.router,   prefix="/competitors", tags=["Competitors"])
api_router.include_router(price_logs.router,    prefix="/price-logs",  tags=["Price Logs"])
api_router.include_router(scraper.router,       prefix="",             tags=["Scraper"])
api_router.include_router(analytics.router)
api_router.include_router(sites.router,         prefix="/sites",       tags=["Sites"])
api_router.include_router(discovery.router,     prefix="/sites",       tags=["Discovery"])
api_router.include_router(pipeline.router,      prefix="",             tags=["Pipeline"])
api_router.include_router(shopify.router,       prefix="/shopify",     tags=["Shopify"])
