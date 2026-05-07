from datetime import datetime
from typing import Optional
from pydantic import BaseModel
from app.schemas.tag import TagRead


class ProductCreate(BaseModel):
    name: str
    sku: Optional[str] = None
    description: Optional[str] = None
    our_price: float
    site_id: Optional[int] = None      # Links product to a store
    category: Optional[str] = None     # Optional category for manual grouping


class ProductUpdate(BaseModel):
    name: Optional[str] = None
    sku: Optional[str] = None
    description: Optional[str] = None
    our_price: Optional[float] = None
    category: Optional[str] = None


class ProductRead(BaseModel):
    id: int
    name: str
    sku: Optional[str] = None
    description: Optional[str] = None
    our_price: float
    owner_id: int
    site_id: Optional[int] = None
    tags: list[TagRead] = []
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}
