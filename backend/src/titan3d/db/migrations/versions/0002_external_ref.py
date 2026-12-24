"""Client's own ID of a run, accepted once."""

import sqlalchemy as sa
from alembic import op


revision = "0002_external_ref"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("jobs", sa.Column("external_ref", sa.String(128)))
    op.create_index("jobs_external_ref", "jobs", ["external_ref"], unique=True)


def downgrade() -> None:
    op.drop_index("jobs_external_ref", table_name="jobs")
    op.drop_column("jobs", "external_ref")
