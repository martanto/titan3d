"""Resume an exact checkpoint under a verified arithmetic-equivalent revision.

A new candidate directory preserves the original benchmark and its provenance.
Previously saved comparison frames are linked on the same filesystem; the
checkpoint alone is rewritten with the new numerical-source signature.
"""

import os
import json
import shutil
import hashlib
import argparse
from pathlib import Path

import numpy as np
from pitman_le_colima import numerics_digest
from pitman_le_acceleration_parity import sha256


def signature(manifest, digest):
    settings = {
        "dem": manifest["dem_sha256"],
        "bounds": manifest["solver_bounds"],
        "dx": manifest["dx"],
        "params": manifest["params"],
        "numerics_digest": digest,
        "literal_waves": manifest["literal_waves"],
        "native_terrain": manifest["native_terrain"],
        "face_cfl": manifest["face_cfl"],
        "signed_normal": manifest["signed_normal"],
    }
    return hashlib.sha256(json.dumps(settings, sort_keys=True).encode()).hexdigest()


def migrate(source: Path, target: Path, proof_path: Path):
    manifest = json.loads((source / "manifest.json").read_text())
    proof = json.loads(proof_path.read_text())
    old_digest, new_digest = manifest["numerics_digest"], numerics_digest()
    if not proof["exact_numerical_equality"] or not (
        proof["baseline_digest"] == old_digest
        and proof["candidate_digest"] == new_digest
        and proof["initial_time_s"] == manifest["last_saved_t"]
        and proof["initial_step"] == manifest["steps"]
        and proof["checkpoint_sha256"] == sha256(source / "checkpoint.npz")
    ):
        raise ValueError("Checkpoint does not match the verified migration proof")
    if target.exists():
        raise FileExistsError(target)
    with np.load(source / "checkpoint.npz", allow_pickle=False) as saved:
        if (
            saved["signature"].item() != signature(manifest, old_digest)
            or float(saved["t"]) != manifest["last_saved_t"]
            or int(saved["step"]) != manifest["steps"]
        ):
            raise ValueError("Checkpoint metadata/signature differs from manifest")
        arrays = {name: saved[name] for name in saved.files}
    arrays["signature"] = signature(manifest, new_digest)

    staging = target.with_name(target.name + ".migration")
    staging.mkdir(exist_ok=False)
    for frame in sorted(source.glob("[0-9][0-9][0-9][0-9].npz")):
        if int(frame.stem) <= manifest["last_saved_t"]:
            try:
                os.link(frame, staging / frame.name)
            except OSError:
                shutil.copy2(frame, staging / frame.name)
    np.savez_compressed(staging / "checkpoint.npz", **arrays)
    with np.load(staging / "checkpoint.npz", allow_pickle=False) as saved:
        for name, expected in arrays.items():
            np.testing.assert_array_equal(saved[name], expected)
    manifest["numerics_digest"] = new_digest
    (staging / "manifest.json").write_text(json.dumps(manifest, indent=2))
    journal_path = source / "verification-stages.json"
    if journal_path.exists():
        journal = json.loads(journal_path.read_text())
        journal["candidate"] = str(target)
        (staging / journal_path.name).write_text(json.dumps(journal, indent=2))
    migration = {
        "source": str(source),
        "target": str(target),
        "proof": proof,
        "proof_path": str(proof_path),
        "new_checkpoint_sha256": sha256(staging / "checkpoint.npz"),
    }
    (staging / "migration.json").write_text(json.dumps(migration, indent=2))
    staging.rename(target)
    print(json.dumps(migration, indent=2), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("target", type=Path)
    parser.add_argument("proof", type=Path)
    args = parser.parse_args()
    migrate(args.source, args.target, args.proof)
