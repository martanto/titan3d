"""Current SQLAlchemy metadata used by the application and autogenerate.

``schema_v1`` is what revision 0001 creates and never changes. Later revisions are
added here to a copy of it.
"""

import sqlalchemy as sa

from titan3d.db import schema_v1


__all__ = ["dems", "jobs", "metadata", "job_frames"]

metadata = sa.MetaData()
dems = schema_v1.dems.to_metadata(metadata)
jobs = schema_v1.jobs.to_metadata(metadata)
job_frames = schema_v1.job_frames.to_metadata(metadata)

# 0002: the client's own ID of a run
jobs.append_column(sa.Column("external_ref", schema_v1.identifier))
sa.Index("jobs_external_ref", jobs.c.external_ref, unique=True)
