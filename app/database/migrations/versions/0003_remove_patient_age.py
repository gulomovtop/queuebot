"""remove patient age: only the patient name is collected

Revision ID: 0003
Revises: 0002
"""
import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint("ck_ticket_age", "queue_tickets", type_="check")
    op.drop_column("queue_tickets", "patient_age")


def downgrade() -> None:
    # Age is not recoverable; restored rows get 0 so the NOT NULL column can be recreated.
    op.add_column("queue_tickets", sa.Column("patient_age", sa.SmallInteger(), nullable=False, server_default="0"))
    op.alter_column("queue_tickets", "patient_age", server_default=None)
    op.create_check_constraint("ck_ticket_age", "queue_tickets", "patient_age BETWEEN 0 AND 120")
