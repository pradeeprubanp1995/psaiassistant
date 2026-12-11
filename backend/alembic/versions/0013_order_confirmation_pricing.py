"""Add order confirmation pricing and free items."""
from alembic import op
import sqlalchemy as sa

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "orders",
        sa.Column("subtotal", sa.Float(), nullable=False, server_default="0"),
    )
    op.add_column(
        "orders",
        sa.Column("profit_mode", sa.String(length=20), nullable=False, server_default=""),
    )
    op.add_column(
        "orders",
        sa.Column("profit_value", sa.Float(), nullable=False, server_default="0"),
    )
    op.add_column(
        "orders",
        sa.Column("profit_amount", sa.Float(), nullable=False, server_default="0"),
    )
    op.add_column(
        "orders",
        sa.Column("final_total", sa.Float(), nullable=False, server_default="0"),
    )
    op.add_column(
        "order_items",
        sa.Column("cost_price", sa.Float(), nullable=False, server_default="0"),
    )
    op.create_table(
        "order_free_items",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "order_id",
            sa.Integer(),
            sa.ForeignKey("orders.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "stock_item_id",
            sa.Integer(),
            sa.ForeignKey("stock_items.id"),
            nullable=False,
        ),
        sa.Column("sku", sa.String(length=80), nullable=False),
        sa.Column("brand", sa.String(length=80), nullable=False),
        sa.Column("category", sa.String(length=120), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("unit", sa.String(length=40), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("cost_price", sa.Float(), nullable=False),
    )
    op.create_index(
        "ix_order_free_items_order_id",
        "order_free_items",
        ["order_id"],
    )
    op.create_index(
        "ix_order_free_items_stock_item_id",
        "order_free_items",
        ["stock_item_id"],
    )


def downgrade():
    op.drop_index(
        "ix_order_free_items_stock_item_id",
        table_name="order_free_items",
    )
    op.drop_index("ix_order_free_items_order_id", table_name="order_free_items")
    op.drop_table("order_free_items")
    op.drop_column("order_items", "cost_price")
    op.drop_column("orders", "final_total")
    op.drop_column("orders", "profit_amount")
    op.drop_column("orders", "profit_value")
    op.drop_column("orders", "profit_mode")
    op.drop_column("orders", "subtotal")
