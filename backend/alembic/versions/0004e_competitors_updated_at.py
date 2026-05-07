"""0004e_competitors_updated_at — fix updated_at on competitors

The competitors table has updated_at as NOT NULL with no server default,
causing IntegrityError on every insert. This migration:
  1. Makes the column nullable so inserts without a value are accepted.
  2. Adds a server_default of now() so new rows get a timestamp automatically.
  3. Backfills existing NULL rows with the current timestamp.

Revision ID: 0004e
Revises: 0004d
Create Date: 2026-05-07
"""

from alembic import op
import sqlalchemy as sa

revision = "0004e"
down_revision = "0004d"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Backfill any existing NULLs first
    op.execute("UPDATE competitors SET updated_at = now() WHERE updated_at IS NULL")

    # Add server default and make nullable
    op.alter_column(
        "competitors",
        "updated_at",
        existing_type=sa.DateTime(timezone=True),
        server_default=sa.func.now(),
        nullable=True,
    )


def downgrade() -> None:
    op.alter_column(
        "competitors",
        "updated_at",
        existing_type=sa.DateTime(timezone=True),
        server_default=None,
        nullable=False,
    )
