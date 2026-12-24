"""Execute the official pinned Colima reference in a prebuilt Docker runtime.

Accept the extracted toolchain as an explicit read-only input. Every run gets
a new case directory. The input is the preserved first-order Colima recipe,
with optional restart snapshots for direct operator auditing.
"""

import json
import hashlib
import argparse
import subprocess
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
OUT = Path(__file__).parent / "out_coulomb_parity"
DEM_HASH = "fb5086ce180ad2715c78f6b4d746c9327946cd42ec5ad8961024e6d0e54bdb11"
ARCHIVE_HASH = "4d173502994dc745eaa9392f1e914175fd4a7f0b8b01c3e3fa1ad677e167befc"


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def run(name, toolchain, image, duration=150, audit=False):
    case = OUT / name
    case.mkdir(parents=True, exist_ok=False)
    dem = ROOT / "dem/colimafinemini.tif"
    archive = toolchain / "titan2d-v4.2.0-Linux-64bit.tar.gz"
    if sha(dem) != DEM_HASH or sha(archive) != ARCHIVE_HASH:
        raise ValueError("Pinned Colima DEM or original portable archive hash differs")
    script = (Path(__file__).parent / "colima_titan2d.py").read_text()
    if audit:
        script = script.replace(
            "max_iter=100000, max_time=150.0", "max_iter=55, max_time=150.0"
        )
        script = script.replace(
            "sim.setRestartOutput(enabled=False)",
            'sim.setRestartOutput(enabled=True, diter=1, keep_all=True, keep_redundant_data=True, output_prefix="restart")',
        )
        script = script.replace(
            'vizoutput="xdmf", dtime=1.0', 'vizoutput="xdmf", diter=1'
        )
    else:
        script = script.replace(
            "max_iter=100000, max_time=150.0",
            f"max_iter=100000, max_time={float(duration)}",
        )
    (case / "input.py").write_text(script, encoding="utf-8")
    image_id = subprocess.check_output(
        ["docker", "image", "inspect", image, "--format", "{{.Id}}"], text=True
    ).strip()
    config = {
        "archive_sha256": ARCHIVE_HASH,
        "dem_sha256": DEM_HASH,
        "image_id": image_id,
        "input_sha256": sha(case / "input.py"),
        "threads": 4,
        "duration_s": duration,
        "audit": audit,
    }
    (case / "manifest.json").write_text(json.dumps(config, indent=2))
    command = [
        "docker",
        "run",
        "--rm",
        "--mount",
        f"type=bind,source={case.resolve()},target=/case",
        "--mount",
        f"type=bind,source={toolchain.resolve()},target=/work/toolchain,readonly",
        "--mount",
        f"type=bind,source={dem.parent.resolve()},target=/dem,readonly",
        "-w",
        "/case",
        image,
        "bash",
        "-c",
        "/work/toolchain/titan2d-v4.2.0/bin/titan -nt 4 input.py > run.log 2>&1",
    ]
    subprocess.run(command, check=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--name", required=True)
    p.add_argument("--toolchain", type=Path, required=True)
    p.add_argument("--image", default="titan3d-colima-titan2d:4.2.0")
    p.add_argument("--duration", type=float, default=150)
    p.add_argument("--audit", action="store_true")
    args = p.parse_args()
    if Path(args.name).name != args.name:
        p.error("Use a single directory name")
    run(args.name, args.toolchain, args.image, args.duration, args.audit)
