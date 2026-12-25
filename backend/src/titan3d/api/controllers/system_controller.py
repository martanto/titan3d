"""System health: server resources, application services and storage."""

import os
import sys
import time
import platform
import threading
from pathlib import Path
from datetime import UTC, datetime
from contextlib import suppress
from dataclasses import asdict

import psutil
import sqlalchemy as sa
from sqlalchemy.exc import SQLAlchemyError

from titan3d.config import Settings
from titan3d.version import git_commit, package_version
from titan3d.core.cpu import cpu_limit, cpu_total
from titan3d.api.errors import ServiceUnavailable
from titan3d.db.repositories import DemRepository
from titan3d.api.schemas.system import (
    CpuOut,
    Health,
    QueueOut,
    EngineOut,
    LimitsOut,
    SystemOut,
    ServiceOut,
    Thresholds,
    ResourceOut,
    ServiceItem,
    StorageItem,
    CacheClearOut,
    RequirementOut,
    CapabilitiesOut,
)
from titan3d.api.schemas.scenario import Engine
from titan3d.api.workers.dispatcher import Dispatcher
from titan3d.api.workers.lahar_preview import CHANNEL_CACHE
from titan3d.api.workers.titan2d_setup import Requirement, titan2d_requirements
from titan3d.api.workers.lahar_combined import COMBINED_DIR
from titan3d.api.workers.native_titan2d import (
    native_runtime_problem,
    running_native_containers,
)


CACHE_SECONDS = 300  # not realtime: one reading is reused for 5 minutes
SLOW_PROBE_MS = 250.0
DISK_MEMORY = Thresholds(warning=0.80, critical=0.90)
CPU = Thresholds(warning=0.80, critical=0.95)
_RANK = {"normal": 0, "warning": 1, "critical": 2}
_STARTED = time.time()
# regenerable caches: previews, streams, combined maps and playback bundles are rebuilt on request
_CACHE_GLOBS = (
    ("dems", "preview_*.json.gz"),
    ("dems", CHANNEL_CACHE),
    ("runs", "bundle_*.json.gz"),
    ("runs", f"{COMBINED_DIR}/*/combined.*"),
)


def human_bytes(n: float) -> str:
    """Bytes as a short decimal string (kB, MB, GB, TB)."""
    for unit in ("B", "kB", "MB", "GB", "TB"):
        if abs(n) < 1000 or unit == "TB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1000
    return f"{n:.1f} TB"


def _status(fraction: float, t: Thresholds) -> Health:
    if fraction >= t.critical:
        return "critical"
    if fraction >= t.warning:
        return "warning"
    return "normal"


def _worst(states: list[Health]) -> Health:
    return max(states, key=lambda s: _RANK[s], default="normal")


def _tree(path: Path, skip_globs: tuple[str, ...] = ()) -> tuple[int, int]:
    files = size = 0
    if not path.exists():
        return 0, 0
    for p in path.rglob("*"):
        if p.is_file() and not any(p.match(g) for g in skip_globs):
            files += 1
            size += p.stat().st_size
    return files, size


def _sqlite_sizes(path: Path) -> list[int]:
    """Bytes of the database and its side files, which SQLite may delete at any time."""
    sizes = []
    for suffix in ("", "-wal", "-shm", "-journal"):
        with suppress(FileNotFoundError):
            sizes.append(Path(str(path) + suffix).stat().st_size)
    return sizes


def _os_name() -> str:
    if sys.platform == "win32":
        build = int(platform.version().split(".")[-1] or 0)
        return f"Windows {'11' if build >= 22000 else platform.release()} · {build}"
    if sys.platform == "darwin":
        return f"macOS {platform.mac_ver()[0]}"
    try:
        info = platform.freedesktop_os_release()
        return info.get("PRETTY_NAME", f"Linux {platform.release()}")
    except OSError:
        return f"Linux {platform.release()}"


class SystemController:
    """Collects health readings (cached briefly) and manages regenerable caches."""

    def __init__(
        self, settings: Settings, dispatcher: Dispatcher, *, frontend_mounted: bool
    ):
        self.settings = settings
        self.dispatcher = dispatcher
        self.frontend_mounted = frontend_mounted
        self._cache: tuple[float, SystemOut] | None = None
        self._lock = threading.Lock()

    # ---------------------------------------------------------- resources
    def _resources(self) -> list[ResourceOut]:
        s = self.settings
        disk = psutil.disk_usage(str(s.output_dir))
        disk_f = disk.used / disk.total
        mem = psutil.virtual_memory()
        mem_used = mem.total - mem.available  # excludes reclaimable page cache
        mem_f = mem_used / mem.total
        cores = psutil.cpu_count(logical=True) or 1
        cpu_f = psutil.cpu_percent(interval=0.3) / 100.0
        try:
            load = psutil.getloadavg()
        except (AttributeError, OSError):
            load = (0.0, 0.0, 0.0)
        load_txt = " · ".join(f"{v:.2f}" for v in load) if any(load) else "not reported"
        return [
            ResourceOut(
                key="disk",
                label="Disk",
                detail=f"Partition holding the output folder ({s.output_dir})",
                fraction=disk_f,
                used=human_bytes(disk.used),
                capacity=human_bytes(disk.total),
                free=human_bytes(disk.free),
                status=_status(disk_f, DISK_MEMORY),
                thresholds=DISK_MEMORY,
            ),
            ResourceOut(
                key="memory",
                label="Memory",
                detail="Physical RAM, excluding reclaimable cache",
                fraction=mem_f,
                used=human_bytes(mem_used),
                capacity=human_bytes(mem.total),
                free=human_bytes(mem.available),
                status=_status(mem_f, DISK_MEMORY),
                thresholds=DISK_MEMORY,
            ),
            ResourceOut(
                key="cpu",
                label="CPU",
                detail=f"{cores} logical cores · load {load_txt}",
                fraction=cpu_f,
                used=f"{cpu_f * cores:.1f} cores busy",
                capacity=f"{cores} cores",
                free=f"{(1 - cpu_f) * cores:.1f} cores idle",
                status=_status(cpu_f, CPU),
                thresholds=CPU,
            ),
        ]

    # ----------------------------------------------------------- services
    def _database(self) -> ServiceOut:
        db = self.dispatcher.jobs.database
        backend = self.settings.db_connection
        t0 = time.perf_counter()
        try:
            with db.read() as conn:
                conn.execute(sa.select(sa.literal(1))).scalar_one()
                ms = (time.perf_counter() - t0) * 1000
                version = conn.exec_driver_sql(
                    "SELECT sqlite_version()"
                    if backend == "sqlite"
                    else "SELECT VERSION()"
                ).scalar_one()
                details = [
                    ServiceItem(
                        label="Database",
                        value=db.path.name if db.path else str(db.url.database),
                    )
                ]
                if backend == "sqlite":
                    mode = conn.exec_driver_sql("PRAGMA journal_mode").scalar_one()
                    details.append(
                        ServiceItem(
                            label="Size",
                            value=human_bytes(
                                sum(_sqlite_sizes(self.settings.db_path))
                            ),
                        )
                    )
                    details.append(
                        ServiceItem(label="Journal", value=str(mode).upper())
                    )
                else:
                    details.append(
                        ServiceItem(label="Host", value=f"{db.url.host}:{db.url.port}")
                    )
            details.extend(
                [
                    ServiceItem(
                        label="Runs",
                        value=str(sum(self.dispatcher.jobs.counts().values())),
                    ),
                    ServiceItem(
                        label="DEMs",
                        value=str(sum(DemRepository(db).counts().values())),
                    ),
                ]
            )
        except SQLAlchemyError:
            return ServiceOut(
                key=backend,
                name="SQLite" if backend == "sqlite" else "MySQL",
                version=None,
                status="critical",
                note="Database connection or query failed.",
            )

        return ServiceOut(
            key=backend,
            name="SQLite" if backend == "sqlite" else "MySQL",
            version=f"v{version}",
            status="warning" if ms > SLOW_PROBE_MS else "normal",
            response_ms=round(ms, 2),
            details=details,
        )

    def queue_status(self) -> QueueOut:
        """Read current queue counts and dispatcher capacity."""
        try:
            counts = self.dispatcher.jobs.counts()
            day_ago = datetime.fromtimestamp(time.time() - 86400, UTC).isoformat(
                timespec="seconds"
            )
            failed_24h = self.dispatcher.jobs.failed_since(day_ago)
        except SQLAlchemyError as exc:
            raise ServiceUnavailable("Queue unavailable") from exc
        processes = self.dispatcher.procs.copy()
        ready = self.dispatcher.ready
        slots = self.settings.max_concurrent_runs
        status: Health = (
            "critical" if not ready else "warning" if failed_24h else "normal"
        )
        return QueueOut(
            status=status,
            queued=counts.get("queued", 0),
            running=counts.get("running", 0),
            completed=counts.get("completed", 0),
            failed=counts.get("failed", 0),
            cancelled=counts.get("cancelled", 0),
            interrupted=counts.get("interrupted", 0),
            failed_or_interrupted_24h=failed_24h,
            worker_slots=slots,
            active_workers=sum(p.is_alive() for p in processes.values()),
            available_slots=max(0, slots - len(processes)),
            dispatcher_ready=ready,
        )

    def _queue(self) -> ServiceOut:
        try:
            queue = self.queue_status()
        except ServiceUnavailable:
            return ServiceOut(
                key="queue",
                name="Job queue",
                status="critical",
                note="Database unavailable.",
            )
        return ServiceOut(
            key="queue",
            name="Job queue",
            version=f"{self.settings.max_concurrent_runs} worker slot{'s' if self.settings.max_concurrent_runs > 1 else ''}",
            status=queue.status,
            details=[
                ServiceItem(label="Running", value=str(queue.running)),
                ServiceItem(label="Queued", value=str(queue.queued)),
                ServiceItem(label="Worker processes", value=str(queue.active_workers)),
                ServiceItem(label="Completed", value=str(queue.completed)),
                ServiceItem(
                    label="Failed (24 h)", value=str(queue.failed_or_interrupted_24h)
                ),
            ],
            note="Warning while a run failed or was interrupted in the last 24 h."
            if queue.failed_or_interrupted_24h
            else None,
        )

    def _numba(self) -> ServiceOut:
        try:
            import numba
            import numpy as np

            layer = os.environ.get("NUMBA_THREADING_LAYER", "default")
            return ServiceOut(
                key="numba",
                name="Solver kernels (Numba)",
                version=f"v{numba.__version__} · NumPy {np.__version__}",
                status="normal",
                details=[
                    ServiceItem(label="CPUs per run", value=f"up to {cpu_limit()}"),
                    ServiceItem(label="Threading layer", value=layer),
                    ServiceItem(
                        label="Cache dir",
                        value=os.environ.get("NUMBA_CACHE_DIR", "package __pycache__"),
                    ),
                ],
            )
        except ImportError as exc:
            return ServiceOut(
                key="numba",
                name="Solver kernels (Numba)",
                status="warning",
                details=[
                    ServiceItem(label="Fallback", value="NumPy reference kernels")
                ],
                note=f"Numba unavailable: {exc}",
            )

    def _dem_store(self) -> ServiceOut:
        repo = DemRepository(self.dispatcher.jobs.database)
        try:
            counts = repo.counts()
        except SQLAlchemyError:
            return ServiceOut(
                key="dems",
                name="DEM store",
                version=None,
                status="critical",
                note="Database unavailable.",
            )
        status: Health = "warning" if counts.get("failed") else "normal"
        return ServiceOut(
            key="dems",
            name="DEM store",
            version=None,
            status=status,
            details=[
                ServiceItem(label="Ready", value=str(counts.get("ready", 0))),
                ServiceItem(label="Stitching", value=str(counts.get("processing", 0))),
                ServiceItem(label="Failed", value=str(counts.get("failed", 0))),
            ],
            note="Warning while an uploaded DEM failed to stitch."
            if counts.get("failed")
            else None,
        )

    def _titan2d(self, rows: list[Requirement]) -> ServiceOut:
        """The optional original engine; it does not affect the overall condition."""
        ready = all(r.ok for r in rows)
        missing = [r for r in rows if r.ok is False]
        docker = any(r.key == "engine" and r.ok for r in rows)
        return ServiceOut(
            key="native_titan2d",
            name="Original Titan2D",
            version="v4.2.0",
            status="normal" if ready else "warning",
            details=[
                ServiceItem(
                    label="Optional engine", value="Ready" if ready else "Unavailable"
                ),
                ServiceItem(
                    label="Running now",
                    value=str(running_native_containers()) if docker else "—",
                ),
                ServiceItem(
                    label="Threads per run",
                    value=str(self.settings.native_titan2d_threads),
                ),
            ],
            note=" ".join(f"{r.name}: {r.detail}." for r in missing) or None,
        )

    # ------------------------------------------------------------ storage
    def _storage(self) -> list[StorageItem]:
        s = self.settings
        cache_patterns = tuple(g for _, g in _CACHE_GLOBS)
        dem_files, dem_bytes = _tree(s.dems_dir, cache_patterns)
        run_files, run_bytes = _tree(s.runs_dir, cache_patterns)
        cache_files = cache_bytes = 0
        for sub, pattern in _CACHE_GLOBS:
            for p in (s.output_dir / sub).rglob(pattern):
                cache_files += 1
                cache_bytes += p.stat().st_size
        log_files, log_bytes = _tree(s.logs_dir)
        db_files = _sqlite_sizes(s.db_path)
        db_bytes = sum(db_files)
        backup_files, backup_bytes = _tree(s.backups_dir)
        items = [
            StorageItem(
                key="runs",
                label="Run outputs",
                description="Frames, GeoTIFFs, outlines, configs and logs per run",
                files=run_files,
                bytes=run_bytes,
                size=human_bytes(run_bytes),
                regenerable=False,
            ),
            StorageItem(
                key="dems",
                label="DEMs",
                description="Uploaded tiles and stitched mosaics",
                files=dem_files,
                bytes=dem_bytes,
                size=human_bytes(dem_bytes),
                regenerable=False,
            ),
            StorageItem(
                key="caches",
                label="Playback and preview caches",
                description="Terrain previews, streams, combined maps and playback bundles, rebuilt on request",
                files=cache_files,
                bytes=cache_bytes,
                size=human_bytes(cache_bytes),
                regenerable=True,
            ),
            StorageItem(
                key="database",
                label="Database",
                description="SQLite job and DEM records"
                if s.db_connection == "sqlite"
                else "Retained SQLite catalog",
                files=len(db_files),
                bytes=db_bytes,
                size=human_bytes(db_bytes),
                regenerable=False,
            ),
            StorageItem(
                key="logs",
                label="Server logs",
                description="Rotating server log files",
                files=log_files,
                bytes=log_bytes,
                size=human_bytes(log_bytes),
                regenerable=False,
            ),
            StorageItem(
                key="backups",
                label="Backups",
                description="Database and artifact archives",
                files=backup_files,
                bytes=backup_bytes,
                size=human_bytes(backup_bytes),
                regenerable=False,
            ),
        ]
        return [
            item
            for item in items
            if item.key != "database" or db_files or s.db_connection == "sqlite"
        ]

    def _environment(self) -> str:
        s = self.settings
        mode = "Built UI" if self.frontend_mounted else "API only"
        return f"{s.app_env.capitalize()} · {mode}{' · debug' if s.app_debug else ''}{' · token' if s.token_auth_enabled else ''}{' · basic auth' if s.basic_auth_enabled else ''}"

    # ------------------------------------------------------------ public
    def capabilities(self) -> CapabilitiesOut:
        """Engines that can run and the CPU limit; the Docker check is reused for 15 s."""
        limit = cpu_limit()
        problem = native_runtime_problem(self.settings)
        return CapabilitiesOut(
            cpu=CpuOut(total=cpu_total(), limit=limit, default=limit),
            engines=[
                EngineOut(key=Engine.TITAN2D_METHOD, name="Titan3D", available=True),
                EngineOut(
                    key=Engine.TITAN2D,
                    name="Original Titan2D 4.2.0",
                    available=problem is None,
                    reason=problem,
                ),
            ],
            limits=LimitsOut(
                max_cells=self.settings.max_cells,
                max_lahar_cells=self.settings.max_lahar_cells,
                max_run_hours=self.settings.max_run_hours,
            ),
        )

    def snapshot(self, refresh: bool = False) -> SystemOut:
        """Health reading, reused for ``CACHE_SECONDS`` unless ``refresh``."""
        with self._lock:
            if (
                not refresh
                and self._cache
                and time.time() - self._cache[0] < CACHE_SECONDS
            ):
                return self._cache[1]
            resources = self._resources()
            services = [
                self._database(),
                self._queue(),
                self._numba(),
                self._dem_store(),
            ]
            requirements = titan2d_requirements(self.settings)
            out = SystemOut(
                condition=_worst(
                    [r.status for r in resources] + [sv.status for sv in services]
                ),
                measured_at=datetime.now(UTC).isoformat(timespec="seconds"),
                cache_seconds=CACHE_SECONDS,
                host=platform.node(),
                os=_os_name(),
                environment=self._environment(),
                python=platform.python_version(),
                titan3d=package_version(),
                commit=git_commit(),
                output_dir=str(self.settings.output_dir),
                data_dir=str(self.settings.output_dir),
                app_env=self.settings.app_env,
                app_debug=self.settings.app_debug,
                server_uptime_s=time.time() - psutil.boot_time(),
                app_uptime_s=time.time() - _STARTED,
                resources=resources,
                services=[*services, self._titan2d(requirements)],
                titan2d=[RequirementOut(**asdict(r)) for r in requirements],
                storage=self._storage(),
                notes=[
                    "Disk and memory: warning from 80 %, critical from 90 % used. "
                    "CPU: warning from 80 %, critical from 95 % busy (one simulation may use all cores but two). "
                    "Memory used excludes reclaimable page cache.",
                    f"Service response = time of one light probe; above {SLOW_PROBE_MS:.0f} ms is a warning.",
                ],
            )
            self._cache = (time.time(), out)
            return out

    def clear_caches(self) -> CacheClearOut:
        """Delete regenerable files (rebuilt on next request)."""
        files = size = 0
        for sub, pattern in _CACHE_GLOBS:
            for p in (self.settings.output_dir / sub).rglob(pattern):
                try:
                    size += p.stat().st_size
                    p.unlink()
                    files += 1
                except OSError:
                    continue
        self._cache = None
        return CacheClearOut(files=files, bytes=size, size=human_bytes(size))
