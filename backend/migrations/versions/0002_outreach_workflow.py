"""Outreach workflow: review/approve/send state, follow-ups, persona notes, and the jobs table.

Adds each column only if it is missing, so it is safe on a fresh database, an old v1 database,
and a database that an earlier version of this app already patched by hand.

Revision ID: 0002
Revises: 0001
"""
import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

NEW_LEAD_COLUMNS = [
    ("domain", sa.Text), ("source", sa.Text), ("persona_notes", sa.Text), ("notes", sa.Text),
    ("sent_at", sa.DateTime), ("updated_at", sa.DateTime),
    ("followup_body", sa.Text), ("followup_sent_at", sa.DateTime), ("message_id", sa.Text),
]


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    existing = {c["name"] for c in inspector.get_columns("leads")}
    for name, type_ in NEW_LEAD_COLUMNS:
        if name not in existing:
            op.add_column("leads", sa.Column(name, type_))
    if "jobs" not in inspector.get_table_names():
        op.create_table(
            "jobs",
            sa.Column("id", sa.String, primary_key=True), sa.Column("status", sa.String),
            sa.Column("total", sa.Integer), sa.Column("successful", sa.Integer), sa.Column("failed", sa.Integer),
            sa.Column("error", sa.Text), sa.Column("created_at", sa.DateTime),
        )


def downgrade() -> None:
    op.drop_table("jobs")
    for name, _ in reversed(NEW_LEAD_COLUMNS):
        op.drop_column("leads", name)
