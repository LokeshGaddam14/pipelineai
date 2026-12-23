"""Baseline: the original leads table.

Written to be safe on a database that already has it (created before migrations existed).

Revision ID: 0001
Revises:
"""
import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    if "leads" in sa.inspect(op.get_bind()).get_table_names():
        return
    op.create_table(
        "leads",
        sa.Column("id", sa.String, primary_key=True),
        sa.Column("name", sa.String), sa.Column("title", sa.String), sa.Column("company", sa.String),
        sa.Column("email", sa.String), sa.Column("website", sa.String), sa.Column("linkedin", sa.String),
        sa.Column("company_summary", sa.Text), sa.Column("pain_points", sa.Text),
        sa.Column("personalization_hook", sa.Text), sa.Column("email_subject", sa.String),
        sa.Column("email_body", sa.Text), sa.Column("email_preview", sa.String),
        sa.Column("contact_id", sa.String), sa.Column("status", sa.String), sa.Column("created_at", sa.DateTime),
    )


def downgrade() -> None:
    op.drop_table("leads")
