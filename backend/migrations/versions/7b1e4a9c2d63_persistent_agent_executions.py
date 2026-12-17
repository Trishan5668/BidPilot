"""persist resumable Gemini chat agent executions

Revision ID: 7b1e4a9c2d63
Revises: 5d2c1f8a7b34
Create Date: 2026-12-17 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "7b1e4a9c2d63"
down_revision: str | None = "5d2c1f8a7b34"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "agent_executions",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("company_id", sa.String(length=36), nullable=False),
        sa.Column("conversation_id", sa.String(length=36), nullable=False),
        sa.Column("created_by", sa.String(length=36), nullable=False),
        sa.Column("user_message_id", sa.String(length=36), nullable=False),
        sa.Column("ai_usage_record_id", sa.String(length=36), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("plan", sa.JSON(), nullable=False),
        sa.Column("checkpoint", sa.JSON(), nullable=False),
        sa.Column("pending_question", sa.JSON(), nullable=True),
        sa.Column("pause_requested", sa.Boolean(), nullable=False),
        sa.Column("cancel_requested", sa.Boolean(), nullable=False),
        sa.Column("attempt_count", sa.Integer(), nullable=False),
        sa.Column("tool_call_count", sa.Integer(), nullable=False),
        sa.Column("input_tokens", sa.Integer(), nullable=False),
        sa.Column("output_tokens", sa.Integer(), nullable=False),
        sa.Column("error_code", sa.String(length=80), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("heartbeat_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("paused_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["conversation_id"], ["conversations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["ai_usage_record_id"], ["ai_usage_records.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["user_message_id"], ["conversation_messages.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_agent_executions_company_id", "agent_executions", ["company_id"])
    op.create_index("ix_agent_executions_conversation_id", "agent_executions", ["conversation_id"])
    op.create_index("ix_agent_executions_status", "agent_executions", ["status"])
    op.create_index(
        "ix_agent_executions_company_status", "agent_executions", ["company_id", "status"]
    )
    op.create_index(
        "ix_agent_executions_conversation_created",
        "agent_executions",
        ["conversation_id", "created_at"],
    )

    op.create_table(
        "agent_execution_events",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("company_id", sa.String(length=36), nullable=False),
        sa.Column("execution_id", sa.String(length=36), nullable=False),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=80), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("detail", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["execution_id"], ["agent_executions.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("execution_id", "sequence", name="uq_agent_execution_events_sequence"),
    )
    op.create_index(
        "ix_agent_execution_events_company_id", "agent_execution_events", ["company_id"]
    )
    op.create_index(
        "ix_agent_execution_events_execution_id", "agent_execution_events", ["execution_id"]
    )
    op.create_index(
        "ix_agent_execution_events_execution_sequence",
        "agent_execution_events",
        ["execution_id", "sequence"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_agent_execution_events_execution_sequence", table_name="agent_execution_events"
    )
    op.drop_index("ix_agent_execution_events_execution_id", table_name="agent_execution_events")
    op.drop_index("ix_agent_execution_events_company_id", table_name="agent_execution_events")
    op.drop_table("agent_execution_events")
    op.drop_index("ix_agent_executions_conversation_created", table_name="agent_executions")
    op.drop_index("ix_agent_executions_company_status", table_name="agent_executions")
    op.drop_index("ix_agent_executions_status", table_name="agent_executions")
    op.drop_index("ix_agent_executions_conversation_id", table_name="agent_executions")
    op.drop_index("ix_agent_executions_company_id", table_name="agent_executions")
    op.drop_table("agent_executions")
