from app.db.session import engine, Base

# Import all models so SQLAlchemy registers them before create_all
from app.models import user, product, competitor, price_log  # noqa: F401
from app.models import tracked_site  # noqa: F401  ← Tier 1 models


def init_db():
    Base.metadata.create_all(bind=engine)
