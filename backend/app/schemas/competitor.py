from datetime import datetime
from pydantic import BaseModel, HttpUrl


class CompetitorCreate(BaseModel):
    name: str
    url: HttpUrl
    product_id: int


class CompetitorUpdate(BaseModel):
    name: str | None = None
    url: HttpUrl | None = None
    is_active: bool | None = None


class CompetitorRead(BaseModel):
    id: int
    name: str
    url: str
    last_price: float | None
    is_active: bool
    last_scraped_at: datetime | None
    product_id: int
    created_at: datetime

    model_config = {"from_attributes": True}
