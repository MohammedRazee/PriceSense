from datetime import datetime
from typing import Optional

from pydantic import BaseModel


class ShopifyProductRead(BaseModel):
    """Returned by GET /shopify/products — one synced product."""
    id: int
    shopify_product_id: int
    shopify_variant_id: Optional[int]
    title: str
    vendor: Optional[str]
    handle: Optional[str]
    price: Optional[float]
    image_url: Optional[str]
    synced_at: datetime
    user_id: int
    product_id: Optional[int]

    model_config = {"from_attributes": True}


class ShopifySyncResult(BaseModel):
    """Returned by POST /shopify/sync after a sync completes."""
    shopify_products_fetched: int
    shopify_products_created: int
    shopify_products_updated: int
    products_created: int
    message: str
