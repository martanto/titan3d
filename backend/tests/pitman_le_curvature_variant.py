"""Diagnostic native GIS geometry with literal upstream basal normal stress.

The reference corrector uses signed curvature-dependent normal acceleration.
This experiment isolates that expression from the production nonnegative
normal-stress floor, retaining the stable split source and phase safeguards.
"""

import json
import hashlib
import argparse
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pitman_le_colima as benchmark
from pitman_le_interface_audit import native_dem_geometry
from pitman_le_geometry_variant import native_fields

from titan3d.core.curvature import BedGeometry
from titan3d.core.pitman_le import PitmanLeSolver


def run(output: Path, duration: int, dx: float, resume: bool):
    geometry = native_dem_geometry()
    core_digest = benchmark.numerics_digest()
    digest = hashlib.sha256(core_digest.encode())
    for path in (
        Path(__file__),
        Path(__file__).with_name("pitman_le_geometry_variant.py"),
        Path(__file__).with_name("pitman_le_interface_audit.py"),
    ):
        digest.update(path.read_bytes())
    revision = digest.hexdigest()

    class NativeNormalSolver(PitmanLeSolver):
        def __init__(self, grid, params):
            super().__init__(grid, params, reference_normal_floor=False)
            bx, by, bxx, byy = native_fields(grid, geometry)
            self.bed_gradient = np.stack((bx, by))
            self.geom = BedGeometry(
                1 / np.sqrt(1 + bx**2 + by**2), bxx, np.zeros_like(bxx), byy, True
            )

    try:
        with (
            patch.object(benchmark, "PitmanLeSolver", NativeNormalSolver),
            patch.object(benchmark, "numerics_digest", lambda: revision),
        ):
            benchmark.run(dx, duration, False, output, None, resume, True)
    finally:
        manifest = output / "manifest.json"
        if (
            manifest.exists()
            and json.loads(manifest.read_text()).get("numerics_digest") == revision
        ):
            (output / "curvature-variant.json").write_text(
                json.dumps(
                    {
                        "geometry": "native 20 m GIS derivatives",
                        "normal_stress": "literal signed upstream diagonal acceleration",
                        "numerics_digest": revision,
                        "baseline_numerics_digest": core_digest,
                    },
                    indent=2,
                )
            )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--duration", type=int, default=35)
    p.add_argument("--dx", type=float, default=10)
    p.add_argument("--resume", action="store_true")
    a = p.parse_args()
    run(a.output, a.duration, a.dx, a.resume)
