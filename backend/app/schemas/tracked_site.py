from datetime import datetime
from typing import List, Optional
from pydantic import BaseModel, HttpUrl


# ── DiscoveredProduct ─────────────────────────────────────────────────────────

class DiscoveredProductRead(BaseModel):
    id: int
    site_id: int
    name: str
    url: str
    price: Optional[float] = None
    raw_price_text: Optional[str] = None
    image_url: Optional[str] = None
    created_at: datetime

    model_config = {"from_attributes": True}


# ── TrackedSite ───────────────────────────────────────────────────────────────

class TrackedSiteCreate(BaseModel):
    url: str          # plain str — HttpUrl validation is too strict for varied inputs
    name: str


class TrackedSiteRead(BaseModel):
    id: int
    user_id: int
    url: str
    name: str
    crawl_status: str
    last_crawled_at: Optional[datetime] = None
    created_at: datetime

    model_config = {"from_attributes": True}


class TrackedSiteDetail(TrackedSiteRead):
    """Extended read that includes discovered products — used on GET /sites/{id}."""
    discovered_products: List[DiscoveredProductRead] = []
