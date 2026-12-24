"""Immutable initial portable schema. Future revisions extend this metadata."""

import sqlalchemy as sa
from sqlalchemy.dialects.mysql import LONGTEXT


metadata = sa.MetaData()
identifier = sa.String(128)
timestamp = sa.String(40)
payload = sa.Text().with_variant(LONGTEXT(), "mysql")
sequence = sa.BigInteger().with_variant(sa.Integer(), "sqlite")
table_options = {
    "mysql_engine": "InnoDB",
    "mysql_charset": "utf8mb4",
    "mysql_collate": "utf8mb4_bin",
}

dems = sa.Table(
    "dems",
    metadata,
    sa.Column("id", identifier, primary_key=True),
    sa.Column("name", payload, nullable=False),
    sa.Column("source", sa.String(16), nullable=False),
    sa.Column("status", sa.String(16), nullable=False),
    sa.Column("mosaic_path", payload),
    sa.Column("files_json", payload),
    sa.Column("info_json", payload),
    sa.Column("error", payload),
    sa.Column("created_at", timestamp, nullable=False),
    sa.Column("updated_at", timestamp, nullable=False),
    sa.CheckConstraint("source IN ('builtin', 'upload')", name="dem_source"),
    sa.CheckConstraint(
        "status IN ('processing', 'ready', 'failed')", name="dem_status"
    ),
    **table_options,
)

jobs = sa.Table(
    "jobs",
    metadata,
    sa.Column("sequence", sequence, primary_key=True, autoincrement=True),
    sa.Column("id", identifier, nullable=False, unique=True),
    sa.Column("name", payload, nullable=False),
    sa.Column("dem_id", identifier, sa.ForeignKey("dems.id"), nullable=False),
    sa.Column("status", sa.String(16), nullable=False),
    sa.Column("scenario_json", payload, nullable=False),
    sa.Column("provenance_json", payload),
    sa.Column("grid_json", payload),
    sa.Column(
        "parent_job_id", identifier, sa.ForeignKey("jobs.id", ondelete="SET NULL")
    ),
    sa.Column("pid", sa.Integer),
    sa.Column("created_at", timestamp, nullable=False),
    sa.Column("started_at", timestamp),
    sa.Column("finished_at", timestamp),
    sa.Column("heartbeat_at", timestamp),
    sa.Column("sim_t", sa.Double, nullable=False, server_default="0"),
    sa.Column("t_end", sa.Double, nullable=False),
    sa.Column("steps", sa.BigInteger, nullable=False, server_default="0"),
    sa.Column("frames", sa.Integer, nullable=False, server_default="0"),
    sa.Column("elapsed_s", sa.Double, nullable=False, server_default="0"),
    sa.Column("eta_s", sa.Double),
    sa.Column("hmax", sa.Double),
    sa.Column("umax", sa.Double),
    sa.Column("runout", sa.Double),
    sa.Column("area", sa.Double),
    sa.Column("vol_in_domain", sa.Double),
    sa.Column("vol_out", sa.Double),
    sa.Column("released_m3", sa.Double),
    sa.Column("error", payload),
    sa.Column(
        "cancel_requested", sa.Boolean, nullable=False, server_default=sa.false()
    ),
    sa.CheckConstraint(
        "status IN ('queued', 'running', 'completed', 'failed', 'cancelled', 'interrupted')",
        name="job_status",
    ),
    sa.Index("jobs_status", "status"),
    sa.Index("jobs_created", "created_at"),
    sqlite_autoincrement=True,
    **table_options,
)

job_frames = sa.Table(
    "job_frames",
    metadata,
    sa.Column(
        "job_id",
        identifier,
        sa.ForeignKey("jobs.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    sa.Column("k", sa.Integer, primary_key=True),
    sa.Column("stats_json", payload, nullable=False),
    **table_options,
)
