"""Current SQLAlchemy metadata used by the application and autogenerate.

``schema_v1`` is what revision 0001 creates and never changes. Later revisions are
added here to a copy of it.
"""

import sqlalchemy as sa

from titan3d.db import schema_v1


__all__ = ["dems", "jobs", "tokens", "metadata", "job_frames"]

metadata = sa.MetaData()
dems = schema_v1.dems.to_metadata(metadata)
jobs = schema_v1.jobs.to_metadata(metadata)
job_frames = schema_v1.job_frames.to_metadata(metadata)

# 0002: the client's own ID of a run
jobs.append_column(sa.Column("external_ref", schema_v1.identifier))
sa.Index("jobs_external_ref", jobs.c.external_ref, unique=True)

# 0003: access tokens of API clients. They are not part of backups and transfers.
tokens = sa.Table(
    "tokens",
    metadata,
    sa.Column("id", schema_v1.sequence, primary_key=True, autoincrement=True),
    sa.Column("name", schema_v1.identifier, nullable=False),
    sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
    sa.Column("ttl_days", sa.Integer, nullable=False),
    sa.Column("created_at", schema_v1.timestamp, nullable=False),
    sa.Column("expires_at", schema_v1.timestamp, nullable=False),
    sa.Column("last_used_at", schema_v1.timestamp),
    sa.Column("replaces", sa.BigInteger),
    sqlite_autoincrement=True,
    **schema_v1.table_options,
)

# 0004: what a job calculates, "flow" (Titan3D) or "lahar"
jobs.append_column(
    sa.Column("kind", sa.String(16), nullable=False, server_default="flow")
)
