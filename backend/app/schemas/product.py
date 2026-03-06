from datetime import datetime
from pydantic import BaseModel


class ProductCreate(BaseModel):
    name: str
    sku: str | None = None
    description: str | None = None
    our_price: float


class ProductUpdate(BaseModel):
    name: str | None = None
    sku: str | None = None
    description: str | None = None
    our_price: float | None = None


class ProductRead(BaseModel):
    id: int
    name: str
    sku: str | None
    description: str | None
    our_price: float
    owner_id: int
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}
