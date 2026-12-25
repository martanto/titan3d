"""What a job calculates: a Titan3D flow or lahar zones.

A rollback keeps the lahar jobs, but earlier versions cannot read them. Delete them first.
"""

import sqlalchemy as sa
from alembic import op


revision = "0004_job_kind"
down_revision = "0003_tokens"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "jobs",
        sa.Column("kind", sa.String(16), nullable=False, server_default="flow"),
    )


def downgrade() -> None:
    op.drop_column("jobs", "kind")
