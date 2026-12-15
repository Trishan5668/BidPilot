"""agent and guided participation workflow metadata

Revision ID: 4ad7e2c19f50
Revises: 91f26a4c8b73
Create Date: 2026-12-16 10:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "4ad7e2c19f50"
down_revision: Union[str, None] = "91f26a4c8b73"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    connection = op.get_bind()
    existing_participations = connection.execute(
        sa.text("SELECT COUNT(*) FROM participations")
    ).scalar_one()
    if existing_participations:
        raise RuntimeError(
            "Guided participation migration cannot safely infer ownership, evidence, and checklist "
            "metadata for existing participation records. Export or resolve these records before "
            "applying this migration."
        )

    with op.batch_alter_table("agent_devices") as batch:
        batch.add_column(sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True))

    with op.batch_alter_table("automation_jobs") as batch:
        batch.add_column(sa.Column("device_id", sa.String(length=36), nullable=True))
        batch.add_column(sa.Column("payload", sa.JSON(), nullable=True))
        batch.add_column(sa.Column("result", sa.JSON(), nullable=True))
        batch.add_column(sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True))
        batch.add_column(sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True))
        batch.create_foreign_key(
            "fk_automation_jobs_device_id_agent_devices",
            "agent_devices",
            ["device_id"],
            ["id"],
            ondelete="SET NULL",
        )
        batch.create_index("ix_automation_jobs_device_id", ["device_id"], unique=False)

    op.execute(sa.text("UPDATE automation_jobs SET payload = '{}' WHERE payload IS NULL"))
    op.execute(
        sa.text("UPDATE automation_jobs SET updated_at = created_at WHERE updated_at IS NULL")
    )
    with op.batch_alter_table("automation_jobs") as batch:
        batch.alter_column(
            "payload",
            existing_type=sa.JSON(),
            nullable=False,
        )
        batch.alter_column(
            "updated_at",
            existing_type=sa.DateTime(timezone=True),
            nullable=False,
        )

    with op.batch_alter_table("participations") as batch:
        batch.add_column(sa.Column("eligibility_check_id", sa.String(length=36), nullable=True))
        batch.add_column(sa.Column("generated_document_id", sa.String(length=36), nullable=True))
        batch.add_column(sa.Column("checklist", sa.JSON(), nullable=True))
        batch.add_column(sa.Column("created_by", sa.String(length=36), nullable=True))
        batch.add_column(sa.Column("reviewed_by", sa.String(length=36), nullable=True))
        batch.add_column(sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True))
        batch.add_column(sa.Column("review_note", sa.Text(), nullable=True))
        batch.add_column(sa.Column("external_reference", sa.String(length=255), nullable=True))
        batch.add_column(sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=True))
        batch.add_column(sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True))
        batch.create_foreign_key(
            "fk_participations_eligibility_check_id_eligibility_checks",
            "eligibility_checks",
            ["eligibility_check_id"],
            ["id"],
            ondelete="SET NULL",
        )
        batch.create_foreign_key(
            "fk_participations_generated_document_id_generated_documents",
            "generated_documents",
            ["generated_document_id"],
            ["id"],
            ondelete="SET NULL",
        )
        batch.create_foreign_key(
            "fk_participations_created_by_users",
            "users",
            ["created_by"],
            ["id"],
            ondelete="SET NULL",
        )
        batch.create_foreign_key(
            "fk_participations_reviewed_by_users",
            "users",
            ["reviewed_by"],
            ["id"],
            ondelete="SET NULL",
        )

    op.execute(sa.text("UPDATE participations SET checklist = '{}' WHERE checklist IS NULL"))
    op.execute(
        sa.text("UPDATE participations SET updated_at = created_at WHERE updated_at IS NULL")
    )
    with op.batch_alter_table("participations") as batch:
        batch.alter_column(
            "checklist",
            existing_type=sa.JSON(),
            nullable=False,
        )
        batch.alter_column(
            "updated_at",
            existing_type=sa.DateTime(timezone=True),
            nullable=False,
        )

    op.create_table(
        "participation_events",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("company_id", sa.String(length=36), nullable=False),
        sa.Column("participation_id", sa.String(length=36), nullable=False),
        sa.Column("actor_id", sa.String(length=36), nullable=True),
        sa.Column("action", sa.String(length=80), nullable=False),
        sa.Column("details", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["company_id"],
            ["companies.id"],
            ondelete="CASCADE",
            name="fk_participation_events_company_id_companies",
        ),
        sa.ForeignKeyConstraint(
            ["participation_id"],
            ["participations.id"],
            ondelete="CASCADE",
            name="fk_participation_events_participation_id_participations",
        ),
        sa.ForeignKeyConstraint(
            ["actor_id"],
            ["users.id"],
            ondelete="SET NULL",
            name="fk_participation_events_actor_id_users",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_participation_events_company_id",
        "participation_events",
        ["company_id"],
        unique=False,
    )
    op.create_index(
        "ix_participation_events_participation_id",
        "participation_events",
        ["participation_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_participation_events_participation_id",
        table_name="participation_events",
    )
    op.drop_index(
        "ix_participation_events_company_id",
        table_name="participation_events",
    )
    op.drop_table("participation_events")

    with op.batch_alter_table("participations") as batch:
        batch.drop_constraint("fk_participations_reviewed_by_users", type_="foreignkey")
        batch.drop_constraint("fk_participations_created_by_users", type_="foreignkey")
        batch.drop_constraint(
            "fk_participations_generated_document_id_generated_documents",
            type_="foreignkey",
        )
        batch.drop_constraint(
            "fk_participations_eligibility_check_id_eligibility_checks",
            type_="foreignkey",
        )
        batch.drop_column("updated_at")
        batch.drop_column("submitted_at")
        batch.drop_column("external_reference")
        batch.drop_column("review_note")
        batch.drop_column("reviewed_at")
        batch.drop_column("reviewed_by")
        batch.drop_column("created_by")
        batch.drop_column("checklist")
        batch.drop_column("generated_document_id")
        batch.drop_column("eligibility_check_id")

    with op.batch_alter_table("automation_jobs") as batch:
        batch.drop_index("ix_automation_jobs_device_id")
        batch.drop_constraint(
            "fk_automation_jobs_device_id_agent_devices",
            type_="foreignkey",
        )
        batch.drop_column("completed_at")
        batch.drop_column("updated_at")
        batch.drop_column("result")
        batch.drop_column("payload")
        batch.drop_column("device_id")

    with op.batch_alter_table("agent_devices") as batch:
        batch.drop_column("last_seen_at")
