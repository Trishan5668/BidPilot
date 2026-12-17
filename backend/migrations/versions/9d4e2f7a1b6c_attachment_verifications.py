"""persist exact-slot attachment verification outcomes

Revision ID: 9d4e2f7a1b6c
Revises: 8c2d1f4a6b7e
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "9d4e2f7a1b6c"
down_revision: Union[str, None] = "8c2d1f4a6b7e"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "attachment_verifications",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("company_id", sa.String(length=36), nullable=False),
        sa.Column("tender_id", sa.String(length=36), nullable=False),
        sa.Column("document_id", sa.String(length=36), nullable=False),
        sa.Column("document_version_id", sa.String(length=36), nullable=True),
        sa.Column("automation_job_id", sa.String(length=36), nullable=False),
        sa.Column("expected_slot", sa.String(length=160), nullable=False),
        sa.Column("actual_slot", sa.String(length=160), nullable=True),
        sa.Column("filename", sa.String(length=255), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("mime_type", sa.String(length=120), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("upload_result", sa.String(length=40), nullable=False),
        sa.Column("portal_readback_result", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(length=40), nullable=False),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["tender_id"], ["tenders.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["document_id"], ["generated_documents.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["document_version_id"],
            ["generated_document_versions.id"],
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(["automation_job_id"], ["automation_jobs.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_attachment_verifications_company_tender",
        "attachment_verifications",
        ["company_id", "tender_id"],
    )
    op.create_index(
        "ix_attachment_verifications_status",
        "attachment_verifications",
        ["status"],
    )


def downgrade() -> None:
    op.drop_index("ix_attachment_verifications_status", table_name="attachment_verifications")
    op.drop_index(
        "ix_attachment_verifications_company_tender",
        table_name="attachment_verifications",
    )
    op.drop_table("attachment_verifications")
