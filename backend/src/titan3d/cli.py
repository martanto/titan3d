"""Command-line interface for titan3d, built on Click.

Commands:
    titan3d stitch-dem   Stitch GeoTIFF tiles into one mosaic.
    titan3d run          Run a scenario headless from a YAML config.
    titan3d lahar run    Find lahar zones from a YAML config.
    titan3d serve        Start the API and frontend server.
    titan3d api serve    Start the API-only server.
    titan3d env init     Create the .env settings file.
    titan3d titan2d setup  Install the original Titan2D runtime.
    titan3d openapi      Write the OpenAPI schema to a JSON file.
    titan3d database     Manage the catalog and schema.
    titan3d token        Manage the access tokens of API clients.
    titan3d build        Build the PyPI package (repository checkout only).

Heavy modules are imported inside each command so ``titan3d --help`` stays fast
and importing this module never pulls in the solver or the web stack.
"""

import os
import json
from pathlib import Path

import click

from titan3d import __version__
from titan3d.config import IS_CHECKOUT
from titan3d.db.cli import token, database


@click.group(context_settings={"help_option_names": ["-h", "--help"]})
@click.version_option(__version__, prog_name="titan3d")
@click.option(
    "--home",
    type=click.Path(file_okay=False, resolve_path=True, path_type=Path),
    envvar="TITAN3D_HOME",
    default=None,
    help="Folder for .env and output/ (default: the current folder, or the "
    "repository root in a git checkout).",
)
def main(home: Path | None) -> None:
    """titan3d: Titan2D-style granular-flow modelling."""
    if home is not None:
        # The environment also reaches run workers and the --reload process.
        os.environ["TITAN3D_HOME"] = str(home)


main.add_command(database)
main.add_command(token)


@main.command("stitch-dem")
@click.argument(
    "inputs",
    nargs=-1,
    required=True,
    type=click.Path(exists=True, path_type=Path),
)
@click.option(
    "-o",
    "--out",
    "out_path",
    type=click.Path(dir_okay=False, path_type=Path),
    required=True,
    help="Output mosaic GeoTIFF.",
)
def stitch_dem(inputs: tuple[Path, ...], out_path: Path) -> None:
    """Stitch GeoTIFF tiles (files or directories of *.tif) into one mosaic."""
    from titan3d.core.dem import stitch_tiles

    paths: list[Path] = []
    for item in inputs:
        paths.extend(sorted(item.glob("*.tif")) if item.is_dir() else [item])
    if not paths:
        raise click.UsageError("No .tif files found in the given inputs.")
    info = stitch_tiles(paths, out_path)
    click.echo(f"wrote {out_path} ({len(paths)} tiles)")
    click.echo(json.dumps(info.to_dict(), indent=2, default=str))


@main.command("init-config")
@click.option(
    "-o",
    "--out",
    "out_path",
    type=click.Path(dir_okay=False, path_type=Path),
    default=Path("scenario.yaml"),
    show_default=True,
    help="Output YAML file.",
)
def init_config(out_path: Path) -> None:
    """Write the default Semeru scenario as a commented YAML template."""
    from titan3d.api.schemas.scenario import ScenarioRequest
    from titan3d.api.schemas.scenario_yaml import scenario_to_yaml

    out_path.write_text(scenario_to_yaml(ScenarioRequest()), encoding="utf-8")
    click.echo(f"wrote {out_path}")


def _run_dir(out_dir: Path | None) -> Path:
    """Folder for the results of a run (default: output/runs/cli-<timestamp>)."""
    from datetime import datetime

    from titan3d.config import get_settings

    if out_dir is None:
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        out_dir = get_settings().runs_dir / f"cli-{stamp}"
    out_dir.mkdir(parents=True, exist_ok=True)
    return out_dir


def _resolve_mosaic(dem: Path, out_dir: Path) -> Path:
    """Mosaic GeoTIFF from ``--dem`` (file or tile directory)."""
    from titan3d.core.dem import stitch_tiles

    if dem.is_file():
        return dem
    cached = out_dir / "mosaic.tif"
    if cached.exists():
        return cached
    tiles = sorted(p for p in dem.glob("*") if p.suffix.lower() in {".tif", ".tiff"})
    if not tiles:
        raise click.UsageError(f"No GeoTIFF tiles in {dem}.")
    click.echo(f"stitching {len(tiles)} tile(s) from {dem} …")
    stitch_tiles(tiles, cached)
    return cached


@main.command("run")
@click.option(
    "-c",
    "--config",
    "config_path",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    default=None,
    help="Scenario YAML file (default: the Semeru example scenario).",
)
@click.option(
    "--dem",
    type=click.Path(exists=True, path_type=Path),
    required=True,
    help="Mosaic GeoTIFF or directory of tiles.",
)
@click.option(
    "--material",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    default=None,
    help="Material map GeoTIFF with whole-number codes, for the scenario's bed_classes.",
)
@click.option(
    "-o",
    "--out",
    "out_dir",
    type=click.Path(file_okay=False, path_type=Path),
    default=None,
    help="Directory for run artifacts (default: output/runs/cli-<timestamp>).",
)
@click.option(
    "--engine",
    type=click.Choice(["titan2d-method", "titan2d"]),
    default=None,
    help="Solver engine: Titan2D's method in Python (the default) or the original "
    "Titan2D 4.2.0 (needs Docker and `titan3d titan2d setup`). "
    "Without it, the scenario decides.",
)
@click.option("--dx", type=float, default=None, help="Override grid spacing (m).")
@click.option(
    "--amr/--no-amr",
    default=None,
    help="Turn the adaptive mesh on or off (Titan2D's own rules for single-phase flow).",
)
@click.option(
    "--backend",
    type=click.Choice(["numba", "numpy"]),
    default=None,
    help="Override the compute backend.",
)
@click.option(
    "--precision",
    type=click.Choice(["float64", "float32"]),
    default=None,
    help="Override floating-point precision (float32: two-phase flow only).",
)
@click.option(
    "--n-jobs",
    type=click.IntRange(min=1),
    default=None,
    help="CPUs to use, at most all but two of this computer. Without it, the "
    "scenario decides; its default is as many as allowed (original Titan2D: 4).",
)
def run(
    config_path: Path | None,
    dem: Path,
    material: Path | None,
    out_dir: Path | None,
    engine: str | None,
    dx: float | None,
    backend: str | None,
    precision: str | None,
    amr: bool | None,
    n_jobs: int | None,
) -> None:
    """Run a scenario headless and write its artifacts to OUT."""
    from titan3d.config import get_settings
    from titan3d.logging import setup_logging
    from titan3d.core.dem import prepare_material
    from titan3d.core.scenario import Progress
    from titan3d.api.workers.runner import run_cpus, execute_run
    from titan3d.api.schemas.scenario import ScenarioRequest
    from titan3d.api.schemas.scenario_yaml import override_numerics, load_scenario_yaml

    overrides = {
        k: v
        for k, v in {
            "dx": dx,
            "backend": backend,
            "precision": precision,
            "amr": amr,
            "n_jobs": n_jobs,
        }.items()
        if v is not None
    }
    try:
        if config_path is not None:
            req = load_scenario_yaml(config_path, overrides=overrides, engine=engine)
        else:
            req = override_numerics(ScenarioRequest(), overrides, engine)
        run_cpus(req, get_settings())
    except ValueError as exc:
        raise click.ClickException(str(exc)) from exc
    if bool(req.material.bed_classes) != (material is not None):
        raise click.UsageError(
            "Use --material together with bed_classes in the scenario; one is missing."
        )
    if req.numerics.engine == "titan2d":
        from titan3d.api.workers.native_titan2d import native_runtime_problem

        # Report a missing runtime before stitching tiles or creating outputs.
        if problem := native_runtime_problem(get_settings()):
            raise click.ClickException(problem)
    out_dir = _run_dir(out_dir)
    setup_logging("INFO", out_dir / "run.log")
    mosaic = _resolve_mosaic(dem, out_dir)
    prepared = None
    if material is not None:
        prepared = out_dir / "material.tif"
        try:
            prepare_material(material, mosaic, prepared)
        except ValueError as exc:
            raise click.ClickException(str(exc)) from exc

    def progress(p: Progress) -> None:
        latest = p.latest
        extra = (
            f"  hmax {latest.hmax:6.1f} m  umax {latest.umax:5.1f} m/s  "
            f"runout {latest.runout:7.0f} m"
            if latest
            else ""
        )
        eta = f"  eta {p.eta_s / 60:5.1f} min" if p.eta_s is not None else ""
        click.echo(
            f"t = {p.sim_t:7.1f}/{p.t_end:.0f} s  steps {p.steps:6d}  "
            f"wall {p.elapsed_s:7.1f} s{eta}{extra}"
        )

    summary = execute_run(
        req,
        mosaic,
        out_dir,
        dem_name=str(mosaic),
        on_progress=progress,
        material=prepared,
    )
    click.echo(json.dumps(summary, indent=2))


@main.group("lahar")
def lahar() -> None:
    """Find the areas that lahars can cover, after LaharZ."""


@lahar.command("run")
@click.option(
    "-c",
    "--config",
    "config_path",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    required=True,
    help="Lahar YAML file.",
)
@click.option(
    "--dem",
    type=click.Path(exists=True, path_type=Path),
    required=True,
    help="Mosaic GeoTIFF or directory of tiles.",
)
@click.option(
    "-o",
    "--out",
    "out_dir",
    type=click.Path(file_okay=False, path_type=Path),
    default=None,
    help="Directory for run artifacts (default: output/runs/cli-<timestamp>).",
)
@click.option(
    "--flow",
    "flow_dir",
    type=click.Path(exists=True, file_okay=False, path_type=Path),
    default=None,
    help="Folder of a completed Titan3D run; its deposit feeds the lahars of a "
    "config with a source.",
)
def lahar_run(
    config_path: Path, dem: Path, out_dir: Path | None, flow_dir: Path | None
) -> None:
    """Find lahar zones headless and write them to OUT. Needs only a DEM."""
    from titan3d.logging import setup_logging
    from titan3d.core.lahar_link import read_flow
    from titan3d.api.workers.lahar_runner import execute_lahar
    from titan3d.api.schemas.scenario_yaml import lahar_from_yaml

    try:
        req = lahar_from_yaml(config_path.read_text(encoding="utf-8"))
        if (req.source is None) != (flow_dir is None):
            raise ValueError(
                "Use --flow together with a source in the config, or neither of them."
            )
        source = None if flow_dir is None else read_flow(flow_dir)
    except ValueError as exc:
        raise click.ClickException(str(exc)) from exc
    out_dir = _run_dir(out_dir)
    setup_logging("INFO", out_dir / "run.log")
    shown = -1

    def progress(done: float, elapsed: float, eta: float | None) -> None:
        nonlocal shown
        if (step := int(done * 10)) > shown:
            shown = step
            left = f"  eta {eta:5.1f} s" if eta is not None else ""
            click.echo(f"{done:4.0%}  wall {elapsed:7.1f} s{left}")

    try:
        mosaic = _resolve_mosaic(dem, out_dir)
        summary = execute_lahar(
            req,
            mosaic,
            out_dir,
            dem_name=str(mosaic),
            on_progress=progress,
            source=source,
        )
    except ValueError as exc:  # the DEM or the settings give no lahar
        raise click.ClickException(str(exc)) from exc
    click.echo(json.dumps(summary, indent=2))
    click.echo(f"wrote {out_dir}")


@main.group("titan2d")
def titan2d() -> None:
    """Manage the optional original Titan2D 4.2.0 engine."""


@titan2d.command("setup")
@click.option(
    "--check", is_flag=True, help="Only report what is installed; change nothing."
)
@click.option(
    "-y",
    "--yes",
    is_flag=True,
    help="Install and start Docker without asking. On Windows this also accepts "
    "the Docker Desktop licence terms.",
)
@click.option(
    "--archive",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    default=None,
    help="Use a downloaded Titan2D runtime package instead of fetching it.",
)
def titan2d_setup(check: bool, yes: bool, archive: Path | None) -> None:
    """Check for Docker and Titan2D, and install whatever is missing."""
    import sys

    from titan3d.config import get_settings
    from titan3d.api.workers.titan2d_setup import check_titan2d, setup_titan2d

    settings = get_settings()
    if check:
        if not check_titan2d(settings, click.echo):
            raise click.exceptions.Exit(1)
        return

    def confirm(question: str) -> bool:
        return yes or (sys.stdin.isatty() and click.confirm(question, default=True))

    try:
        setup_titan2d(settings, archive, confirm, click.echo, unattended=yes)
    except ValueError as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo("Titan2D 4.2.0 is ready. Use it with:")
    click.echo("  titan3d run --engine titan2d --config FILE --dem PATH")


@main.group("example")
def example() -> None:
    """Get example data to start from."""


@example.command("colima")
@click.option(
    "-o",
    "--out",
    type=click.Path(file_okay=False, path_type=Path),
    default=Path("colima-example"),
    show_default=True,
    help="New folder for the files.",
)
@click.option(
    "--archive",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    default=None,
    help="Use a downloaded example package instead of fetching it.",
)
def example_colima(out: Path, archive: Path | None) -> None:
    """Download the Colima terrain, material map and scenario (2 MB)."""
    from titan3d.api.workers.example_data import DEM, MATERIAL, SCENARIO, fetch_colima

    try:
        fetch_colima(out, archive)
    except ValueError as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(f"The Colima example is in {out}. Run it with:")
    click.echo(
        f'  titan3d run --config "{out / SCENARIO}" --dem "{out / DEM}" '
        f'--material "{out / MATERIAL}"'
    )
    click.echo("Its material map is a made-up test map: elevation bands, not geology.")


def _serve(factory: str, host: str | None, port: int | None, reload: bool) -> None:
    import uvicorn

    from titan3d.config import get_settings

    settings = get_settings()
    click.echo(f"Output folder: {settings.output_dir}")
    uvicorn.run(
        factory,
        factory=True,
        host=host if host is not None else settings.host,
        port=port if port is not None else settings.port,
        reload=reload,
    )


@main.command("serve")
@click.option("--host", default=None, help="Override TITAN3D_HOST.")
@click.option("--port", type=int, default=None, help="Override TITAN3D_PORT.")
@click.option("--reload", is_flag=True, help="Auto-reload on code changes (dev).")
def serve(host: str | None, port: int | None, reload: bool) -> None:
    """Start the API and built frontend with uvicorn."""
    _serve("titan3d.api.main:create_app", host, port, reload)


@main.group("api")
def api() -> None:
    """Manage the API service."""


@api.command("serve")
@click.option("--host", default=None, help="Override TITAN3D_HOST.")
@click.option("--port", type=int, default=None, help="Override TITAN3D_PORT.")
@click.option("--reload", is_flag=True, help="Auto-reload on code changes (dev).")
def api_serve(host: str | None, port: int | None, reload: bool) -> None:
    """Start the API-only server with uvicorn."""
    _serve("titan3d.api.main:create_api_app", host, port, reload)


@main.group("env")
def env() -> None:
    """Manage the .env settings file."""


@env.command("init")
@click.option("--force", is_flag=True, help="Overwrite an existing .env.")
def env_init(force: bool) -> None:
    """Create the .env settings file from the example."""
    from titan3d.config import env_template, project_root

    template = env_template()
    target = project_root() / ".env"
    if not template.is_file():
        raise click.ClickException(f"Template not found: {template}")
    if target.exists() and not force:
        raise click.ClickException(
            f"{target} already exists. Use --force to overwrite it."
        )
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(template.read_bytes())
    click.echo(f"wrote {target}")


@main.command("openapi")
@click.option(
    "-o",
    "--out",
    "out_path",
    type=click.Path(dir_okay=False, path_type=Path),
    default=Path("openapi.json"),
    show_default=True,
    help="Output JSON file.",
)
def openapi(out_path: Path) -> None:
    """Write the OpenAPI schema of the API to a JSON file."""
    from titan3d.api.main import create_api_app

    spec = create_api_app().openapi()
    text = json.dumps(spec, indent=2, ensure_ascii=False) + "\n"
    out_path.write_text(text, encoding="utf-8")
    click.echo(f"wrote {out_path}")


if IS_CHECKOUT:

    @main.command("build")
    def build() -> None:
        """Build and check the PyPI package, with the web UI. Publishes nothing."""
        from titan3d.packaging import build_package

        build_package()


if __name__ == "__main__":
    main()
