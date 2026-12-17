"""add requirement registry and technical/commercial bid records

Revision ID: 8c2d1f4a6b7e
Revises: 6f3a1b2c4d5e
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "8c2d1f4a6b7e"
down_revision: Union[str, None] = "6f3a1b2c4d5e"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("requirements") as batch:
        batch.add_column(sa.Column("category", sa.String(length=80), nullable=False, server_default="other"))
        batch.add_column(sa.Column("title", sa.String(length=500), nullable=True))
        batch.add_column(sa.Column("clause_number", sa.String(length=120), nullable=True))
        batch.add_column(sa.Column("required_format", sa.String(length=160), nullable=True))
        batch.add_column(sa.Column("template_reference", sa.String(length=255), nullable=True))
        batch.add_column(sa.Column("required_signatory", sa.String(length=255), nullable=True))
        batch.add_column(sa.Column("related_product", sa.String(length=255), nullable=True))
        batch.add_column(sa.Column("evidence_references", sa.JSON(), nullable=False, server_default="[]"))
        batch.add_column(sa.Column("completion_status", sa.String(length=40), nullable=False, server_default="UNRESOLVED"))
        batch.add_column(sa.Column("last_analyzed_document_version", sa.String(length=64), nullable=True))
        batch.alter_column("category", server_default=None)
        batch.alter_column("evidence_references", server_default=None)
        batch.alter_column("completion_status", server_default=None)

    op.create_table(
        "technical_bids",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("company_id", sa.String(length=36), nullable=False),
        sa.Column("tender_id", sa.String(length=36), nullable=False),
        sa.Column("execution_id", sa.String(length=36), nullable=True),
        sa.Column("fields", sa.JSON(), nullable=False),
        sa.Column("readiness", sa.JSON(), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=40), nullable=False),
        sa.Column("created_by", sa.String(length=36), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["tender_id"], ["tenders.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["execution_id"], ["bid_executions.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("company_id", "tender_id", name="uq_technical_bids_company_tender"),
    )
    op.create_index("ix_technical_bids_company_tender", "technical_bids", ["company_id", "tender_id"])

    op.create_table(
        "commercial_bids",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("company_id", sa.String(length=36), nullable=False),
        sa.Column("tender_id", sa.String(length=36), nullable=False),
        sa.Column("execution_id", sa.String(length=36), nullable=True),
        sa.Column("currency", sa.String(length=12), nullable=False),
        sa.Column("items", sa.JSON(), nullable=False),
        sa.Column("totals", sa.JSON(), nullable=False),
        sa.Column("calculation_trace", sa.JSON(), nullable=False),
        sa.Column("validation_errors", sa.JSON(), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=40), nullable=False),
        sa.Column("created_by", sa.String(length=36), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["tender_id"], ["tenders.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["execution_id"], ["bid_executions.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("company_id", "tender_id", name="uq_commercial_bids_company_tender"),
    )
    op.create_index("ix_commercial_bids_company_tender", "commercial_bids", ["company_id", "tender_id"])


def downgrade() -> None:
    op.drop_index("ix_commercial_bids_company_tender", table_name="commercial_bids")
    op.drop_table("commercial_bids")
    op.drop_index("ix_technical_bids_company_tender", table_name="technical_bids")
    op.drop_table("technical_bids")
    with op.batch_alter_table("requirements") as batch:
        batch.drop_column("last_analyzed_document_version")
        batch.drop_column("completion_status")
        batch.drop_column("evidence_references")
        batch.drop_column("related_product")
        batch.drop_column("required_signatory")
        batch.drop_column("template_reference")
        batch.drop_column("required_format")
        batch.drop_column("clause_number")
        batch.drop_column("title")
        batch.drop_column("category")
