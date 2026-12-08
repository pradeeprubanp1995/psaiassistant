"""Associate scheduled follow-ups with enquiries."""
from alembic import op
import sqlalchemy as sa

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("followups") as batch_op:
        batch_op.add_column(sa.Column("enquiry_id", sa.Integer(), nullable=True))
        batch_op.create_foreign_key(
            "fk_followups_enquiry_id_enquiries",
            "enquiries",
            ["enquiry_id"],
            ["id"],
        )
        batch_op.create_index("ix_followups_enquiry_id", ["enquiry_id"])


def downgrade():
    with op.batch_alter_table("followups") as batch_op:
        batch_op.drop_index("ix_followups_enquiry_id")
        batch_op.drop_constraint("fk_followups_enquiry_id_enquiries", type_="foreignkey")
        batch_op.drop_column("enquiry_id")
