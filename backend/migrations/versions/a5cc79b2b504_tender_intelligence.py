"""tender intelligence

Revision ID: a5cc79b2b504
Revises: b5c0bb27a78b
Create Date: 2026-12-15 17:51:57.176058
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'a5cc79b2b504'
down_revision: Union[str, None] = 'b5c0bb27a78b'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    connection = op.get_bind()
    legacy_rows = {
        table: connection.execute(sa.text(f"SELECT COUNT(*) FROM {table}")).scalar_one()
        for table in ("tenders", "tender_documents", "corrigenda", "requirements")
    }
    populated_tables = [table for table, count in legacy_rows.items() if count]
    if populated_tables:
        raise RuntimeError(
            "Tender migration cannot safely assign existing unscoped records to a company. "
            "Resolve legacy rows in: " + ", ".join(populated_tables)
        )

    with op.batch_alter_table("tenders") as batch:
        batch.add_column(sa.Column("company_id", sa.String(length=36), nullable=False))
        batch.add_column(sa.Column("buyer", sa.String(length=250), nullable=True))
        batch.add_column(sa.Column("category", sa.String(length=160), nullable=True))
        batch.add_column(sa.Column("description", sa.Text(), nullable=True))
        batch.add_column(sa.Column("published_at", sa.DateTime(timezone=True), nullable=True))
        batch.add_column(sa.Column("created_by", sa.String(length=36), nullable=False))
        batch.add_column(sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False))
        batch.drop_index("ix_tenders_external_id")
        batch.create_index("ix_tenders_company_id", ["company_id"], unique=False)
        batch.create_index("ix_tenders_company_status", ["company_id", "status"], unique=False)
        batch.create_unique_constraint(
            "uq_tenders_company_external_id", ["company_id", "external_id"]
        )
        batch.create_foreign_key(
            "fk_tenders_company_id_companies",
            "companies",
            ["company_id"],
            ["id"],
            ondelete="CASCADE",
        )
        batch.create_foreign_key(
            "fk_tenders_created_by_users",
            "users",
            ["created_by"],
            ["id"],
            ondelete="RESTRICT",
        )

    with op.batch_alter_table("tender_documents") as batch:
        batch.add_column(sa.Column("content_type", sa.String(length=120), nullable=False))
        batch.add_column(sa.Column("size_bytes", sa.Integer(), nullable=False))
        batch.add_column(sa.Column("version_number", sa.Integer(), nullable=False))
        batch.add_column(sa.Column("extraction_status", sa.String(length=40), nullable=False))
        batch.add_column(sa.Column("extraction_method", sa.String(length=80), nullable=False))
        batch.add_column(sa.Column("extracted_text", sa.Text(), nullable=False))
        batch.add_column(sa.Column("source_map", sa.JSON(), nullable=False))
        batch.add_column(sa.Column("character_count", sa.Integer(), nullable=False))
        batch.add_column(sa.Column("uploaded_by", sa.String(length=36), nullable=False))
        batch.add_column(sa.Column("created_at", sa.DateTime(timezone=True), nullable=False))
        batch.create_unique_constraint(
            "uq_tender_documents_tender_sha256", ["tender_id", "sha256"]
        )
        batch.create_unique_constraint(
            "uq_tender_documents_tender_type_version",
            ["tender_id", "document_type", "version_number"],
        )
        batch.create_foreign_key(
            "fk_tender_documents_uploaded_by_users",
            "users",
            ["uploaded_by"],
            ["id"],
            ondelete="RESTRICT",
        )

    with op.batch_alter_table("corrigenda") as batch:
        batch.add_column(sa.Column("title", sa.String(length=500), nullable=False))
        batch.add_column(sa.Column("summary", sa.Text(), nullable=False))
        batch.add_column(
            sa.Column("revised_closing_at", sa.DateTime(timezone=True), nullable=True)
        )
        batch.add_column(sa.Column("source_url", sa.String(length=2048), nullable=True))
        batch.add_column(sa.Column("source_document_id", sa.String(length=36), nullable=True))
        batch.add_column(sa.Column("created_by", sa.String(length=36), nullable=False))
        batch.add_column(sa.Column("created_at", sa.DateTime(timezone=True), nullable=False))
        batch.create_index(
            "ix_corrigenda_tender_published_at",
            ["tender_id", "published_at"],
            unique=False,
        )
        batch.create_unique_constraint(
            "uq_corrigenda_tender_external_id", ["tender_id", "external_id"]
        )
        batch.create_foreign_key(
            "fk_corrigenda_created_by_users",
            "users",
            ["created_by"],
            ["id"],
            ondelete="RESTRICT",
        )
        batch.create_foreign_key(
            "fk_corrigenda_source_document_id_tender_documents",
            "tender_documents",
            ["source_document_id"],
            ["id"],
            ondelete="SET NULL",
        )


def downgrade() -> None:
    with op.batch_alter_table("corrigenda") as batch:
        batch.drop_constraint("fk_corrigenda_source_document_id_tender_documents", type_="foreignkey")
        batch.drop_constraint("fk_corrigenda_created_by_users", type_="foreignkey")
        batch.drop_constraint("uq_corrigenda_tender_external_id", type_="unique")
        batch.drop_index("ix_corrigenda_tender_published_at")
        batch.drop_column("created_at")
        batch.drop_column("created_by")
        batch.drop_column("source_document_id")
        batch.drop_column("source_url")
        batch.drop_column("revised_closing_at")
        batch.drop_column("summary")
        batch.drop_column("title")

    with op.batch_alter_table("tender_documents") as batch:
        batch.drop_constraint("fk_tender_documents_uploaded_by_users", type_="foreignkey")
        batch.drop_constraint("uq_tender_documents_tender_type_version", type_="unique")
        batch.drop_constraint("uq_tender_documents_tender_sha256", type_="unique")
        batch.drop_column("created_at")
        batch.drop_column("uploaded_by")
        batch.drop_column("character_count")
        batch.drop_column("source_map")
        batch.drop_column("extracted_text")
        batch.drop_column("extraction_method")
        batch.drop_column("extraction_status")
        batch.drop_column("version_number")
        batch.drop_column("size_bytes")
        batch.drop_column("content_type")

    with op.batch_alter_table("tenders") as batch:
        batch.drop_constraint("fk_tenders_created_by_users", type_="foreignkey")
        batch.drop_constraint("fk_tenders_company_id_companies", type_="foreignkey")
        batch.drop_constraint("uq_tenders_company_external_id", type_="unique")
        batch.drop_index("ix_tenders_company_status")
        batch.drop_index("ix_tenders_company_id")
        batch.create_index("ix_tenders_external_id", ["external_id"], unique=True)
        batch.drop_column("updated_at")
        batch.drop_column("created_by")
        batch.drop_column("published_at")
        batch.drop_column("description")
        batch.drop_column("category")
        batch.drop_column("buyer")
        batch.drop_column("company_id")
