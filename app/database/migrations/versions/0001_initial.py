"""initial schema

Revision ID: 0001
Revises:
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("telegram_id", sa.BigInteger(), nullable=False),
        sa.Column("username", sa.String(64)),
        sa.Column("first_name", sa.String(128)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("telegram_id"),
    )
    op.create_table(
        "daily_queues",
        sa.Column("queue_date", sa.Date(), primary_key=True),
        sa.Column("next_number", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("version", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("is_open", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_table(
        "queue_tickets",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("created_by_user_id", sa.BigInteger(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("patient_name", sa.String(100), nullable=False),
        sa.Column("patient_age", sa.SmallInteger(), nullable=False),
        sa.Column("queue_date", sa.Date(), sa.ForeignKey("daily_queues.queue_date"), nullable=False),
        sa.Column("queue_number", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("cancel_reason", sa.String(16)),
        sa.Column("creation_request_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("called_at", sa.DateTime(timezone=True)),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("queue_date", "queue_number", name="uq_ticket_date_number"),
        sa.UniqueConstraint("creation_request_id", name="uq_ticket_creation_request_id"),
        sa.CheckConstraint("patient_age BETWEEN 0 AND 120", name="ck_ticket_age"),
        sa.CheckConstraint(
            "status IN ('waiting', 'called', 'completed', 'cancelled')", name="ck_ticket_status"
        ),
        sa.CheckConstraint(
            "cancel_reason IS NULL OR cancel_reason IN ('absent', 'day_closed')",
            name="ck_ticket_cancel_reason",
        ),
    )
    op.create_index("ix_ticket_creator_date", "queue_tickets", ["created_by_user_id", "queue_date"])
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
    op.create_table(
        "broadcasts",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("audience", sa.String(16), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("recipient_count", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("audience IN ('all', 'today')", name="ck_broadcast_audience"),
    )
    op.create_table(
        "outbox_messages",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("event_key", sa.String(128), nullable=False),
        sa.Column("recipient_telegram_id", sa.BigInteger(), nullable=False),
        sa.Column("message_type", sa.String(32), nullable=False),
        sa.Column("payload", postgresql.JSONB(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending"),
        sa.Column("attempt_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("last_error", sa.Text()),
        sa.Column("broadcast_id", sa.BigInteger(), sa.ForeignKey("broadcasts.id")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("sent_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("event_key", name="uq_outbox_event_key"),
        sa.CheckConstraint("status IN ('pending', 'sent', 'failed')", name="ck_outbox_status"),
    )
    op.create_index("ix_outbox_status_next_attempt", "outbox_messages", ["status", "next_attempt_at"])
    op.create_index("ix_outbox_broadcast", "outbox_messages", ["broadcast_id"])


def downgrade() -> None:
    op.drop_table("outbox_messages")
    op.drop_table("broadcasts")
    op.drop_table("queue_tickets")
    op.drop_table("daily_queues")
    op.drop_table("users")
