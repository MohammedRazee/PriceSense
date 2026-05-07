from sqlalchemy import Column, Integer, String, Boolean, Float, DateTime, ForeignKey
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from app.db.session import Base


class Competitor(Base):
    __tablename__ = "competitors"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String, nullable=False)
    url = Column(String, nullable=False)

    # Scraping strategy (Option C):
    # - site_key: set this for known platforms (e.g. "amazon", "flipkart")
    #   The scraper will use the matching site module.
    # - css_selector: fallback for unknown sites. The scraper will use
    #   BeautifulSoup to find the first element matching this selector.
    # At least one must be set for scraping to work. site_key takes priority.
    site_key = Column(String, nullable=True)        # e.g. "amazon", "flipkart"
    css_selector = Column(String, nullable=True)    # e.g. ".price", "#priceblock_ourprice"

    last_price = Column(Float, nullable=True)
    is_active = Column(Boolean, default=True)
    last_scraped_at = Column(DateTime(timezone=True), nullable=True)

    product_id = Column(Integer, ForeignKey("products.id", ondelete="CASCADE"), nullable=False)

    product = relationship("Product", back_populates="competitors")
    price_logs = relationship("PriceLog", back_populates="competitor", cascade="all, delete-orphan")

    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=True,
    )
