from datetime import datetime
from typing import List, Optional
from pydantic import BaseModel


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
    name: str
    url: Optional[str] = None   # Optional — stores without a website are valid


class TrackedSiteRead(BaseModel):
    id: int
    user_id: int
    url: Optional[str] = None   # Nullable — stores may not have a website URL
    name: str
    crawl_status: str
    last_crawled_at: Optional[datetime] = None
    discovery_status: Optional[str] = None
    last_discovered_at: Optional[datetime] = None
    pipeline_status: Optional[str] = None
    last_pipeline_at: Optional[datetime] = None
    created_at: datetime

    model_config = {"from_attributes": True}


class TrackedSiteDetail(TrackedSiteRead):
    """Extended read that includes discovered products — used on GET /sites/{id}."""
    discovered_products: List[DiscoveredProductRead] = []


# ── Pipeline status response ──────────────────────────────────────────────────

class PipelineStatusResponse(BaseModel):
    """
    Returned by GET /sites/{id}/pipeline-status.
    Gives the frontend a single polling target for all three tiers.
    """
    site_id: int
    site_name: str

    # Tier 1
    crawl_status: str
    last_crawled_at: Optional[datetime] = None
    discovered_product_count: int

    # Tier 2
    discovery_status: Optional[str] = None
    last_discovered_at: Optional[datetime] = None
    matched_product_count: int
    competitor_count: int

    # Tier 3
    scrape_triggered: bool

    # Overall
    pipeline_status: Optional[str] = None
    last_pipeline_at: Optional[datetime] = None

    model_config = {"from_attributes": True}
