from pydantic import BaseModel, HttpUrl
from typing import Optional
from datetime import datetime


class CompetitorBase(BaseModel):
    name: str
    url: str
    site_key: Optional[str] = None
    css_selector: Optional[str] = None
    is_active: bool = True


class CompetitorCreate(CompetitorBase):
    product_id: int


class CompetitorUpdate(BaseModel):
    name: Optional[str] = None
    url: Optional[str] = None
    site_key: Optional[str] = None
    css_selector: Optional[str] = None
    is_active: Optional[bool] = None


class CompetitorRead(CompetitorBase):
    id: int
    product_id: int
    last_price: Optional[float] = None
    last_scraped_at: Optional[datetime] = None
    created_at: datetime

    model_config = {"from_attributes": True}
