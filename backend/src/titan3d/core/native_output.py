"""Read native Titan2D cell states and conservatively map them to output rasters."""

import re
import xml.etree.ElementTree as ET
from pathlib import Path
from dataclasses import dataclass

import h5py
import numpy as np

from titan3d.core.grid import Grid
from titan3d.core.stats import WET_THRESHOLD, FrameStats
from titan3d.core.params import FloatArray
from titan3d.core.pitman_le import PhaseState


def rasterize_cells(bounds: FloatArray, values: FloatArray, grid: Grid) -> FloatArray:
    """Integrate a piecewise-constant native field by rectangular overlap."""
    result = np.zeros_like(grid.b, dtype=np.float64)
    west, south, _, _ = grid.bounds
    wet = values != 0
    x0, y0, x1, y1 = bounds[wet].T
    h = values[wet]
    ia = np.maximum(0, np.floor((x0 - west) / grid.dx).astype(int))
    ib = np.minimum(grid.nx, np.ceil((x1 - west) / grid.dx).astype(int))
    ja = np.maximum(0, np.floor((y0 - south) / grid.dx).astype(int))
    jb = np.minimum(grid.ny, np.ceil((y1 - south) / grid.dx).astype(int))
    spans = np.column_stack((ib - ia, jb - ja))
    for ni, nj in np.unique(spans, axis=0):
        if ni <= 0 or nj <= 0:
            continue
        selected = np.all(spans == (ni, nj), axis=1)
        gx0, gy0, gx1, gy1 = x0[selected], y0[selected], x1[selected], y1[selected]
        gh, gia, gja = h[selected], ia[selected], ja[selected]
        for dj in range(int(nj)):
            j = gja + dj
            y = south + j * grid.dx
            wy = np.maximum(0, np.minimum(y + grid.dx, gy1) - np.maximum(y, gy0))
            for di in range(int(ni)):
                i = gia + di
                x = west + i * grid.dx
                wx = np.maximum(0, np.minimum(x + grid.dx, gx1) - np.maximum(x, gx0))
                np.add.at(result, (j, i), gh * wx * wy / grid.dx**2)
    return result


def read_adaptive_state(
    element: ET.Element, directory: Path
) -> tuple[FloatArray, FloatArray, FloatArray, FloatArray, FloatArray]:
    """Read the native first-order single-phase XDMF/HDF cell fields."""

    def read(item: ET.Element | None) -> np.ndarray:
        if item is None or not item.text:
            raise ValueError("Native XDMF data item missing")
        filename, dataset = item.text.strip().split(":", 1)
        path = (directory / filename).resolve()
        if not path.is_relative_to(directory.resolve()):
            raise ValueError("Native XDMF references a file outside its run directory")
        with h5py.File(path, "r", locking=False) as hdf:
            return np.asarray(hdf[dataset])

    points = read(element.find("Geometry/DataItem"))
    connections = read(element.find("Topology/DataItem")).astype(int)
    if (
        connections.ndim != 2
        or connections.shape[1] != 4
        or np.any(connections < 0)
        or np.any(connections >= len(points))
    ):
        raise ValueError("Expected valid quadrilateral connectivity")
    vertices = points[connections, :2]
    lo, hi = vertices.min(axis=1), vertices.max(axis=1)
    bounds = np.column_stack((lo, hi))
    area = np.prod(hi - lo, axis=1)
    rectangular = np.all(
        np.isclose(vertices, lo[:, None, :], rtol=0, atol=1e-7)
        | np.isclose(vertices, hi[:, None, :], rtol=0, atol=1e-7)
    )
    if not np.isfinite(bounds).all() or np.any(area <= 0) or not rectangular:
        raise ValueError("Expected positive axis-aligned adaptive cell areas")
    fields = {
        attr.attrib["Name"]: read(attr.find("DataItem")).reshape(-1)
        for attr in element.findall("Attribute")
    }
    h, hu, hv = (
        fields[name].astype(np.float64)
        for name in ("Pile Height", "X_Momentum", "Y_Momentum")
    )
    if any(
        len(f) != len(area) or not np.isfinite(f).all() for f in (h, hu, hv)
    ) or np.any(h < 0):
        raise ValueError("Native cell fields have invalid values or topology lengths")
    return bounds, area, h, hu, hv


def completed_grids(path: Path) -> list[ET.Element]:
    """Read completed XDMF grids even while the temporal collection is open."""
    if not path.is_file():
        return []
    text = path.read_text(encoding="utf-8")
    return [
        ET.fromstring(block)
        for block in re.findall(r"<Grid\b[^>]*>\s*<Time\b.*?</Grid>", text, re.DOTALL)
    ]


def frame_identity(element: ET.Element) -> tuple[float, int]:
    stamp = element.find("Time")
    mesh = element.find("Topology/DataItem")
    if stamp is None or mesh is None or not mesh.text:
        raise ValueError("Native XDMF timestamp or topology is missing")
    step = re.search(r"_i(\d+)\.h5:", mesh.text)
    if step is None:
        raise ValueError("Native XDMF iteration cannot be determined")
    return float(stamp.attrib["Value"]), int(step.group(1))


@dataclass(frozen=True)
class NativeFrame:
    bounds: FloatArray
    area: FloatArray
    depth: FloatArray
    hu: FloatArray
    hv: FloatArray

    @classmethod
    def read(cls, element: ET.Element, directory: Path) -> "NativeFrame":
        return cls(*read_adaptive_state(element, directory))

    @property
    def volume(self) -> float:
        return float(np.sum(self.depth * self.area, dtype=np.float64))

    def stats(
        self, t: float, step: int, ref: tuple[float, float], released: float, dry: float
    ) -> FrameStats:
        wet = self.depth > WET_THRESHOLD
        speed = np.divide(
            np.hypot(self.hu, self.hv),
            self.depth,
            out=np.zeros_like(self.depth),
            where=self.depth > dry,
        )
        centers = (self.bounds[:, :2] + self.bounds[:, 2:]) / 2
        return FrameStats(
            t=t,
            steps=step,
            vol=self.volume / released if released > 0 else 0.0,
            vol_out=None,
            released_m3=released,
            hmax=float(np.max(self.depth, initial=0)),
            umax=float(np.max(speed[wet], initial=0)),
            area=float(self.area[wet].sum()) / 1e6,
            runout=float(
                np.max(
                    np.hypot(centers[wet, 0] - ref[0], centers[wet, 1] - ref[1]),
                    initial=0,
                )
            ),
        )

    def raster(
        self, grid: Grid, dry: float
    ) -> tuple[FloatArray, FloatArray, FloatArray, FloatArray]:
        h, hu, hv = (
            rasterize_cells(self.bounds, v, grid)
            for v in (self.depth, self.hu, self.hv)
        )
        if not np.isclose(h.sum() * grid.dx**2, self.volume, rtol=1e-8, atol=1e-5):
            raise ValueError(
                "Native state extends beyond the export grid or rasterization lost volume"
            )
        for source, target in ((self.hu, hu), (self.hv, hv)):
            expected = float(np.sum(source * self.area))
            tolerance = 1e-5 + 1e-8 * float(np.sum(np.abs(source) * self.area))
            if abs(float(target.sum()) * grid.dx**2 - expected) > tolerance:
                raise ValueError(
                    "Native momentum rasterization lost integrated momentum"
                )
        speed = np.divide(np.hypot(hu, hv), h, out=np.zeros_like(h), where=h > dry)
        return h, hu, hv, speed


@dataclass(frozen=True)
class NativePhaseFrame:
    """Two-phase state of each native cell, in the order of ``PhaseState.u``."""

    bounds: FloatArray
    area: FloatArray
    u: FloatArray

    @classmethod
    def read(cls, path: Path) -> "NativePhaseFrame":
        """Read a restart file. The XDMF output lacks the depth of each phase."""
        with h5py.File(path, "r", locking=False) as f:
            scale, cells = f["Scale"].attrs, f["ElemTable"]
            length, height, gravity = (
                float(np.ravel(scale[k])[0]) for k in ("length", "height", "gravity")
            )
            speed = np.sqrt(length * gravity)
            # Refined parents stay in the table; only their children hold material.
            active = (cells["adapted_"][:] > 0) & (cells["refined_"][:] == 0)

            def read(name: str) -> FloatArray:
                return np.asarray(cells[name][:][active], dtype=np.float64)

            x, y, dx, dy = (
                read(name) * length for name in ("coord_X", "coord_Y", "dx_X", "dx_Y")
            )
            h = np.maximum(read("state_vars_h"), 0) * height
            # Despite its name, this variable is the depth of the solids.
            solid = np.clip(read("state_vars_h_liq") * height, 0, h)
            momenta = [
                read(f"state_vars_{name}") * height * speed
                for name in ("hVx_sol", "hVy_sol", "hVx_liq", "hVy_liq")
            ]
        bounds = np.column_stack((x - dx / 2, y - dy / 2, x + dx / 2, y + dy / 2))
        u = np.stack((solid, h - solid, *momenta))
        if (
            not np.isfinite(u).all()
            or not np.isfinite(bounds).all()
            or np.any(dx * dy <= 0)
        ):
            raise ValueError("Native two-phase state has invalid values")
        return cls(bounds, dx * dy, u)

    def volumes(self) -> tuple[float, float]:
        """Solid and fluid volume [m³]."""
        solid, fluid = np.sum(self.u[:2] * self.area, axis=1)
        return float(solid), float(fluid)

    def mixture(self, dry: float) -> NativeFrame:
        """Total depth with volume-weighted momentum."""
        s = PhaseState(self.u).mixture(dry)
        return NativeFrame(self.bounds, self.area, s.h, s.hu, s.hv)

    def phase_stats(
        self, released: tuple[float, float], densities: tuple[float, float], dry: float
    ) -> dict[str, float]:
        """Volume, mass and largest speed of each phase."""
        fields = PhaseState(self.u).fields(dry)
        wet = self.u[0] + self.u[1] > WET_THRESHOLD
        result = {}
        for name, volume, start, density in zip(
            ("solid", "fluid"), self.volumes(), released, densities, strict=True
        ):
            result[f"{name}_volume_m3"] = volume
            result[f"{name}_released_m3"] = start
            result[f"{name}_mass_kg"] = volume * density
            result[f"{name}_speed_max"] = float(
                np.max(fields[f"{name}_speed"][wet], initial=0)
            )
        return result

    def raster(self, grid: Grid) -> PhaseState:
        """State on the export grid, with the volume of each phase preserved."""
        u = np.stack([rasterize_cells(self.bounds, v, grid) for v in self.u])
        exported = u[:2].sum(axis=(1, 2)) * grid.dx**2
        if not np.allclose(exported, self.volumes(), rtol=1e-8, atol=1e-5):
            raise ValueError(
                "Native state extends beyond the export grid or rasterization lost volume"
            )
        return PhaseState(u)
