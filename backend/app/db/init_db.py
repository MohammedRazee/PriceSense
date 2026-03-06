from app.db.session import engine, Base

# Import all models so SQLAlchemy registers them before create_all
from app.models import user, product, competitor, price_log  # noqa: F401


def init_db():
    Base.metadata.create_all(bind=engine)
