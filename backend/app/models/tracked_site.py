from sqlalchemy import Column, Integer, String, Float, DateTime, ForeignKey
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from app.db.session import Base


class TrackedSite(Base):
    __tablename__ = "tracked_sites"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    url = Column(String, nullable=False)
    name = Column(String, nullable=False)

    # Tier 1 crawl status
    # "pending" → "crawling" → "done" / "failed"
    crawl_status = Column(String, default="pending", nullable=False)
    last_crawled_at = Column(DateTime(timezone=True), nullable=True)

    # Tier 2 discovery status
    # None → "running" → "done" / "failed"
    discovery_status = Column(String, nullable=True)
    last_discovered_at = Column(DateTime(timezone=True), nullable=True)

    # Full pipeline status (T1 → T2 → T3 trigger)
    # None → "running" → "done" / "failed"
    pipeline_status = Column(String, nullable=True)
    last_pipeline_at = Column(DateTime(timezone=True), nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now())

    discovered_products = relationship(
        "DiscoveredProduct",
        back_populates="site",
        cascade="all, delete-orphan",
    )

    # Products promoted from this site's crawl or Shopify sync.
    # Products are NOT deleted when the site is deleted (SET NULL on site_id FK).
    products = relationship(
        "Product",
        back_populates="site",
        cascade="none",
    )


class DiscoveredProduct(Base):
    __tablename__ = "discovered_products"

    id = Column(Integer, primary_key=True, index=True)
    site_id = Column(Integer, ForeignKey("tracked_sites.id", ondelete="CASCADE"), nullable=False)

    name = Column(String, nullable=False)
    url = Column(String, nullable=False)
    price = Column(Float, nullable=True)
    raw_price_text = Column(String, nullable=True)
    image_url = Column(String, nullable=True)
    # Pipe-separated breadcrumb category names, e.g. "Bathroom|Showers|Shower Trays"
    # Set by site_crawler.py during T1. Read by pipeline.py on promotion to Product.
    tags_raw = Column(String, nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now())

    site = relationship("TrackedSite", back_populates="discovered_products")
