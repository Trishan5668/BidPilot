"""eligibility rules and product reviews

Revision ID: 3d8f6c1a2e74
Revises: a5cc79b2b504
Create Date: 2026-12-15 18:30:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "3d8f6c1a2e74"
down_revision: Union[str, None] = "a5cc79b2b504"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    connection = op.get_bind()
    existing_checks = connection.execute(
        sa.text("SELECT COUNT(*) FROM eligibility_checks")
    ).scalar_one()
    if existing_checks:
        raise RuntimeError(
            "Eligibility migration cannot assign authors to existing checks. "
            "Resolve legacy eligibility checks before applying this migration."
        )
    duplicate_product_documents = connection.execute(
        sa.text(
            "SELECT 1 FROM product_documents "
            "GROUP BY company_id, product_id, document_id HAVING COUNT(*) > 1 LIMIT 1"
        )
    ).first()
    if duplicate_product_documents:
        raise RuntimeError(
            "Eligibility migration cannot add product source uniqueness while duplicate links exist."
        )

    with op.batch_alter_table("products") as batch:
        batch.add_column(
            sa.Column(
                "review_status",
                sa.String(length=32),
                nullable=False,
                server_default="UNVERIFIED",
            )
        )
        batch.add_column(
            sa.Column(
                "reviewed_by",
                sa.String(length=36),
                nullable=True,
            )
        )
        batch.add_column(sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True))
        batch.add_column(sa.Column("review_note", sa.Text(), nullable=True))
        batch.add_column(sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True))
        batch.create_foreign_key(
            "fk_products_reviewed_by_users",
            "users",
            ["reviewed_by"],
            ["id"],
            ondelete="SET NULL",
        )
        batch.alter_column("review_status", server_default=None)

    op.execute(
        sa.text("UPDATE products SET updated_at = created_at WHERE updated_at IS NULL")
    )
    with op.batch_alter_table("products") as batch:
        batch.alter_column("updated_at", existing_type=sa.DateTime(timezone=True), nullable=False)

    with op.batch_alter_table("product_documents") as batch:
        batch.create_unique_constraint(
            "uq_product_documents_company_product_document",
            ["company_id", "product_id", "document_id"],
        )

    with op.batch_alter_table("requirements") as batch:
        batch.add_column(
            sa.Column("is_mandatory", sa.Boolean(), nullable=False, server_default=sa.true())
        )
        batch.add_column(sa.Column("evaluation_rule", sa.JSON(), nullable=True))
        batch.alter_column("is_mandatory", server_default=None)

    with op.batch_alter_table("eligibility_checks") as batch:
        batch.add_column(sa.Column("created_by", sa.String(length=36), nullable=False))
        batch.create_foreign_key(
            "fk_eligibility_checks_created_by_users",
            "users",
            ["created_by"],
            ["id"],
            ondelete="RESTRICT",
        )


def downgrade() -> None:
    with op.batch_alter_table("eligibility_checks") as batch:
        batch.drop_constraint("fk_eligibility_checks_created_by_users", type_="foreignkey")
        batch.drop_column("created_by")

    with op.batch_alter_table("requirements") as batch:
        batch.drop_column("evaluation_rule")
        batch.drop_column("is_mandatory")

    with op.batch_alter_table("product_documents") as batch:
        batch.drop_constraint(
            "uq_product_documents_company_product_document",
            type_="unique",
        )

    with op.batch_alter_table("products") as batch:
        batch.drop_constraint("fk_products_reviewed_by_users", type_="foreignkey")
        batch.drop_column("updated_at")
        batch.drop_column("review_note")
        batch.drop_column("reviewed_at")
        batch.drop_column("reviewed_by")
        batch.drop_column("review_status")
