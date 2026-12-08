"""Add WhatsApp provider message IDs for duplicate protection."""
from alembic import op
import sqlalchemy as sa

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "messages",
        sa.Column("provider_message_id", sa.String(length=255), nullable=True),
    )
    op.create_index(
        "ix_messages_provider_message_id",
        "messages",
        ["provider_message_id"],
        unique=True,
    )


def downgrade():
    with op.batch_alter_table("messages") as batch_op:
        batch_op.drop_index("ix_messages_provider_message_id")
        batch_op.drop_column("provider_message_id")
