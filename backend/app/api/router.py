from fastapi import APIRouter

from app.api.endpoints import auth, products, competitors, price_logs

api_router = APIRouter(prefix="/api/v1")

api_router.include_router(auth.router)
api_router.include_router(products.router)
api_router.include_router(competitors.router)
api_router.include_router(price_logs.router)
