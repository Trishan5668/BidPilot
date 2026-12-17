"""persist portal read-back reconciliation

Revision ID: 2a7f4c9d1e6b
Revises: 9d4e2f7a1b6c
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "2a7f4c9d1e6b"
down_revision: Union[str, None] = "9d4e2f7a1b6c"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "portal_reconciliations",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("company_id", sa.String(length=36), nullable=False),
        sa.Column("tender_id", sa.String(length=36), nullable=False),
        sa.Column("execution_id", sa.String(length=36), nullable=True),
        sa.Column("inspection_job_id", sa.String(length=36), nullable=False),
        sa.Column("intended_values_hash", sa.String(length=64), nullable=False),
        sa.Column("actual_values_hash", sa.String(length=64), nullable=False),
        sa.Column("results", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(length=40), nullable=False),
        sa.Column("blocking_mismatches", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["tender_id"], ["tenders.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["execution_id"], ["bid_executions.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["inspection_job_id"], ["automation_jobs.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_portal_reconciliations_company_tender",
        "portal_reconciliations",
        ["company_id", "tender_id"],
    )
    op.create_index(
        "ix_portal_reconciliations_status",
        "portal_reconciliations",
        ["status"],
    )


def downgrade() -> None:
    op.drop_index("ix_portal_reconciliations_status", table_name="portal_reconciliations")
    op.drop_index(
        "ix_portal_reconciliations_company_tender",
        table_name="portal_reconciliations",
    )
    op.drop_table("portal_reconciliations")
