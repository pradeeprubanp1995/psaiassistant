"""Add admin-managed stock brands and categories."""
from datetime import datetime

from alembic import op
import sqlalchemy as sa

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "stock_brands",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_stock_brands_name", "stock_brands", ["name"], unique=True)
    op.create_index("ix_stock_brands_active", "stock_brands", ["active"])

    op.create_table(
        "stock_categories",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index(
        "ix_stock_categories_name",
        "stock_categories",
        ["name"],
        unique=True,
    )
    op.create_index("ix_stock_categories_active", "stock_categories", ["active"])

    now = datetime.now()
    op.bulk_insert(
        sa.table(
            "stock_brands",
            sa.column("name", sa.String()),
            sa.column("active", sa.Boolean()),
            sa.column("created_at", sa.DateTime()),
        ),
        [
            {"name": name, "active": True, "created_at": now}
            for name in ("Jaquar", "KEI", "Hi-Fi", "Test Brand")
        ],
    )
    op.bulk_insert(
        sa.table(
            "stock_categories",
            sa.column("name", sa.String()),
            sa.column("active", sa.Boolean()),
            sa.column("created_at", sa.DateTime()),
        ),
        [
            {"name": name, "active": True, "created_at": now}
            for name in ("Fans", "LED Lights", "Switches", "Wires", "Accessories")
        ],
    )


def downgrade():
    op.drop_index("ix_stock_categories_active", table_name="stock_categories")
    op.drop_index("ix_stock_categories_name", table_name="stock_categories")
    op.drop_table("stock_categories")
    op.drop_index("ix_stock_brands_active", table_name="stock_brands")
    op.drop_index("ix_stock_brands_name", table_name="stock_brands")
    op.drop_table("stock_brands")
