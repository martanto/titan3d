"""Flow through lines and at points, calculated from a run's saved states.

Titan2D has its own outputs for this, but they are not usable. Its discharge
planes look up cell corners in the wrong table (``stats.C``, 4.2.0) and return
impossible volumes. Its flow speed at a point is momentum in scaled units.
"""

import csv
from typing import Any
from pathlib import Path
from dataclasses import field, dataclass

import numpy as np

from titan3d.core.stats import WET_THRESHOLD
from titan3d.core.params import FloatArray


@dataclass(frozen=True)
class DischargePlane:
    """Line from A to B [m]; flow to the right of that direction counts as positive."""

    name: str
    ax: float
    ay: float
    bx: float
    by: float

    def weights(self, bounds: FloatArray) -> FloatArray:
        """Fraction of the line inside each cell ``(west, south, east, north)``."""
        start, delta = (self.ax, self.ay), (self.bx - self.ax, self.by - self.ay)
        lo, hi = np.zeros(len(bounds)), np.ones(len(bounds))
        for k in (0, 1):
            low, high = bounds[:, k], bounds[:, k + 2]
            if delta[k] == 0:
                hi = np.where((low <= start[k]) & (start[k] < high), hi, 0.0)
            else:
                u, v = (low - start[k]) / delta[k], (high - start[k]) / delta[k]
                lo = np.maximum(lo, np.minimum(u, v))
                hi = np.minimum(hi, np.maximum(u, v))
        return np.maximum(hi - lo, 0.0)


@dataclass(frozen=True)
class MeasuringPoint:
    """Location [m] at which depth and speed are recorded."""

    name: str
    x: float
    y: float


@dataclass(frozen=True)
class Measurements:
    """Lines and points to measure in a run."""

    planes: tuple[DischargePlane, ...] = ()
    points: tuple[MeasuringPoint, ...] = ()

    def __bool__(self) -> bool:
        return bool(self.planes or self.points)

    @property
    def locations(self) -> list[tuple[float, float]]:
        """All points and line ends [m]."""
        ends = [q for p in self.planes for q in ((p.ax, p.ay), (p.bx, p.by))]
        return ends + [(p.x, p.y) for p in self.points]


@dataclass
class Recorder:
    """Collects the measurements of each saved state."""

    setup: Measurements
    times: list[float] = field(default_factory=list)
    rates: list[list[float]] = field(default_factory=list)
    depths: list[list[float]] = field(default_factory=list)
    speeds: list[list[float]] = field(default_factory=list)
    _cells: FloatArray | None = None
    _planes: list[tuple[np.ndarray, FloatArray]] = field(default_factory=list)
    _points: list[int | None] = field(default_factory=list)

    def _locate(self, bounds: FloatArray) -> None:
        if self._cells is bounds:
            return
        self._cells, self._planes, self._points = bounds, [], []
        for plane in self.setup.planes:
            weights = plane.weights(bounds)
            cells = np.flatnonzero(weights)
            self._planes.append((cells, weights[cells]))
        for p in self.setup.points:
            inside = np.flatnonzero(
                (bounds[:, 0] <= p.x)
                & (p.x < bounds[:, 2])
                & (bounds[:, 1] <= p.y)
                & (p.y < bounds[:, 3])
            )
            self._points.append(int(inside[0]) if inside.size else None)

    def record(
        self,
        t: float,
        bounds: FloatArray,
        h: FloatArray,
        hu: FloatArray,
        hv: FloatArray,
        dry: float,
    ) -> None:
        """Add one state, given per cell. Pass the same ``bounds`` for a fixed mesh."""
        if not self.setup:
            return
        self._locate(bounds)
        self.times.append(float(t))
        self.rates.append(
            [
                float(
                    np.sum(
                        w * (hu[c] * (p.by - p.ay) - hv[c] * (p.bx - p.ax)),
                        dtype=np.float64,
                    )
                )
                for p, (c, w) in zip(self.setup.planes, self._planes, strict=True)
            ]
        )
        depth = [0.0 if c is None else float(h[c]) for c in self._points]
        self.depths.append(depth)
        self.speeds.append(
            [
                float(np.hypot(hu[c], hv[c]) / h[c]) if c is not None and d > dry else 0
                for c, d in zip(self._points, depth, strict=True)
            ]
        )

    def result(self) -> dict[str, Any] | None:
        """Time series and summary, or None if nothing was measured."""
        if not self.setup or not self.times:
            return None
        t = np.array(self.times)
        planes, points = [], []
        for k, p in enumerate(self.setup.planes):
            rate = np.array([r[k] for r in self.rates])
            steps = (rate[1:] + rate[:-1]) / 2 * np.diff(t)
            volume = np.concatenate(([0.0], np.cumsum(steps)))
            planes.append(
                {
                    "name": p.name,
                    "a": [p.ax, p.ay],
                    "b": [p.bx, p.by],
                    "rate_m3_s": rate.round(3).tolist(),
                    "volume_m3": volume.round(1).tolist(),
                    "peak_rate_m3_s": round(float(rate[np.argmax(np.abs(rate))]), 3),
                    "total_m3": round(float(volume[-1]), 1),
                }
            )
        for k, p in enumerate(self.setup.points):
            depth = np.array([d[k] for d in self.depths])
            speed = np.array([s[k] for s in self.speeds])
            wet = np.flatnonzero(depth > WET_THRESHOLD)
            points.append(
                {
                    "name": p.name,
                    "x": p.x,
                    "y": p.y,
                    "depth_m": depth.round(4).tolist(),
                    "speed_m_s": speed.round(3).tolist(),
                    "max_depth_m": round(float(depth.max()), 4),
                    "max_speed_m_s": round(
                        float(speed[wet].max()) if wet.size else 0.0, 3
                    ),
                    "arrival_s": round(float(t[wet[0]]), 3) if wet.size else None,
                }
            )
        return {
            "basis": "saved states",
            "t": t.round(3).tolist(),
            "planes": planes,
            "points": points,
        }


def write_measurements_csv(path: Path, result: dict[str, Any]) -> None:
    """One row per saved time and one or two columns per line and point."""
    columns = [("time_s", result["t"])]
    for p in result["planes"]:
        columns.append((f"rate_m3_s {p['name']}", p["rate_m3_s"]))
        columns.append((f"volume_m3 {p['name']}", p["volume_m3"]))
    for p in result["points"]:
        columns.append((f"depth_m {p['name']}", p["depth_m"]))
        columns.append((f"speed_m_s {p['name']}", p["speed_m_s"]))
    with path.open("w", newline="", encoding="utf-8-sig") as file:
        writer = csv.writer(file)
        writer.writerow([name for name, _ in columns])
        writer.writerows(zip(*(values for _, values in columns), strict=True))
