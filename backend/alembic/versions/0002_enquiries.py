"""Add enquiry tracking and associate messages with enquiries."""
from alembic import op
import sqlalchemy as sa

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "enquiries",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("customer_id", sa.Integer(), sa.ForeignKey("customers.id"), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("assigned_to", sa.String(length=120), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("last_message_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_enquiries_customer_id", "enquiries", ["customer_id"])
    op.create_index("ix_enquiries_status", "enquiries", ["status"])
    op.add_column("messages", sa.Column("enquiry_id", sa.Integer(), nullable=True))

    bind = op.get_bind()
    message_groups = bind.execute(sa.text(
        "SELECT customer_id, MIN(created_at), MAX(created_at) "
        "FROM messages GROUP BY customer_id"
    )).fetchall()
    for customer_id, first_message_at, last_message_at in message_groups:
        bind.execute(sa.text(
            "INSERT INTO enquiries "
            "(customer_id, status, assigned_to, created_at, updated_at, last_message_at) "
            "VALUES (:customer_id, 'open', '', :created_at, :updated_at, :last_message_at)"
        ), {
            "customer_id": customer_id,
            "created_at": first_message_at,
            "updated_at": last_message_at,
            "last_message_at": last_message_at,
        })
        enquiry_id = bind.execute(sa.text(
            "SELECT id FROM enquiries WHERE customer_id = :customer_id"
        ), {"customer_id": customer_id}).scalar_one()
        bind.execute(sa.text(
            "UPDATE messages SET enquiry_id = :enquiry_id WHERE customer_id = :customer_id"
        ), {"enquiry_id": enquiry_id, "customer_id": customer_id})

    with op.batch_alter_table("messages") as batch_op:
        batch_op.alter_column("enquiry_id", existing_type=sa.Integer(), nullable=False)
        batch_op.create_foreign_key(
            "fk_messages_enquiry_id_enquiries", "enquiries", ["enquiry_id"], ["id"]
        )
        batch_op.create_index("ix_messages_enquiry_id", ["enquiry_id"])


def downgrade():
    with op.batch_alter_table("messages") as batch_op:
        batch_op.drop_index("ix_messages_enquiry_id")
        batch_op.drop_constraint("fk_messages_enquiry_id_enquiries", type_="foreignkey")
        batch_op.drop_column("enquiry_id")
    op.drop_index("ix_enquiries_status", table_name="enquiries")
    op.drop_index("ix_enquiries_customer_id", table_name="enquiries")
    op.drop_table("enquiries")
