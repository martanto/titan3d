"""DEM registration, upload, stitching and previews."""

import re
import uuid
import zlib
import base64
import shutil
import threading
from pathlib import Path
from dataclasses import asdict
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from loguru import logger
from fastapi import UploadFile
from rasterio.errors import RasterioError

from titan3d.config import Settings
from titan3d.core.dem import (
    DemError,
    MosaicInfo,
    lonlat_to_xy,
    preview_grid,
    stitch_tiles,
    xy_to_lonlat,
    prepare_material,
    load_surface_classes,
)
from titan3d.api.errors import (
    Conflict,
    NotFound,
    BadGateway,
    BadRequest,
    Unprocessable,
    PayloadTooLarge,
)
from titan3d.api.workers import example_data
from titan3d.core.export import write_json_gz, terrain_preview
from titan3d.db.database import Database
from titan3d.api.schemas.dem import DemOut, MosaicInfoOut
from titan3d.db.repositories import DemRecord, DemRepository


TIFF_SUFFIXES = {".tif", ".tiff"}
CHUNK = 1 << 20
PREVIEW_VERSION = 2
"""Raise it when previews change, so that stored ones are not served again."""


def _safe_name(name: str) -> str:
    stem = re.sub(r"[^A-Za-z0-9._-]+", "_", Path(name).name).strip("._") or "tile"
    return stem[:120]


class DemController:
    """Business logic for DEM endpoints."""

    def __init__(self, settings: Settings, database: Database | None = None):
        self.settings = settings
        self.repo = DemRepository(database or settings)
        self._example_lock = threading.Lock()
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="dem-stitch")

    def shutdown(self) -> None:
        """Stop the stitching thread pool."""
        self.pool.shutdown(wait=True, cancel_futures=True)

    # --------------------------------------------------------------- queries
    def to_out(self, rec: DemRecord) -> DemOut:
        """Response model for a record."""
        info = MosaicInfoOut.model_validate(rec.info) if rec.info else None
        return DemOut(
            id=rec.id,
            name=rec.name,
            source=rec.source,
            status=rec.status,
            files=[Path(f).name for f in rec.files],
            info=info,
            error=rec.error,
            created_at=rec.created_at,
            updated_at=rec.updated_at,
            jobs=self.repo.job_count(rec.id),
            material_jobs=self.repo.material_job_count(rec.id)
            if info and info.material
            else 0,
        )

    def list_all(self) -> list[DemOut]:
        """All DEMs."""
        return [self.to_out(r) for r in self.repo.list_all()]

    def record(self, dem_id: str) -> DemRecord:
        """Record or :class:`NotFound`."""
        rec = self.repo.get(dem_id)
        if rec is None:
            raise NotFound(f"DEM '{dem_id}' not found.")
        return rec

    def get(self, dem_id: str) -> DemOut:
        """One DEM."""
        return self.to_out(self.record(dem_id))

    def ready(self, dem_id: str) -> DemRecord:
        """A DEM that can be used for runs (else :class:`Conflict`)."""
        rec = self.record(dem_id)
        if (
            rec.status != "ready"
            or not rec.mosaic_path
            or not self.settings.resolve_path(rec.mosaic_path).exists()
        ):
            raise Conflict(f"DEM '{dem_id}' is {rec.status}; wait until it is ready.")
        return rec

    def dem_dir(self, dem_id: str) -> Path:
        """Storage directory of a DEM."""
        return self.settings.dems_dir / dem_id

    # ------------------------------------------------------------- stitching
    def _stitch(self, dem_id: str, paths: list[Path]) -> None:
        out = self.dem_dir(dem_id) / "mosaic.tif"
        try:
            logger.info("stitching DEM {} from {} tile(s)", dem_id, len(paths))
            info: MosaicInfo = stitch_tiles(paths, out)
            for old in self.dem_dir(dem_id).glob("preview_*.json.gz"):
                old.unlink()
            self.repo.set_ready(dem_id, self.settings.store_path(out), info.to_dict())
            logger.info(
                "DEM {} ready: {} px, summit {}", dem_id, info.shape, info.summit
            )
        except DemError as exc:
            logger.warning("DEM {} rejected: {}", dem_id, exc)
            self.repo.set_failed(dem_id, str(exc))
        except Exception as exc:  # noqa: BLE001 - record every failure
            logger.exception("DEM {} stitching failed", dem_id)
            self.repo.set_failed(dem_id, f"{type(exc).__name__}: {exc}")

    def retire_builtin(self) -> None:
        """Clean up unusable built-in DEMs registered by earlier versions.

        Ready ones are kept: they still work and simulations may refer to them.
        """
        for rec in self.repo.list_all():
            if rec.source != "builtin" or rec.status == "ready":
                continue
            if self.repo.job_count(rec.id):
                if rec.status == "processing":
                    self.repo.set_failed(
                        rec.id, "Stitching was interrupted; upload the tiles again."
                    )
                continue
            self.repo.delete(rec.id)
            shutil.rmtree(self.dem_dir(rec.id), ignore_errors=True)
            logger.info("removed unusable built-in DEM {}", rec.id)

    async def upload(self, name: str, files: list[UploadFile]) -> DemOut:
        """Store uploaded tiles and start stitching them in the background."""
        s = self.settings
        if not files:
            raise BadRequest("Select at least one GeoTIFF file.")
        if len(files) > s.max_upload_files:
            raise PayloadTooLarge(f"At most {s.max_upload_files} files per upload.")
        for f in files:
            if Path(f.filename or "").suffix.lower() not in TIFF_SUFFIXES:
                raise BadRequest(f"'{f.filename}' is not a .tif/.tiff file.")
        dem_id = f"dem-{uuid.uuid4().hex[:10]}"
        tiles_dir = self.dem_dir(dem_id) / "tiles"
        tiles_dir.mkdir(parents=True, exist_ok=True)
        limit = s.max_upload_file_mb * CHUNK
        paths: list[Path] = []
        try:
            for f in files:
                dest = tiles_dir / _safe_name(f.filename or "tile.tif")
                k = 1
                while dest.exists():
                    dest = tiles_dir / f"{dest.stem}_{k}{dest.suffix}"
                    k += 1
                size = 0
                with open(dest, "wb") as out:
                    while chunk := await f.read(CHUNK):
                        size += len(chunk)
                        if size > limit:
                            raise PayloadTooLarge(
                                f"'{f.filename}' exceeds {s.max_upload_file_mb} MB."
                            )
                        out.write(chunk)
                paths.append(dest)
        except BaseException:
            shutil.rmtree(self.dem_dir(dem_id), ignore_errors=True)
            raise
        clean = name.strip()[:80] or Path(files[0].filename or "Uploaded DEM").stem
        rec = self.repo.create(
            dem_id, clean, "upload", [s.store_path(p) for p in paths]
        )
        self.pool.submit(self._stitch, dem_id, paths)
        return self.to_out(rec)

    # ---------------------------------------------------------- material map
    def material_path(self, rec: DemRecord) -> Path | None:
        """The DEM's material map, if it has one."""
        if not (rec.info or {}).get("material"):
            return None
        return self.settings.dems_dir / rec.id / "material.tif"

    def _changeable_material(self, dem_id: str) -> DemRecord:
        rec = self.ready(dem_id)
        if self.repo.material_job_count(dem_id):
            raise Conflict(
                "Simulations use this material map; delete them first, or upload the DEM again."
            )
        return rec

    def _store_material(self, rec: DemRecord, material: dict | None) -> DemOut:
        for old in self.dem_dir(rec.id).glob("preview_*.json.gz"):
            old.unlink(missing_ok=True)
        info = {k: v for k, v in (rec.info or {}).items() if k != "material"}
        self.repo.set_info(rec.id, info | ({"material": material} if material else {}))
        return self.get(rec.id)

    def set_material(self, dem_id: str, file: UploadFile) -> DemOut:
        """Prepare an uploaded material map and attach it to the DEM."""
        self._changeable_material(dem_id)
        name = file.filename or "material.tif"
        if Path(name).suffix.lower() not in TIFF_SUFFIXES:
            raise BadRequest(f"'{name}' is not a .tif/.tiff file.")
        limit = self.settings.max_upload_file_mb * CHUNK
        work = self.dem_dir(dem_id) / f"material-{uuid.uuid4().hex[:8]}"
        work.mkdir()
        try:
            raw = work / "raw.tif"
            size = 0
            with open(raw, "wb") as out:
                while chunk := file.file.read(CHUNK):
                    size += len(chunk)
                    if size > limit:
                        raise PayloadTooLarge(
                            f"'{name}' exceeds {self.settings.max_upload_file_mb} MB."
                        )
                    out.write(chunk)
            return self._attach_material(dem_id, raw, Path(name).name)
        finally:
            shutil.rmtree(work, ignore_errors=True)

    def _attach_material(self, dem_id: str, raw: Path, name: str) -> DemOut:
        """Prepare the map ``raw`` for the DEM and store it."""
        rec = self._changeable_material(dem_id)
        mosaic = self.settings.resolve_path(rec.mosaic_path or "")
        prepared = self.dem_dir(dem_id) / f"material-{uuid.uuid4().hex[:8]}.tif"
        try:
            info = prepare_material(raw, mosaic, prepared)
            # A run may have been queued while the map was prepared.
            rec = self._changeable_material(dem_id)
            prepared.replace(self.dem_dir(dem_id) / "material.tif")
        except DemError as exc:
            raise Unprocessable(str(exc)) from exc
        except RasterioError as exc:
            raise Unprocessable(f"'{name}' is not a readable GeoTIFF.") from exc
        finally:
            prepared.unlink(missing_ok=True)
        logger.info("DEM {}: material map with classes {}", dem_id, list(info.shares))
        return self._store_material(rec, {"filename": name, **asdict(info)})

    def remove_material(self, dem_id: str) -> DemOut:
        """Detach and delete the DEM's material map."""
        rec = self._changeable_material(dem_id)
        path = self.material_path(rec)
        if path is None:
            raise NotFound("This DEM has no material map.")
        out = self._store_material(rec, None)
        path.unlink(missing_ok=True)
        return out

    # --------------------------------------------------------------- example
    def add_colima(self) -> DemOut:
        """The Colima example terrain with its material map, downloaded once."""
        with self._example_lock:
            for rec in self.repo.list_all():
                info = (rec.info or {}).get("material") or {}
                if (
                    rec.status == "ready"
                    and info.get("filename") == example_data.MATERIAL
                ):
                    return self.to_out(rec)
            files = self.settings.output_dir / "examples" / example_data.RELEASE
            if not files.exists():
                try:
                    example_data.fetch_colima(files)
                except ValueError as exc:
                    raise BadGateway(str(exc)) from exc
            dem_id = f"dem-{uuid.uuid4().hex[:10]}"
            tile = self.dem_dir(dem_id) / "tiles" / example_data.DEM
            tile.parent.mkdir(parents=True)
            shutil.copyfile(files / example_data.DEM, tile)
            name = "Colima · example with material map"
            self.repo.create(dem_id, name, "upload", [self.settings.store_path(tile)])
            self._stitch(dem_id, [tile])
            return self._attach_material(
                dem_id, files / example_data.MATERIAL, example_data.MATERIAL
            )

    # --------------------------------------------------------------- preview
    def preview_path(self, dem_id: str, max_cells: int) -> Path:
        """Gzipped terrain preview bundle, built on first request."""
        rec = self.ready(dem_id)
        out = self.dem_dir(dem_id) / f"preview_v{PREVIEW_VERSION}_{max_cells}.json.gz"
        if out.exists():
            return out
        grid, valid = preview_grid(
            self.settings.resolve_path(rec.mosaic_path or ""), max_cells
        )
        info = rec.info or {}
        crs = grid.crs or ""
        summit = None
        if info.get("summit"):
            lon, lat, z = info["summit"]
            sx, sy = lonlat_to_xy(crs, lon, lat)
            summit = {"lon": lon, "lat": lat, "z": z, "x": sx, "y": sy}
        meta = {
            "dem_id": dem_id,
            "name": rec.name,
            "bounds_lonlat": info.get("bounds_lonlat"),
            "res_m": info.get("res_m"),
            "summit": summit,
        }
        data = terrain_preview(grid, meta, max_cells)
        packed = np.packbits(valid.astype(np.uint8), axis=None)
        material = self.material_path(rec)
        if material is not None:
            ny, nx = data["meta"]["ny"], data["meta"]["nx"]
            s = max(1, grid.nx // nx)
            codes = load_surface_classes(material, grid)[0][s // 2 :: s, s // 2 :: s]
            packed_codes = zlib.compress(codes[:ny, :nx].tobytes(), 6)
            data["classes"] = base64.b64encode(packed_codes).decode()
        data["valid"] = base64.b64encode(zlib.compress(packed.tobytes(), 6)).decode()
        w, s, e, n = grid.bounds
        corners = [xy_to_lonlat(crs, w, s), xy_to_lonlat(crs, e, n)]
        data["meta"]["grid_bounds_lonlat"] = [*corners[0], *corners[1]]
        tmp = out.with_suffix(".tmp")
        write_json_gz(tmp, data)
        tmp.replace(out)
        return out

    # ---------------------------------------------------------------- delete
    def delete(self, dem_id: str) -> None:
        """Delete a DEM that no simulation or lahar uses."""
        rec = self.record(dem_id)
        if rec.status == "processing":
            raise Conflict("The DEM is still being stitched.")
        if self.repo.job_count(dem_id):
            raise Conflict("Simulations or lahars use this DEM; delete them first.")
        self.repo.delete(dem_id)
        shutil.rmtree(self.dem_dir(dem_id), ignore_errors=True)
