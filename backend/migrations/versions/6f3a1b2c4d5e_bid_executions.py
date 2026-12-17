"""add persistent bid execution state

Revision ID: 6f3a1b2c4d5e
Revises: ead57f8f97d3
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "6f3a1b2c4d5e"
down_revision: Union[str, None] = "ead57f8f97d3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "bid_executions",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("company_id", sa.String(length=36), nullable=False),
        sa.Column("tender_id", sa.String(length=36), nullable=False),
        sa.Column("created_by", sa.String(length=36), nullable=False),
        sa.Column("stage", sa.String(length=80), nullable=False),
        sa.Column("previous_stage", sa.String(length=80), nullable=True),
        sa.Column("current_operation", sa.String(length=160), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("package_sha256", sa.String(length=64), nullable=True),
        sa.Column("package_version", sa.String(length=80), nullable=True),
        sa.Column("technical_bid_hash", sa.String(length=64), nullable=True),
        sa.Column("commercial_bid_hash", sa.String(length=64), nullable=True),
        sa.Column("attachment_manifest_hash", sa.String(length=64), nullable=True),
        sa.Column("portal_snapshot_sha256", sa.String(length=64), nullable=True),
        sa.Column("checkpoints", sa.JSON(), nullable=False),
        sa.Column("error_code", sa.String(length=80), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("retry_count", sa.Integer(), nullable=False),
        sa.Column("paused_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["tender_id"], ["tenders.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_bid_executions_company_tender",
        "bid_executions",
        ["company_id", "tender_id"],
        unique=False,
    )
    op.create_index("ix_bid_executions_stage", "bid_executions", ["stage"], unique=False)
    op.create_index(
        "ix_bid_executions_company_id",
        "bid_executions",
        ["company_id"],
        unique=False,
    )
    op.create_index(
        "ix_bid_executions_tender_id",
        "bid_executions",
        ["tender_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_bid_executions_tender_id", table_name="bid_executions")
    op.drop_index("ix_bid_executions_company_id", table_name="bid_executions")
    op.drop_index("ix_bid_executions_stage", table_name="bid_executions")
    op.drop_index("ix_bid_executions_company_tender", table_name="bid_executions")
    op.drop_table("bid_executions")
