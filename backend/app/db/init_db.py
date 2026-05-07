from alembic.config import Config
from alembic import command
import os


def init_db() -> None:
    """
    Run all pending Alembic migrations on startup.
    Safe to call on every container start — Alembic is idempotent.
    Replaces the old Base.metadata.create_all() call.
    """
    # alembic.ini lives at /app/alembic.ini inside the container (same dir as this runs from)
    alembic_cfg = Config(os.path.join(os.path.dirname(__file__), "..", "..", "alembic.ini"))
    alembic_cfg.set_main_option(
        "script_location",
        os.path.join(os.path.dirname(__file__), "..", "..", "alembic"),
    )
    command.upgrade(alembic_cfg, "head")
