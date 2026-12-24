"""Prove numerical parity on an immutable benchmark checkpoint before migration."""

import sys
import json
import time
import hashlib
import argparse
import subprocess
from pathlib import Path


def sha256(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def numerical_digest(core: Path, harness: Path | None = None) -> str:
    harness = harness or Path(__file__).with_name("pitman_le_colima.py")
    digest = hashlib.sha256(harness.read_bytes())
    for module in sorted(core.glob("*.py")):
        digest.update(module.name.encode())
        digest.update(module.read_bytes())
    return digest.hexdigest()


def capture(
    checkpoint: Path,
    output: Path,
    package: Path | None,
    steps: int,
    threads: int,
    harness: Path | None = None,
    reuse_reference_cache: bool = False,
):
    if package is not None:
        sys.path.insert(0, str(package.resolve()))
    import numba
    import numpy as np
    from pitman_le_colima import load_checkpoint
    from pitman_le_performance_check import load_case

    import titan3d.core.pitman_le as core

    numba.set_num_threads(min(threads, numba.get_num_threads()))
    manifest, grid, params, signature = load_case(checkpoint, require_complete=False)
    source = Path(core.__file__).resolve().parent
    solver = core.PitmanLeSolver(
        grid,
        params,
        reference_acceleration=True,
        reference_face_cfl=manifest.get("face_cfl", False),
        reference_normal_floor=not manifest.get("signed_normal", False),
    )
    state = load_checkpoint(checkpoint / "checkpoint.npz", solver, signature)
    checkpoint_hash = sha256(checkpoint / "checkpoint.npz")
    sparse = getattr(solver, "_sparse_reference", None)
    if reuse_reference_cache and sparse is not None:
        sparse.reset_cache(True)

    def array_digest(a):
        if a is None:
            return None
        a = np.ascontiguousarray(a).copy()
        # Equal signed zeros have identical numerical values and evolution.
        a[a == 0] = 0
        return hashlib.sha256(a.view(np.uint8)).hexdigest()

    records = []
    elapsed = 0.0
    for index in range(steps):
        started = time.perf_counter()
        dt = solver.max_dt(state)
        solver.step(state, dt)
        if index:
            elapsed += time.perf_counter() - started
        records.append(
            {
                "dt": dt.hex(),
                "t": state.t.hex(),
                "step": state.step,
                "u": array_digest(state.u),
                "out": array_digest(state.out),
                "source": array_digest(state.source),
                "mass_error": array_digest(solver.mass_error),
                "nonhyperbolic_steps": solver.nonhyperbolic_steps,
                "nonhyperbolic_max_cells": solver.nonhyperbolic_max_cells,
                "nonhyperbolic_max_depth": solver.nonhyperbolic_max_depth,
                "refinement": array_digest(solver.refinement),
                "cooldown": array_digest(solver.cooldown),
                "regrids": solver.regrids,
            }
        )
    maxima = {"h": solver.h_max, "u": solver.u_max, **solver.phase_max}
    record = {
        "numerics_digest": numerical_digest(source, harness),
        "checkpoint_sha256": checkpoint_hash,
        "initial_time_s": manifest["last_saved_t"],
        "initial_step": manifest["steps"],
        "threads": numba.get_num_threads(),
        "steps": records,
        "wall_s": elapsed,
        "maxima": {name: array_digest(field) for name, field in maxima.items()},
    }
    output.write_text(json.dumps(record, indent=2))
    print(f"{source}: {steps} steps in {elapsed:.2f} s after warm-up", flush=True)


def compare(
    checkpoint: Path,
    baseline: Path | None,
    candidate: Path | None,
    output: Path,
    steps: int,
    threads: int,
    baseline_harness: Path | None = None,
    candidate_harness: Path | None = None,
    reuse_reference_cache: bool = False,
):
    output.parent.mkdir(parents=True, exist_ok=True)
    captures = {}
    for label, package, harness in (
        ("baseline", baseline, baseline_harness),
        ("candidate", candidate, candidate_harness),
    ):
        trace = output.with_name(f"{output.stem}-{label}.json")
        command = [
            sys.executable,
            str(Path(__file__).resolve()),
            str(checkpoint),
            "--output",
            str(trace),
            "--steps",
            str(steps),
            "--threads",
            str(threads),
            "--capture",
        ]
        if package is not None:
            command.extend(("--package", str(package)))
        if harness is not None:
            command.extend(("--harness", str(harness)))
        if reuse_reference_cache and label == "candidate":
            command.append("--reuse-reference-cache")
        subprocess.run(command, check=True)
        captures[label] = json.loads(trace.read_text())
    old, new = captures["baseline"], captures["candidate"]
    manifest = json.loads((checkpoint / "manifest.json").read_text())
    if old["numerics_digest"] != manifest["numerics_digest"]:
        raise ValueError("Baseline numerical source differs from the saved checkpoint")
    exact = all(
        old[key] == new[key]
        for key in (
            "checkpoint_sha256",
            "initial_time_s",
            "initial_step",
            "steps",
            "maxima",
        )
    )
    proof = {
        "checkpoint": str(checkpoint),
        "checkpoint_sha256": old["checkpoint_sha256"],
        "initial_time_s": old["initial_time_s"],
        "initial_step": old["initial_step"],
        "baseline_digest": old["numerics_digest"],
        "candidate_digest": new["numerics_digest"],
        "steps_checked": steps,
        "exact_numerical_equality": exact,
        "baseline_wall_s": old["wall_s"],
        "candidate_wall_s": new["wall_s"],
        "speedup": old["wall_s"] / new["wall_s"],
        "threads": threads,
        "reuse_reference_cache": reuse_reference_cache,
    }
    output.write_text(json.dumps(proof, indent=2))
    print(json.dumps(proof, indent=2), flush=True)
    if not exact:
        raise ValueError("Numerical parity failed; retain the original checkpoint")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkpoint", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--baseline-package", type=Path)
    parser.add_argument("--candidate-package", type=Path)
    parser.add_argument("--baseline-harness", type=Path)
    parser.add_argument("--candidate-harness", type=Path)
    parser.add_argument("--reuse-reference-cache", action="store_true")
    parser.add_argument("--steps", type=int, default=21)
    parser.add_argument("--threads", type=int, default=4)
    parser.add_argument("--capture", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--package", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--harness", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.steps < 2 or args.threads < 1:
        parser.error("Specify at least two steps and a positive thread count")
    if args.capture:
        capture(
            args.checkpoint,
            args.output,
            args.package,
            args.steps,
            args.threads,
            args.harness,
            args.reuse_reference_cache,
        )
    else:
        compare(
            args.checkpoint,
            args.baseline_package,
            args.candidate_package,
            args.output,
            args.steps,
            args.threads,
            args.baseline_harness,
            args.candidate_harness,
            args.reuse_reference_cache,
        )
