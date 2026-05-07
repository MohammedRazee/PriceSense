import os
from logging.config import fileConfig

from sqlalchemy import engine_from_config, pool
from alembic import context

# ── Load Alembic config ───────────────────────────────────────────────────────
config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# ── Import all models so Alembic can detect schema changes ────────────────────
# Every model file must be imported here. Add new model imports as they are created.
from app.db.session import Base  # noqa: F401 — registers DeclarativeBase
from app.models import user, product, competitor, price_log  # noqa: F401
from app.models import tracked_site  # noqa: F401

target_metadata = Base.metadata

# ── Override sqlalchemy.url with DATABASE_URL from environment ────────────────
# This means alembic.ini does NOT need a hardcoded connection string.
# The same DATABASE_URL used by the app is used by Alembic.
def get_url() -> str:
    url = os.environ.get("DATABASE_URL")
    if not url:
        # Fallback: build from individual vars (matches docker-compose environment block)
        user_ = os.environ["POSTGRES_USER"]
        password = os.environ["POSTGRES_PASSWORD"]
        db = os.environ["POSTGRES_DB"]
        url = f"postgresql://{user_}:{password}@db:5432/{db}"
    return url


def run_migrations_offline() -> None:
    """
    Run migrations without a live DB connection.
    Used when generating SQL scripts rather than applying them directly.
    """
    url = get_url()
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """
    Run migrations against a live DB connection.
    This is the path taken on container startup.
    """
    configuration = config.get_section(config.config_ini_section, {})
    configuration["sqlalchemy.url"] = get_url()

    connectable = engine_from_config(
        configuration,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
