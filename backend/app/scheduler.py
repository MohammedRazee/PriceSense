"""
Scheduler — runs scrape_competitor() for every active competitor on a
configurable interval (SCRAPE_INTERVAL_MINUTES in .env).

Lifecycle:
  start_scheduler() is called from main.py's lifespan on startup.
  stop_scheduler() is called on shutdown.

The scheduler uses AsyncIOScheduler so it shares the same event loop
as FastAPI and can await async scraper calls without spawning threads.
"""

import asyncio
import logging

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.interval import IntervalTrigger

from app.core.config import get_settings
from app.db.session import SessionLocal
from app.models.competitor import Competitor
from app.services.scraper import scrape_competitor, ScrapeError

logger = logging.getLogger(__name__)
settings = get_settings()

_scheduler = AsyncIOScheduler()


async def _run_all_active_scrapes() -> None:
    """
    Fetch all active competitors from DB and scrape each one sequentially.

    Sequential (not concurrent) to avoid hammering the same hosts at once.
    If one competitor fails, the error is logged and the rest continue.
    """
    db = SessionLocal()
    try:
        active_competitors = (
            db.query(Competitor)
            .filter(Competitor.is_active == True)
            .all()
        )
        logger.info(f"Scheduler: starting run for {len(active_competitors)} active competitor(s)")

        for competitor in active_competitors:
            try:
                result = await scrape_competitor(competitor.id, db)
                logger.info(
                    f"Scheduler: scraped '{result.competitor_name}' → £{result.price:.2f}"
                )
            except ScrapeError as e:
                logger.error(f"Scheduler: failed to scrape competitor {competitor.id}: {e}")
            except Exception as e:
                logger.exception(
                    f"Scheduler: unexpected error scraping competitor {competitor.id}: {e}"
                )

    finally:
        db.close()


def start_scheduler() -> None:
    """Add the scraping job and start the scheduler. Called from lifespan."""
    interval_minutes = settings.SCRAPE_INTERVAL_MINUTES

    _scheduler.add_job(
        _run_all_active_scrapes,
        trigger=IntervalTrigger(minutes=interval_minutes),
        id="scrape_all_competitors",
        name="Scrape all active competitors",
        replace_existing=True,
        misfire_grace_time=60,  # allow 60s late execution before skipping
    )

    _scheduler.start()
    logger.info(f"Scheduler started — scraping every {interval_minutes} minute(s)")


def stop_scheduler() -> None:
    """Gracefully shut down the scheduler. Called from lifespan on teardown."""
    if _scheduler.running:
        _scheduler.shutdown(wait=False)
        logger.info("Scheduler stopped")
