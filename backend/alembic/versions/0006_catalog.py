"""Add product and service catalog data."""
from alembic import op
import sqlalchemy as sa

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "catalog_items",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("price", sa.Float(), nullable=True),
        sa.Column("stock_quantity", sa.Integer(), nullable=True),
        sa.Column("stock_unit", sa.String(length=40), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column(
            "source_document_id",
            sa.Integer(),
            sa.ForeignKey("documents.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_catalog_items_kind", "catalog_items", ["kind"])
    op.create_index("ix_catalog_items_name", "catalog_items", ["name"])
    op.create_index("ix_catalog_items_active", "catalog_items", ["active"])
    op.create_index(
        "ix_catalog_items_source_document_id",
        "catalog_items",
        ["source_document_id"],
    )

    op.create_table(
        "catalog_selections",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "catalog_item_id",
            sa.Integer(),
            sa.ForeignKey("catalog_items.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("note", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint(
            "user_id",
            "catalog_item_id",
            name="uq_catalog_selection_user_item",
        ),
    )
    op.create_index(
        "ix_catalog_selections_user_id",
        "catalog_selections",
        ["user_id"],
    )
    op.create_index(
        "ix_catalog_selections_catalog_item_id",
        "catalog_selections",
        ["catalog_item_id"],
    )
    op.create_index(
        "ix_catalog_selections_status",
        "catalog_selections",
        ["status"],
    )


def downgrade():
    op.drop_index("ix_catalog_selections_status", table_name="catalog_selections")
    op.drop_index(
        "ix_catalog_selections_catalog_item_id",
        table_name="catalog_selections",
    )
    op.drop_index("ix_catalog_selections_user_id", table_name="catalog_selections")
    op.drop_table("catalog_selections")
    op.drop_index(
        "ix_catalog_items_source_document_id",
        table_name="catalog_items",
    )
    op.drop_index("ix_catalog_items_active", table_name="catalog_items")
    op.drop_index("ix_catalog_items_name", table_name="catalog_items")
    op.drop_index("ix_catalog_items_kind", table_name="catalog_items")
    op.drop_table("catalog_items")
