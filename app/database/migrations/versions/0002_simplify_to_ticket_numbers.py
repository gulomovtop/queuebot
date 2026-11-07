"""drop physical-queue state: tickets are just numbers

Revision ID: 0002
Revises: 0001
"""
import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Only broadcast deliveries remain; called / day_closed notifications no longer exist.
    op.execute("DELETE FROM outbox_messages WHERE message_type <> 'broadcast'")

    op.drop_index("uq_ticket_one_called_per_date", table_name="queue_tickets")
    op.drop_index("ix_ticket_date_status_number", table_name="queue_tickets")
    op.drop_constraint("ck_ticket_status", "queue_tickets", type_="check")
    op.drop_constraint("ck_ticket_cancel_reason", "queue_tickets", type_="check")
    op.drop_column("queue_tickets", "status")
    op.drop_column("queue_tickets", "cancel_reason")
    op.drop_column("queue_tickets", "called_at")
    op.drop_column("queue_tickets", "completed_at")

    op.drop_column("daily_queues", "version")
    op.drop_column("daily_queues", "is_open")


def downgrade() -> None:
    op.add_column("daily_queues", sa.Column("is_open", sa.Boolean(), nullable=False, server_default=sa.text("true")))
    op.add_column("daily_queues", sa.Column("version", sa.BigInteger(), nullable=False, server_default="0"))

    op.add_column("queue_tickets", sa.Column("completed_at", sa.DateTime(timezone=True)))
    op.add_column("queue_tickets", sa.Column("called_at", sa.DateTime(timezone=True)))
    op.add_column("queue_tickets", sa.Column("cancel_reason", sa.String(16)))
    op.add_column("queue_tickets", sa.Column("status", sa.String(16), nullable=False, server_default="waiting"))
    op.create_check_constraint(
        "ck_ticket_status", "queue_tickets", "status IN ('waiting', 'called', 'completed', 'cancelled')"
    )
    op.create_check_constraint(
        "ck_ticket_cancel_reason", "queue_tickets", "cancel_reason IS NULL OR cancel_reason IN ('absent', 'day_closed')"
    )
    op.create_index(
        "ix_ticket_date_status_number", "queue_tickets", ["queue_date", "status", "queue_number"]
    )
    op.create_index(
        "uq_ticket_one_called_per_date",
        "queue_tickets",
        ["queue_date"],
        unique=True,
        postgresql_where=sa.text("status = 'called'"),
    )
