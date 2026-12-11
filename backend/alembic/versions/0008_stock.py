"""Add ERP stock management."""
from alembic import op
import sqlalchemy as sa

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "stock_items",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("sku", sa.String(length=80), nullable=False),
        sa.Column("brand", sa.String(length=80), nullable=False),
        sa.Column("category", sa.String(length=120), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("unit", sa.String(length=40), nullable=False),
        sa.Column("cost_price", sa.Float(), nullable=False),
        sa.Column("selling_price", sa.Float(), nullable=False),
        sa.Column("in_hand_quantity", sa.Integer(), nullable=False),
        sa.Column("reserved_quantity", sa.Integer(), nullable=False),
        sa.Column("sold_quantity", sa.Integer(), nullable=False),
        sa.Column("reorder_level", sa.Integer(), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_stock_items_sku", "stock_items", ["sku"], unique=True)
    op.create_index("ix_stock_items_brand", "stock_items", ["brand"])
    op.create_index("ix_stock_items_category", "stock_items", ["category"])
    op.create_index("ix_stock_items_name", "stock_items", ["name"])
    op.create_index("ix_stock_items_active", "stock_items", ["active"])


def downgrade():
    op.drop_index("ix_stock_items_active", table_name="stock_items")
    op.drop_index("ix_stock_items_name", table_name="stock_items")
    op.drop_index("ix_stock_items_category", table_name="stock_items")
    op.drop_index("ix_stock_items_brand", table_name="stock_items")
    op.drop_index("ix_stock_items_sku", table_name="stock_items")
    op.drop_table("stock_items")
