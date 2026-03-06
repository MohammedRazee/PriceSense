from datetime import datetime
from pydantic import BaseModel


class PriceLogRead(BaseModel):
    id: int
    price: float
    currency: str
    scraped_at: datetime
    competitor_id: int

    model_config = {"from_attributes": True}
