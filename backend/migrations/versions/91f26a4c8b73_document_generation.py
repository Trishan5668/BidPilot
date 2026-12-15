"""document generation and review workflow

Revision ID: 91f26a4c8b73
Revises: 3d8f6c1a2e74
Create Date: 2026-12-15 19:10:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "91f26a4c8b73"
down_revision: Union[str, None] = "3d8f6c1a2e74"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    connection = op.get_bind()
    existing_documents = connection.execute(
        sa.text("SELECT COUNT(*) FROM generated_documents")
    ).scalar_one()
    if existing_documents:
        raise RuntimeError(
            "Document generation migration cannot safely infer metadata for existing generated documents. "
            "Export or resolve these records before applying this migration."
        )

    with op.batch_alter_table("generated_documents") as batch:
        batch.add_column(sa.Column("title", sa.String(length=200), nullable=False))
        batch.add_column(sa.Column("document_kind", sa.String(length=80), nullable=False))
        batch.add_column(sa.Column("sections", sa.JSON(), nullable=False))
        batch.add_column(sa.Column("source_snapshot", sa.JSON(), nullable=False))
        batch.add_column(sa.Column("content_hash", sa.String(length=64), nullable=False))
        batch.add_column(sa.Column("current_version", sa.Integer(), nullable=False))
        batch.add_column(sa.Column("reviewed_by", sa.String(length=36), nullable=True))
        batch.add_column(sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True))
        batch.add_column(sa.Column("review_note", sa.Text(), nullable=True))
        batch.add_column(sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True))
        batch.create_index("ix_generated_documents_status", ["status"], unique=False)
        batch.create_foreign_key(
            "fk_generated_documents_reviewed_by_users",
            "users",
            ["reviewed_by"],
            ["id"],
            ondelete="SET NULL",
        )
    op.execute(
        sa.text(
            "UPDATE generated_documents SET updated_at = created_at "
            "WHERE updated_at IS NULL"
        )
    )
    with op.batch_alter_table("generated_documents") as batch:
        batch.alter_column(
            "updated_at",
            existing_type=sa.DateTime(timezone=True),
            nullable=False,
        )

    op.create_table(
        "generated_document_versions",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("company_id", sa.String(length=36), nullable=False),
        sa.Column("generated_document_id", sa.String(length=36), nullable=False),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column("storage_key", sa.String(length=512), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("sections", sa.JSON(), nullable=False),
        sa.Column("source_snapshot", sa.JSON(), nullable=False),
        sa.Column("created_by", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["company_id"], ["companies.id"], ondelete="CASCADE",
            name="fk_generated_document_versions_company_id_companies",
        ),
        sa.ForeignKeyConstraint(
            ["generated_document_id"], ["generated_documents.id"], ondelete="CASCADE",
            name="fk_generated_document_versions_generated_document_id_generated_documents",
        ),
        sa.ForeignKeyConstraint(
            ["created_by"], ["users.id"], ondelete="RESTRICT",
            name="fk_generated_document_versions_created_by_users",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "company_id",
            "generated_document_id",
            "version_number",
            name="uq_generated_document_versions_company_document_version",
        ),
    )
    op.create_index(
        "ix_generated_document_versions_company_id",
        "generated_document_versions",
        ["company_id"],
        unique=False,
    )
    op.create_index(
        "ix_generated_document_versions_generated_document_id",
        "generated_document_versions",
        ["generated_document_id"],
        unique=False,
    )

    with op.batch_alter_table("approvals") as batch:
        batch.add_column(sa.Column("reviewed_by", sa.String(length=36), nullable=True))
        batch.add_column(sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True))
        batch.add_column(sa.Column("review_note", sa.Text(), nullable=True))
        batch.create_foreign_key(
            "fk_approvals_reviewed_by_users",
            "users",
            ["reviewed_by"],
            ["id"],
            ondelete="SET NULL",
        )


def downgrade() -> None:
    with op.batch_alter_table("approvals") as batch:
        batch.drop_constraint("fk_approvals_reviewed_by_users", type_="foreignkey")
        batch.drop_column("review_note")
        batch.drop_column("reviewed_at")
        batch.drop_column("reviewed_by")

    op.drop_index(
        "ix_generated_document_versions_generated_document_id",
        table_name="generated_document_versions",
    )
    op.drop_index(
        "ix_generated_document_versions_company_id",
        table_name="generated_document_versions",
    )
    op.drop_table("generated_document_versions")

    with op.batch_alter_table("generated_documents") as batch:
        batch.drop_constraint("fk_generated_documents_reviewed_by_users", type_="foreignkey")
        batch.drop_index("ix_generated_documents_status")
        batch.drop_column("updated_at")
        batch.drop_column("review_note")
        batch.drop_column("reviewed_at")
        batch.drop_column("reviewed_by")
        batch.drop_column("current_version")
        batch.drop_column("content_hash")
        batch.drop_column("source_snapshot")
        batch.drop_column("sections")
        batch.drop_column("document_kind")
        batch.drop_column("title")
