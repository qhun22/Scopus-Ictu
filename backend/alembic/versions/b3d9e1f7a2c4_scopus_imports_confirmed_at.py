"""Add ``scopus_imports.confirmed_at``.

"Xác nhận nhập" of a staged Scopus CSV batch used to be a browser-only flag
(localStorage), so other machines and the server never saw it. The confirmation
is now stored here by ``POST /api/v1/imports/{id}/confirm`` (audited as
``SCOPUS_IMPORT_CONFIRMED``).

No backfill: batches already normalized or applied are reported as confirmed by
the API from those facts; a batch confirmed only in a browser is re-synced once by
that browser, or confirmed again by the ADMIN.

Revision ID: b3d9e1f7a2c4, revises e8b2c6a94f17.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "b3d9e1f7a2c4"
down_revision: str | None = "e8b2c6a94f17"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "scopus_imports",
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("scopus_imports", "confirmed_at")
