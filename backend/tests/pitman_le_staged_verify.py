"""Extend an exact full-domain Colima checkpoint through verified stages."""

import json
import argparse
from pathlib import Path

from pitman_le_colima import run, numerics_digest
from pitman_le_report import main as report


def verify(candidate: Path, stages: list[int]):
    manifest_path = candidate / "manifest.json"
    journal_path = candidate / "verification-stages.json"
    manifest = json.loads(manifest_path.read_text())
    if manifest["bounds"] != manifest["solver_bounds"]:
        raise ValueError("Staged verification requires the full Colima domain")
    if manifest["numerics_digest"] != numerics_digest():
        raise ValueError(
            "Checkpoint numerical revision differs from the current solver"
        )
    journal = (
        json.loads(journal_path.read_text())
        if journal_path.exists()
        else {"candidate": str(candidate), "stages": []}
    )
    journal["requested_stages_s"] = stages
    journal["complete"] = False

    def save():
        temp = journal_path.with_suffix(".tmp")
        temp.write_text(json.dumps(journal, indent=2))
        temp.replace(journal_path)

    for duration in stages:
        manifest = json.loads(manifest_path.read_text())
        saved = manifest.get("last_saved_t")
        previous = next(
            (item for item in journal["stages"] if item["duration_s"] == duration), None
        )
        if previous is not None and saved is not None and saved >= duration:
            if not previous["passed"]:
                journal["complete"] = True
                journal["passed"] = False
                save()
                return False
            continue
        if saved is None or saved < duration:
            journal["running_stage_s"] = duration
            save()
            run(
                manifest["dx"],
                duration,
                manifest["amr"],
                candidate,
                resume=True,
                literal_waves=manifest["literal_waves"],
                native_terrain=manifest.get("native_terrain", False),
                face_cfl=manifest.get("face_cfl", False),
                signed_normal=manifest.get("signed_normal", False),
            )
            manifest = json.loads(manifest_path.read_text())
        output = candidate.with_name(candidate.name + f"-{duration}-report")
        result = report(candidate, output, duration)
        mass_limit = 1e-6 if manifest["params"]["precision"] == "float64" else 1e-5
        gates = {
            **result["screening"],
            "phase_budget": max(manifest["mass_error"]) <= mass_limit,
            "complete": result["complete"],
        }
        entry = {
            "duration_s": duration,
            "report": str(output),
            "gates": gates,
            "phase_budget": manifest["mass_error"],
            "steps": manifest["steps"],
            "wall_time_s": manifest["wall_time_s"],
            "nonhyperbolic_steps": manifest["nonhyperbolic_steps"],
            "passed": all(gates.values()),
        }
        journal["stages"] = [
            old for old in journal["stages"] if old["duration_s"] != duration
        ] + [entry]
        journal.pop("running_stage_s", None)
        journal["passed"] = all(item["passed"] for item in journal["stages"])
        save()
        print(json.dumps(entry, indent=2), flush=True)
        if not entry["passed"]:
            journal["complete"] = True
            save()
            return False
    journal["complete"] = True
    journal["passed"] = True
    save()
    return True


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("--stages", nargs="+", type=int, default=[35, 50, 150])
    args = parser.parse_args()
    if sorted(set(args.stages)) != args.stages or args.stages[0] <= 0:
        parser.error("Specify increasing positive stage times")
    raise SystemExit(0 if verify(args.candidate, args.stages) else 1)
